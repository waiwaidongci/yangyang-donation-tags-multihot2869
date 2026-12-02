"""接单 / 发衣的状态台账：把引擎判定落成可重放、可并发确认的业务操作。

并发与重试口径：

* 每个案例一把进程内可重入锁，``accept_order`` / ``issue_emergency``
  的“查幂等 → 按余货余单重算 → 状态变更 → 记台账”全程持锁，
  因此并发确认被线性化：后确认的操作一定看到先确认操作留下的
  承诺集与应急库存（“后确认的按余货余单算”）。
* 每个写操作带 ``Idempotency-Key``；同键同载荷重试直接返回首次回执，
  不再扣库存、不再记单（``replayed=True``）。同键不同载荷报 409。
* 发衣闸门不通过时**不做任何变更**，也不写幂等记录，允许修正后重试。

SQL 持久化见 ``sql_store.py`` 与迁移 ``002_shift_commitments.sql``；
本台账是与存储无关的权威状态机，HTTP 层默认使用内存台账。
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction
from typing import Any, Callable

from .engine import (
    CoverageReport,
    Garment,
    Order,
    THRESHOLD,
    build_scenarios,
    choose_emergency_garment,
    evaluate_commitment,
    tags_to_dot,
)


class LedgerProblem(Exception):
    """业务规则拒绝；``status/code`` 与现有 API 的 Problem 对齐。"""

    def __init__(self, status: int, code: str, detail: str,
                 payload: dict | None = None):
        super().__init__(detail)
        self.status = status
        self.code = code
        self.detail = detail
        self.payload = payload or {}


class OrderStatus:
    OLD = "old"                  # 历史已接承诺：原承诺保留，恒在承诺集
    PENDING = "pending"          # 本轮新单待确认
    ACCEPTED = "accepted"       # 本轮已接：并入后续合并评估
    REJECTED = "rejected"        # 本轮未达九成：不接
    WRITTEN_OFF = "written_off"  # 已提前发应急衣核销：移出承诺集


@dataclass
class OrderState:
    order: Order
    status: str
    seq: int | None = None
    decided_at: str | None = None
    decision: dict[str, Any] | None = None
    issuance: dict[str, Any] | None = None


@dataclass
class EmergencyState:
    garment: Garment
    status: str = "available"    # available | issued
    issued_to: str | None = None
    seq: int | None = None
    issued_at: str | None = None


@dataclass
class IdempotencyRecord:
    key: str
    fingerprint: str
    kind: str
    response: dict[str, Any]
    created_at: str


@dataclass
class JournalEntry:
    seq: int
    at: str
    kind: str
    order_id: str | None
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"seq": self.seq, "at": self.at, "kind": self.kind,
                "order_id": self.order_id, "detail": self.detail}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fingerprint(kind: str, case_id: str, order_id: str,
                 garment_id: str | None = None) -> str:
    payload = {"kind": kind, "case_id": case_id, "order_id": order_id,
               "garment_id": garment_id}
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class CommitmentLedger:
    """单个两站交接班案例的接单/发衣台账。"""

    def __init__(self, case: Any, threshold: Fraction | str = THRESHOLD,
                 clock: Callable[[], str] = _utc_now):
        self.case = case
        self.case_id: str = case.case_id
        self.title: str = getattr(case, "title", case.case_id)
        self.stations: list[str] = list(case.stations)
        self.station_names: dict[str, str] = dict(getattr(case, "station_names", {}))
        self.threshold: Fraction = (threshold if isinstance(threshold, Fraction)
                                    else Fraction(str(threshold)))
        self.scenarios = build_scenarios(case.shifts, self.stations)
        self._canonical_order_ids = [o.id for o in case.old_orders] + [o.id for o in case.new_orders]
        self.orders: dict[str, OrderState] = {}
        for order in case.old_orders:
            self.orders[order.id] = OrderState(order=order, status=OrderStatus.OLD)
        for order in case.new_orders:
            self.orders[order.id] = OrderState(order=order, status=OrderStatus.PENDING)
        self.emergency: dict[str, EmergencyState] = {
            g.id: EmergencyState(garment=g) for g in case.emergency
        }
        self.idempotency: dict[str, IdempotencyRecord] = {}
        self.journal: list[JournalEntry] = []
        self.seq = 0
        self._lock = threading.RLock()
        self._clock = clock

    # ------------------------------------------------------------------ state
    def _next_seq(self) -> int:
        self.seq += 1
        return self.seq

    def _station_name(self, station: str) -> str:
        return self.station_names.get(station, station)

    def _active_orders(self) -> list[Order]:
        """当前仍构成承诺的订单：旧承诺 + 本轮已接（按案例规范顺序）。"""
        active = {oid: st for oid, st in self.orders.items()
                  if st.status in (OrderStatus.OLD, OrderStatus.ACCEPTED)}
        return [self.orders[oid].order for oid in self._canonical_order_ids if oid in active]

    def _available_emergency(self) -> list[Garment]:
        return [es.garment for es in self.emergency.values()
                if es.status == "available"]

    def _evaluate(self, orders: list[Order], emergency: list[Garment]) -> CoverageReport:
        return evaluate_commitment(orders, self.scenarios, emergency,
                                   threshold=self.threshold)

    def _coverage_basis(self, report: CoverageReport, commitment_ids: list[str],
                        emergency_ids: list[str], scope_note: str) -> dict[str, Any]:
        s = report.summary()
        pct = f"{s['coverage_ratio'] * 100:.1f}%"
        threshold_pct = f"{float(self.threshold) * 100:.0f}%"
        if report.passes:
            verdict = f"覆盖 {s['covered_scenarios']}/{s['total_scenarios']} 个情景（{pct}），" \
                      f"达到门槛 {threshold_pct}，规则通过"
        else:
            verdict = f"覆盖 {s['covered_scenarios']}/{s['total_scenarios']} 个情景（{pct}），" \
                      f"低于门槛 {threshold_pct}，规则不通过"
        zh = (f"{scope_note}：合并承诺 {len(commitment_ids)} 单（{', '.join(commitment_ids)}）；"
              f"共用应急衣 {len(emergency_ids)} 件（{', '.join(emergency_ids) or '无'}），"
              f"同一情景最多抵一单。{verdict}。"
              + (f"未配齐情景：{', '.join(s['failing_shift_ids'])}。"
                 if s["failing_shift_ids"] else "全部情景可配齐。"))
        return {
            "policy": {
                "threshold_ratio": float(self.threshold),
                "threshold_rule": f"coverage >= {self.threshold.numerator}/{self.threshold.denominator}",
                "joint_distribution": "empirical_joint_paired_shifts",
                "scenario_count": len(self.scenarios),
                "emergency_rule": "shared_emergency_at_most_one_order_per_scenario",
                "station_matching": "station_arrivals_match_station_orders",
            },
            "scope_note": scope_note,
            "evaluated_commitment_ids": commitment_ids,
            "evaluated_emergency_ids": emergency_ids,
            "coverage": s,
            "basis_zh": zh,
            "scenario_evidence": [e.to_dict() for e in report.evidence],
        }

    def _record(self, kind: str, order_id: str | None, detail: dict) -> JournalEntry:
        entry = JournalEntry(self._next_seq(), self._clock(), kind, order_id, detail)
        self.journal.append(entry)
        return entry

    # ------------------------------------------------------------- acceptance
    def accept_order(self, order_id: str, key: str | None = None,
                     actor: str = "duty-officer") -> dict[str, Any]:
        """确认接一张新单；按当前余单（已接承诺）与余货（应急库存）判定。"""
        with self._lock:
            key = key or f"auto-{uuid.uuid4().hex}"
            fp = _fingerprint("accept", self.case_id, order_id)
            prior = self.idempotency.get(key)
            if prior is not None:
                if prior.fingerprint != fp:
                    raise LedgerProblem(409, "request_key_conflict",
                                         "同一 Idempotency-Key 对应不同接单请求。")
                return {**prior.response, "replayed": True}

            state = self.orders.get(order_id)
            if state is None:
                raise LedgerProblem(404, "order_missing", f"领用单不存在：{order_id}")
            if state.status == OrderStatus.ACCEPTED and state.decision is not None:
                return {"order_id": order_id, "status": OrderStatus.ACCEPTED,
                        "decision": state.decision, "replayed": False,
                        "already_confirmed": True}
            if state.status != OrderStatus.PENDING:
                raise LedgerProblem(409, "order_not_open",
                                    f"单 {order_id} 当前状态为 {state.status}，不能确认接单。")

            active = self._active_orders()
            trial_orders = active + [state.order]
            emergency_now = self._available_emergency()
            report = self._evaluate(trial_orders, emergency_now)
            basis = self._coverage_basis(
                report, [o.id for o in trial_orders], [g.id for g in emergency_now],
                scope_note=f"接新单 {order_id}（{self._station_name(state.order.station)}"
                           f"·{state.order.size_band}·{tags_to_dot(state.order.required)}）"
                           f"与新旧承诺合并评估")
            basis["actor"] = actor
            basis["idempotency_key"] = key
            basis["decided_at"] = self._clock()

            if report.passes:
                state.status = OrderStatus.ACCEPTED
                state.decision = basis
                state.decided_at = basis["decided_at"]
                self._record("order.accepted", order_id,
                             {"coverage": report.summary(), "actor": actor, "key": key})
                action = "accept"
                status = OrderStatus.ACCEPTED
            else:
                state.status = OrderStatus.REJECTED
                state.decision = basis
                state.decided_at = basis["decided_at"]
                self._record("order.rejected", order_id,
                             {"coverage": report.summary(), "actor": actor, "key": key})
                action = "reject"
                status = OrderStatus.REJECTED
            basis["action"] = action
            state.seq = self.seq
            response = {"order_id": order_id, "status": status,
                        "action": action, "decision": basis,
                        "replayed": False, "already_confirmed": False}
            self.idempotency[key] = IdempotencyRecord(
                key, fp, "accept", response, self._clock())
            return response

    # --------------------------------------------------------------- issuance
    def issue_emergency(self, order_id: str, garment_id: str | None = None,
                        key: str | None = None, actor: str = "duty-officer") -> dict[str, Any]:
        """提前发放一件共用应急衣：过闸才扣库存、核销该单。"""
        with self._lock:
            key = key or f"auto-{uuid.uuid4().hex}"
            fp = _fingerprint("issue", self.case_id, order_id, garment_id)
            prior = self.idempotency.get(key)
            if prior is not None:
                if prior.fingerprint != fp:
                    raise LedgerProblem(409, "request_key_conflict",
                                         "同一 Idempotency-Key 对应不同发衣请求。")
                return {**prior.response, "replayed": True}

            state = self.orders.get(order_id)
            if state is None:
                raise LedgerProblem(404, "order_missing", f"领用单不存在：{order_id}")
            if state.status not in (OrderStatus.OLD, OrderStatus.ACCEPTED):
                raise LedgerProblem(
                    409, "order_not_issuable",
                    f"单 {order_id} 当前状态为 {state.status}，只有已接承诺可提前发应急衣核销。")

            available = self._available_emergency()
            if garment_id is None:
                chosen = choose_emergency_garment(state.order, available)
                if chosen is None:
                    raise LedgerProblem(409, "no_eligible_emergency",
                                        f"应急库存中没有符合 {order_id} 尺码与全部必需标签的衣物。")
                garment_id = chosen.id
            else:
                es = self.emergency.get(garment_id)
                if es is None:
                    raise LedgerProblem(404, "emergency_garment_missing",
                                        f"应急衣物不存在：{garment_id}")
                if es.status != "available":
                    raise LedgerProblem(409, "emergency_depleted",
                                        f"应急衣 {garment_id} 已发出（核销单 {es.issued_to}），按余货计算。")
                if not (es.garment.size_band == state.order.size_band
                        and state.order.required <= es.garment.tags):
                    raise LedgerProblem(422, "garment_not_eligible",
                                        f"应急衣 {garment_id} 不满足 {order_id} 的尺码/必需标签。")
                chosen = es.garment

            # 发衣后：该单核销移出承诺集；该衣扣出应急库存。
            remaining_orders = [o for o in self._active_orders() if o.id != order_id]
            remaining_emergency = [g for g in available if g.id != chosen.id]
            report_after = self._evaluate(remaining_orders, remaining_emergency)
            gate = self._coverage_basis(
                report_after, [o.id for o in remaining_orders],
                [g.id for g in remaining_emergency],
                scope_note=f"提前发应急衣 {chosen.id} 给 {order_id} 并核销该单后的余下承诺")
            if not report_after.passes:
                detail = (f"发衣闸门未过：核销 {order_id} 并扣出 {chosen.id} 后，"
                          f"余下承诺仅 {report_after.covered_scenarios}/{report_after.total_scenarios} "
                          f"情景可配齐（门槛 90%），本次发衣不执行、不扣库存、不记单。")
                self._record("emergency.issue_blocked", order_id,
                             {"garment_id": chosen.id, "coverage": report_after.summary()})
                raise LedgerProblem(409, "issuance_gate_failed", detail, payload=gate)

            # 闸门通过：扣库存 + 核销单 + 记发衣依据（同一临界区内完成）。
            es = self.emergency[chosen.id]
            es.status = "issued"
            es.issued_to = order_id
            es.seq = self._next_seq()
            es.issued_at = self._clock()
            state.status = OrderStatus.WRITTEN_OFF
            state.seq = self.seq
            issued_at = self._clock()
            issuance = {
                "order_id": order_id,
                "garment_id": chosen.id,
                "garment": chosen.to_dict(),
                "garment_tags_zh": [tags_to_dot(chosen.tags)],
                "deducted_inventory": True,
                "inventory_account": "shared_emergency",
                "stock_remaining_after": len(remaining_emergency),
                "stock_remaining_ids": [g.id for g in remaining_emergency],
                "writeoff_order": True,
                "gate": gate,
                "basis_zh": gate["basis_zh"] + f" 已发出 {chosen.id} 并核销 {order_id}，"
                                              f"应急库存余 {len(remaining_emergency)} 件。",
                "actor": actor,
                "idempotency_key": key,
                "issued_seq": es.seq,
                "issued_at": issued_at,
            }
            state.issuance = issuance
            self._record("emergency.issued", order_id,
                         {"garment_id": chosen.id, "post_coverage": report_after.summary(),
                          "key": key})
            response = {"order_id": order_id, "status": OrderStatus.WRITTEN_OFF,
                        "issuance": issuance, "replayed": False, "already_confirmed": False}
            self.idempotency[key] = IdempotencyRecord(
                key, fp, "issue", response, self._clock())
            return response

    # ------------------------------------------------------------------ reads
    def evaluate_set(self, order_ids: list[str] | None = None) -> dict[str, Any]:
        """只读试算：给定订单集合（缺省为当前全部有效承诺）对当前余货的覆盖。"""
        with self._lock:
            if order_ids:
                missing = [oid for oid in order_ids if oid not in self.orders]
                if missing:
                    raise LedgerProblem(404, "order_missing", f"领用单不存在：{','.join(missing)}")
                orders = [self.orders[oid].order for oid in self._canonical_order_ids
                          if oid in set(order_ids)]
            else:
                orders = self._active_orders()
            emergency = self._available_emergency()
            report = self._evaluate(orders, emergency)
            return self._coverage_basis(report, [o.id for o in orders],
                                       [g.id for g in emergency],
                                       scope_note="只读试算（不改变接单/库存状态）")

    def readback_order(self, order_id: str) -> dict[str, Any]:
        """按单回读：接单依据 + 发衣依据（旧承诺给保留说明与被并入的评估）。"""
        with self._lock:
            state = self.orders.get(order_id)
            if state is None:
                raise LedgerProblem(404, "order_missing", f"领用单不存在：{order_id}")
            o = state.order
            acceptance = state.decision
            if acceptance is None and state.status == OrderStatus.OLD:
                included_in = []
                for oid2, st2 in self.orders.items():
                    decision = st2.decision
                    if decision and order_id in decision.get("evaluated_commitment_ids", []):
                        included_in.append({
                            "trigger_order": oid2,
                            "action": decision.get("action"),
                            "decided_at": decision.get("decided_at"),
                            "coverage": decision.get("coverage", {}).get("coverage"),
                            "passes": decision.get("coverage", {}).get("passes"),
                        })
                acceptance = {
                    "order_id": order_id,
                    "action": "legacy_commitment",
                    "source": "old",
                    "basis_zh": (f"{order_id} 是上一轮已接承诺（{self._station_name(o.station)}"
                                 f"·{o.size_band}·{tags_to_dot(o.required)}）；本轮按原承诺保留，"
                                 f"不修改尺码与必需标签，在每一次新单合并评估中都计入承诺集。"),
                    "included_in_decisions": included_in,
                }
            elif acceptance is None and state.status == OrderStatus.PENDING:
                acceptance = {
                    "order_id": order_id, "action": "pending",
                    "basis_zh": "该新单尚未确认接单，暂无接单依据。",
                }
            lines = []
            if acceptance and acceptance.get("basis_zh"):
                lines.append("接单依据：" + acceptance["basis_zh"])
            if state.issuance:
                lines.append("发衣依据：" + state.issuance["basis_zh"])
            elif state.status == OrderStatus.WRITTEN_OFF:
                lines.append("发衣依据：该单已核销，但缺少发衣记录。")
            else:
                lines.append("发衣依据：未提前发放应急衣物（未来班次来货按情景配齐）。")
            return {
                "order": o.to_dict(),
                "station_name": self._station_name(o.station),
                "current_status": state.status,
                "confirmed_seq": state.seq,
                "acceptance": acceptance,
                "issuance": state.issuance,
                "readback_lines": lines,
            }

    def readback_all(self) -> dict[str, Any]:
        with self._lock:
            order_readbacks = [self.readback_order(oid) for oid in self._canonical_order_ids]
            counts: dict[str, int] = {}
            for st in self.orders.values():
                counts[st.status] = counts.get(st.status, 0) + 1
            stock = {
                "total": len(self.emergency),
                "available": sum(1 for es in self.emergency.values()
                                 if es.status == "available"),
                "issued": sum(1 for es in self.emergency.values()
                              if es.status == "issued"),
                "items": [
                    {"garment": es.garment.to_dict(), "status": es.status,
                     "issued_to": es.issued_to, "issued_seq": es.seq}
                    for es in self.emergency.values()
                ],
            }
            return {
                "case_id": self.case_id,
                "title": self.title,
                "policy": {
                    "accept_threshold": f">= {self.threshold.numerator}/{self.threshold.denominator}",
                    "threshold_ratio": float(self.threshold),
                    "joint_distribution": "empirical_joint_paired_shifts",
                    "scenario_count": len(self.scenarios),
                    "emergency_at_most_one_order_per_scenario": True,
                    "grandfather_old_commitments": True,
                    "later_confirmation_uses_remaining_state": True,
                    "retry_idempotent": True,
                },
                "station_names": self.station_names,
                "counts": counts,
                "emergency_stock": stock,
                "orders": order_readbacks,
                "journal": [e.to_dict() for e in self.journal],
            }

    def snapshot(self) -> dict[str, Any]:
        return self.readback_all()
