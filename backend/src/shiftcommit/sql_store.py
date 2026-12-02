"""``CommitmentLedger`` 的 PostgreSQL 持久化映射。

API 默认使用进程内台账（单案例、单后端进程，锁已保证并发线性化）。
本模块把台账状态落到迁移 ``002_shift_commitments.sql`` 的表中，供
多进程部署、审计与重启恢复使用：

* ``persist_ledger(conn, ledger)`` 在一个事务内 upsert 案例、情景、
  订单状态、应急库存、幂等记录与流水；
* ``restore_ledger(conn, case_id)`` 从库中重建台账运行时状态。

数据库层的唯一约束（一单一次核销、一衣一次发出、一键一结果）与
``SELECT ... FOR UPDATE`` 案例行锁是跨进程并发/重试安全的最终兜底。
"""

from __future__ import annotations

from typing import Any

from psycopg.types.json import Jsonb

from .engine import Garment, Order, Shift, parse_tags
from .fixture import DemoCase
from .ledger import (
    CommitmentLedger,
    EmergencyState,
    IdempotencyRecord,
    JournalEntry,
    OrderState,
)


def _tags_list(tags) -> list[str]:
    return sorted(tags)


def persist_ledger(conn, ledger: CommitmentLedger) -> None:
    """把台账完整状态写入数据库（调用方负责事务提交/回滚）。"""
    case = ledger.case
    conn.execute(
        """INSERT INTO sc_cases(id, title, threshold, seed, next_shift_date)
           VALUES (%s,%s,%s,%s,%s)
           ON CONFLICT (id) DO UPDATE SET title=EXCLUDED.title,
               threshold=EXCLUDED.threshold, seed=EXCLUDED.seed,
               next_shift_date=EXCLUDED.next_shift_date""",
        (ledger.case_id, ledger.title, float(ledger.threshold),
         getattr(case, "seed", None), getattr(case, "next_shift_date", None)),
    )

    for sc in ledger.scenarios:
        payload = {
            "arrivals": {st: [g.to_dict() for g in sc.arrivals.get(st, ())]
                         for st in ledger.stations},
            "weight": str(sc.weight),
        }
        shift_date = getattr(case, "shift_dates", {}).get(sc.shift_id) if hasattr(case, "shift_dates") else None
        conn.execute(
            """INSERT INTO sc_shift_scenarios(case_id, shift_id, shift_date, weight, payload)
               VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (case_id, shift_id) DO UPDATE SET
                   shift_date=EXCLUDED.shift_date, weight=EXCLUDED.weight, payload=EXCLUDED.payload""",
            (ledger.case_id, sc.shift_id, shift_date, float(sc.weight), Jsonb(payload)),
        )

    for oid, st in ledger.orders.items():
        o = st.order
        conn.execute(
            """INSERT INTO sc_orders(case_id, order_id, station, size_band, required_tags,
                   source, status, confirmed_seq, decision, issuance, decided_at, updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())
               ON CONFLICT (case_id, order_id) DO UPDATE SET
                   status=EXCLUDED.status, confirmed_seq=EXCLUDED.confirmed_seq,
                   decision=EXCLUDED.decision, issuance=EXCLUDED.issuance,
                   decided_at=EXCLUDED.decided_at, updated_at=now()""",
            (ledger.case_id, oid, o.station, o.size_band, _tags_list(o.required),
             o.source, st.status, st.seq,
             Jsonb(st.decision) if st.decision is not None else None,
             Jsonb(st.issuance) if st.issuance is not None else None,
             st.decided_at),
        )
        if st.issuance:
            iss = st.issuance
            conn.execute(
                """INSERT INTO sc_issuances(case_id, order_id, garment_id, idempotency_key,
                       post_coverage, basis, actor)
                   VALUES (%s,%s,%s,%s,%s,%s,%s)
                   ON CONFLICT (case_id, order_id) DO NOTHING""",
                (ledger.case_id, oid, iss["garment_id"], iss.get("idempotency_key", ""),
                 Jsonb(iss["gate"]["coverage"]), Jsonb(iss["gate"]),
                 iss.get("actor", "duty-officer")),
            )

    for gid, es in ledger.emergency.items():
        g = es.garment
        conn.execute(
            """INSERT INTO sc_emergency_garments(case_id, garment_id, size_band, tags,
                   status, issued_to, issued_seq, issued_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (case_id, garment_id) DO UPDATE SET
                   status=EXCLUDED.status, issued_to=EXCLUDED.issued_to,
                   issued_seq=EXCLUDED.issued_seq, issued_at=EXCLUDED.issued_at""",
            (ledger.case_id, gid, g.size_band, _tags_list(g.tags),
             es.status, es.issued_to, es.seq, es.issued_at),
        )

    for key, rec in ledger.idempotency.items():
        conn.execute(
            """INSERT INTO sc_idempotency(case_id, key, kind, fingerprint, response)
               VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (case_id, key) DO UPDATE SET
                   fingerprint=EXCLUDED.fingerprint, response=EXCLUDED.response""",
            (ledger.case_id, key, rec.kind, rec.fingerprint, Jsonb(rec.response)),
        )

    conn.execute("DELETE FROM sc_journal WHERE case_id=%s", (ledger.case_id,))
    for entry in ledger.journal:
        conn.execute(
            """INSERT INTO sc_journal(case_id, seq, kind, order_id, detail, created_at)
               VALUES (%s,%s,%s,%s,%s,%s)""",
            (ledger.case_id, entry.seq, entry.kind, entry.order_id,
             Jsonb(entry.detail), entry.at),
        )


def _reconstruct_case(conn, case_id: str) -> DemoCase:
    case_row = conn.execute("SELECT * FROM sc_cases WHERE id=%s", (case_id,)).fetchone()
    if case_row is None:
        raise KeyError(f"sc_cases 中没有案例 {case_id}")
    station_ids = ("west", "market")
    shifts: list[Shift] = []
    for row in conn.execute(
            "SELECT shift_id, payload FROM sc_shift_scenarios WHERE case_id=%s ORDER BY shift_id",
            (case_id,)).fetchall():
        payload: dict[str, Any] = row["payload"]
        arrivals = {}
        for st, cards in payload.get("arrivals", {}).items():
            arrivals[st] = tuple(
                Garment(g["id"], g["size_band"], parse_tags(g["tags"]), g.get("station"))
                for g in cards
            )
        shifts.append(Shift(row["shift_id"], arrivals))
    orders: list[Order] = []
    for row in conn.execute(
            "SELECT order_id, station, size_band, required_tags, source "
            "FROM sc_orders WHERE case_id=%s ORDER BY order_id", (case_id,)).fetchall():
        orders.append(Order(row["order_id"], row["station"], row["size_band"],
                           frozenset(row["required_tags"] or ()), row["source"]))
    old_orders = [o for o in orders if o.source == "old"]
    new_orders = [o for o in orders if o.source == "new"]
    emergency = [
        Garment(row["garment_id"], row["size_band"], frozenset(row["tags"] or ()))
        for row in conn.execute(
            "SELECT garment_id, size_band, tags FROM sc_emergency_garments "
            "WHERE case_id=%s ORDER BY garment_id", (case_id,)).fetchall()
    ]
    return DemoCase(
        case_id=case_id, title=case_row["title"], stations=station_ids,
        station_names={"west": "西桥捐赠站", "market": "市集捐赠站"},
        shifts=shifts, old_orders=old_orders, new_orders=new_orders,
        emergency=emergency, threshold=str(case_row["threshold"]),
        seed=case_row["seed"] or 0,
    )


def restore_ledger(conn, case_id: str) -> CommitmentLedger:
    """从库中重建台账（含运行时状态、幂等记录与流水）。"""
    case = _reconstruct_case(conn, case_id)
    ledger = CommitmentLedger(case, threshold=case.threshold)
    ledger.orders.clear()
    for row in conn.execute("SELECT * FROM sc_orders WHERE case_id=%s", (case_id,)).fetchall():
        order = next(o for o in case.old_orders + case.new_orders if o.id == row["order_id"])
        ledger.orders[row["order_id"]] = OrderState(
            order=order, status=row["status"], seq=row["confirmed_seq"],
            decided_at=row["decided_at"].isoformat() if row["decided_at"] else None,
            decision=row["decision"], issuance=row["issuance"])
    ledger.emergency.clear()
    for row in conn.execute(
            "SELECT * FROM sc_emergency_garments WHERE case_id=%s", (case_id,)).fetchall():
        garment = next(g for g in case.emergency if g.id == row["garment_id"])
        ledger.emergency[row["garment_id"]] = EmergencyState(
            garment=garment, status=row["status"], issued_to=row["issued_to"],
            seq=row["issued_seq"],
            issued_at=row["issued_at"].isoformat() if row["issued_at"] else None)
    ledger.idempotency.clear()
    for row in conn.execute(
            "SELECT * FROM sc_idempotency WHERE case_id=%s", (case_id,)).fetchall():
        ledger.idempotency[row["key"]] = IdempotencyRecord(
            key=row["key"], fingerprint=row["fingerprint"], kind=row["kind"],
            response=row["response"],
            created_at=row["created_at"].isoformat() if row["created_at"] else "")
    ledger.journal.clear()
    max_seq = 0
    for row in conn.execute(
            "SELECT * FROM sc_journal WHERE case_id=%s ORDER BY seq", (case_id,)).fetchall():
        ledger.journal.append(JournalEntry(
            seq=row["seq"], at=row["created_at"].isoformat() if row["created_at"] else "",
            kind=row["kind"], order_id=row["order_id"], detail=row["detail"] or {}))
        max_seq = max(max_seq, row["seq"])
    ledger.seq = max_seq
    return ledger
