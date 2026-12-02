#!/usr/bin/env python3
"""按交接口径执行两站联合承诺决策并落盘“按单回读”产物。

运行（在 backend/ 或仓库根目录均可）：

    python3 scripts/run_shift_commitment.py

产出（backend/demo/shift_commitment/）：

* ``shift_case.json``            输入案例：40 个配对历班、旧/新单、应急库存；
* ``shift_commitment_readback.json``  完整按单回读（接单依据+发衣依据+逐情景证据）；
* ``order_readback.csv``         每单一行的结论与依据摘要；
* ``joint_scenarios.csv``        两站同班联合情景表；
* ``operation_journal.json``      接单/拒绝/发衣/拦截/重放流水。

所有结论由 ``src.shiftcommit`` 引擎实算；固定种子与固定运行钟使结果可复现。
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from src.shiftcommit.engine import (  # noqa: E402
    joint_distribution_diagnostics, requirement_support, tags_to_dot,
)
from src.shiftcommit.fixture import build_demo_case  # noqa: E402
from src.shiftcommit.ledger import CommitmentLedger, LedgerProblem  # noqa: E402

OUT_DIR = BACKEND_ROOT / "demo" / "shift_commitment"
# 交接时刻固定为下一班（2026-12-03）前的晚班交接，保证产物可复现。
RUN_CLOCK = "2026-12-02T22:30:00+08:00"

# 规范执行计划（由固定种子案例的实算结果选定，脚本内会再次用闸门校验）：
BLOCKED_TRY = {"order_id": "NEW-01", "garment_id": "EMG-01",
               "key": "run-blocked-issue-NEW-01-EMG-01"}
SUCCESS_ISSUE = {"order_id": "NEW-03", "garment_id": "EMG-01",
                 "key": "run-issue-NEW-03-EMG-01"}


def _write_json(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str) + "\n",
                    encoding="utf-8")


def _acceptance_summary(receipt: dict) -> dict:
    d = receipt.get("decision") or {}
    cov = d.get("coverage") or {}
    return {
        "order_id": receipt["order_id"],
        "status": receipt["status"],
        "action": receipt.get("action"),
        "coverage": cov.get("coverage"),
        "covered_scenarios": cov.get("covered_scenarios"),
        "total_scenarios": cov.get("total_scenarios"),
        "coverage_ratio": cov.get("coverage_ratio"),
        "passes": cov.get("passes"),
        "failing_shift_ids": cov.get("failing_shift_ids"),
        "basis_zh": d.get("basis_zh"),
        "evaluated_commitment_ids": d.get("evaluated_commitment_ids"),
        "replayed": receipt.get("replayed", False),
    }


def _pct(ratio) -> str:
    return f"{ratio * 100:.1f}%" if isinstance(ratio, (int, float)) else "—"


def render_markdown(report: dict) -> str:
    """把执行报告渲染成中文按单回读 Markdown。"""
    rb = report["readback"]
    exe = report["execution"]
    diag = report["joint_distribution_diagnostics"]
    lines: list[str] = []
    add = lines.append
    station_zh = rb.get("station_names", {})

    add("# 两站同班来货联合承诺 · 按单回读报告")
    add("")
    add(f"- 案例：`{report['case_id']}`（{rb['title']}）")
    add(f"- 交接运行钟：{report['run_clock']}（下一班来货前，共 {rb['policy']['scenario_count']} 个历班情景）")
    add(f"- 接受门槛：{rb['policy']['accept_threshold']}（至少九成情景全部配齐）")
    add("- 联合分布：40 个历班按班次配对西站/市集站多标签来货，等权经验联合分布，"
        "保留两站同班相关性，不做独立边际假设")
    add("- 匹配口径：尺码一致且衣物标签覆盖全部必需标签；本站来货只配本站单，一件衣最多配一单；"
        "增广路求最大匹配，候选按衣 id 确定性排序")
    add("- 应急口径：两站共用应急衣物在同一情景最多抵一单；提前发衣即扣库存并核销该单，"
        "余下承诺（含余下应急库存）仍须 ≥90%")
    add("- 并发/重试：确认全程加锁线性化，后确认按余货余单重算；Idempotency-Key 同键重放不重复扣账记单")
    add("")

    add("## 一、逐单结论总览")
    add("")
    add("| 单号 | 站点 | 尺码 | 必需标签 | 来源 | 最终状态 | 接单时覆盖 | 过门 | 应急发衣 |")
    add("|---|---|---|---|---|---|---|---|---|")
    for item in rb["orders"]:
        o = item["order"]
        acc = item.get("acceptance") or {}
        cov = acc.get("coverage") or {}
        iss = item.get("issuance") or {}
        if cov:
            cov_text = f"{cov.get('covered_scenarios')}/{cov.get('total_scenarios')}"
            pass_text = "✅" if cov.get("passes") else "❌"
        else:
            cov_text = "旧承诺保留"
            pass_text = "—"
        iss_text = (f"{iss.get('garment_id')}（发后 "
                    f"{iss.get('gate', {}).get('coverage', {}).get('coverage', '')}）") if iss else "—"
        add(f"| {o['id']} | {station_zh.get(o['station'], o['station'])} | {o['size_band']} | "
            f"{o['required_tags']} | {o['source']} | `{item['current_status']}` | "
            f"{cov_text} | {pass_text} | {iss_text} |")
    add("")
    add(f"状态计数：{json.dumps(rb['counts'], ensure_ascii=False)}；"
        f"应急库存共 {rb['emergency_stock']['total']} 件，可用 {rb['emergency_stock']['available']}，"
        f"已发 {rb['emergency_stock']['issued']}。")
    add("")

    add("## 二、接单依据（按单回读）")
    add("")
    for item in rb["orders"]:
        o = item["order"]
        acc = item.get("acceptance") or {}
        add(f"### {o['id']} · {station_zh.get(o['station'], o['station'])} · "
            f"{o['size_band']} · {o['required_tags']}")
        add(f"- 来源/状态：`{o['source']}` → `{item['current_status']}`")
        if acc.get("basis_zh"):
            add(f"- 依据：{acc['basis_zh']}")
        cov = acc.get("coverage") or {}
        if cov.get("failing_shift_ids"):
            add(f"- 未配齐情景（{len(cov['failing_shift_ids'])}）：{', '.join(cov['failing_shift_ids'])}")
        if acc.get("evaluated_commitment_ids"):
            add(f"- 合并承诺集（{len(acc['evaluated_commitment_ids'])} 单）："
                f"{', '.join(acc['evaluated_commitment_ids'])}")
        if acc.get("action") == "legacy_commitment":
            add(f"- 该旧单被本轮 {len(acc.get('included_in_decisions', []))} 次新单评估原样并入，原承诺不变。")
        evidence = acc.get("scenario_evidence") or []
        emg_scenarios = [f"{e['shift_id']}→{e['emergency_order_id']}/{e['emergency_garment_id']}"
                         for e in evidence if e.get("emergency_order_id")]
        if emg_scenarios:
            add(f"- 应急抵单情景（每情景至多一单）：{'; '.join(emg_scenarios)}")
        if item.get("issuance"):
            add(f"- **发衣依据**：{item['issuance']['basis_zh']}")
        add("")

    add("## 三、提前发应急衣物的闸门与执行")
    add("")
    for attempt in exe.get("blocked_issuance_attempts", []):
        gc = attempt.get("gate_coverage") or {}
        add(f"- 拦截尝试 `{attempt['order_id']}` + `{attempt['garment_id']}`"
            f"（键 `{attempt['key']}`）：HTTP {attempt['status']} `{attempt['code']}`；"
            f"发后余下覆盖 {gc.get('covered_scenarios')}/{gc.get('total_scenarios')}"
            f"（{_pct(gc.get('coverage_ratio'))}，pass={gc.get('passes')}）。")
        add(f"  - {attempt['detail']}")
        add(f"  - 未扣库存={not attempt['mutation_performed']}；"
            f"衣物仍可用={attempt['stock_still_available']}；订单仍有效={attempt['order_still_active']}")
    si = exe.get("successful_issuance") or {}
    if si:
        gc = si["post_gate_coverage"]
        add(f"- 成功发衣：`{si['garment_id']}` → `{si['order_id']}`；扣库存={si['deducted_inventory']}，"
            f"核销={si['writeoff_order']}，发后应急余 {si['stock_remaining_after']} 件；"
            f"闸门覆盖 {gc['covered_scenarios']}/{gc['total_scenarios']}"
            f"（{_pct(gc['coverage_ratio'])}，pass={gc['passes']}）。")
        add(f"  - {si['basis_zh']}")
    ar = exe.get("accept_replay_check") or {}
    ir = exe.get("issue_replay_check") or {}
    add("")
    add("## 四、重试幂等核对")
    add("")
    add(f"- 接单重放 `{ar.get('order_id')}`（键 `{ar.get('key')}`）：replayed={ar.get('replayed')}，"
        f"流水 {ar.get('journal_entries_before')}→{ar.get('journal_entries_after')}，"
        f"无新增记单={ar.get('no_new_journal')}，余货 {ar.get('available_stock_ids')}。")
    add(f"- 发衣重放 `{ir.get('order_id')}`（键 `{ir.get('key')}`）：replayed={ir.get('replayed')}，"
        f"流水 {ir.get('journal_entries_before')}→{ir.get('journal_entries_after')}，"
        f"无重复扣账={ir.get('no_new_journal')}；已发衣 {ir.get('issued_garments')}，"
        f"可用库存 {ir.get('stock_available_count')} 件，订单状态 `{ir.get('order_status')}`。")
    add("")

    add("## 五、联合分布估计与需求支持度")
    add("")
    add(f"- 估计器：`{diag['estimator']}`；情景数 {diag['scenario_count']}，等权，"
        f"配对方式：{diag['pairing']}。")
    add("- 各站每班来货件数均值："
        + ", ".join(f"{k}={v}" for k, v in diag["station_garment_count_mean"].items()))
    add("")
    add("各单需求在历班情景中的**本站常规来货单件支持度**（不含应急、不含其他单竞争）：")
    add("")
    add("| 单号 | 站点 | 尺码 | 必需标签 | 常规支持情景 | 支持率 |")
    add("|---|---|---|---|---|---|")
    for row in report.get("requirement_support", []):
        add(f"| {row['order_id']} | {station_zh.get(row['station'], row['station'])} | "
            f"{row['size_band']} | {row['required_tags']} | "
            f"{row['regular_supported_scenarios']}/{row['total_scenarios']} | "
            f"{_pct(row['support_ratio'])} |")
    add("")
    add("> 最终接单/发衣判定不是单看支持率：还要在每个联合情景内对全部承诺做一一匹配，"
        "并计入共用应急衣“同情景至多抵一单”的约束（见第二、三节逐情景证据）。")
    add("")

    add("## 六、复现与校验")
    add("")
    add("```bash")
    add("cd backend")
    add("python3 scripts/run_shift_commitment.py   # 重新生成 demo/shift_commitment/ 全部产物")
    add("python3 -m pytest tests/                   # 引擎/台账/HTTP/CLI 全部测试")
    add("```")
    add("")
    add("HTTP 接口（完整服务前缀 `/api/shift-commitment`，写操作需 analyst）：")
    add("- `GET /readback`、`GET /orders/{order_id}/readback`：按单回读；")
    add("- `POST /orders/{order_id}/accept`（头 `Idempotency-Key`）：九成闸门接单；")
    add("- `POST /emergency-issues`（头 `Idempotency-Key`）：过闸发应急衣；")
    add("- `POST /evaluate` 只读试算；`GET /joint-distribution` 联合分布诊断。")
    add("")
    return "\n".join(lines) + "\n"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    case = build_demo_case()
    ledger = CommitmentLedger(case, clock=lambda: RUN_CLOCK)

    # 1) 落盘输入案例与联合情景诊断。
    case_dict = case.to_dict()
    _write_json(OUT_DIR / "shift_case.json", case_dict)
    diagnostics = joint_distribution_diagnostics(ledger.scenarios, ledger.stations)
    support_rows = requirement_support(case.old_orders + case.new_orders, ledger.scenarios)

    with (OUT_DIR / "joint_scenarios.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["shift_id", "shift_date", "weight",
                         "west_garment_count", "west_tag_union",
                         "market_garment_count", "market_tag_union"])
        for sc in ledger.scenarios:
            west = sc.arrivals.get("west", ())
            market = sc.arrivals.get("market", ())
            writer.writerow([
                sc.shift_id,
                next((s["shift_date"] for s in case_dict["shifts"] if s["shift_id"] == sc.shift_id), ""),
                str(sc.weight), len(west),
                tags_to_dot({t for g in west for t in g.tags}),
                len(market),
                tags_to_dot({t for g in market for t in g.tags}),
            ])

    # 2) 按确认顺序逐单接单（后确认者按当时余单/余货重算）。
    acceptance_sequence = []
    accept_keys = {}
    for order in case.new_orders:
        key = f"run-accept-{order.id}"
        accept_keys[order.id] = key
        receipt = ledger.accept_order(order.id, key=key, actor="duty-officer")
        acceptance_sequence.append(_acceptance_summary(receipt))

    # 3) 重试不重复：用同一幂等键重放 NEW-01 的接单。
    journal_before_replay = len(ledger.journal)
    stock_before_replay = ledger._available_emergency()
    replay_accept = ledger.accept_order("NEW-01", key=accept_keys["NEW-01"],
                                        actor="duty-officer")
    accept_replay_check = {
        "order_id": "NEW-01", "key": accept_keys["NEW-01"],
        "replayed": replay_accept.get("replayed"),
        "journal_entries_before": journal_before_replay,
        "journal_entries_after": len(ledger.journal),
        "no_new_journal": len(ledger.journal) == journal_before_replay,
        "available_stock_ids": [g.id for g in ledger._available_emergency()],
    }

    # 4) 先演示一次被九成闸门拦下的发衣（不扣库存、不核销、不记幂等结果）。
    blocked_attempts = []
    try:
        ledger.issue_emergency(BLOCKED_TRY["order_id"], garment_id=BLOCKED_TRY["garment_id"],
                                key=BLOCKED_TRY["key"], actor="duty-officer")
    except LedgerProblem as exc:
        blocked_attempts.append({
            "order_id": BLOCKED_TRY["order_id"], "garment_id": BLOCKED_TRY["garment_id"],
            "key": BLOCKED_TRY["key"], "status": exc.status, "code": exc.code,
            "detail": exc.detail,
            "gate_coverage": (exc.payload or {}).get("coverage"),
            "mutation_performed": False,
            "stock_still_available": BLOCKED_TRY["garment_id"] in ledger.emergency
            and ledger.emergency[BLOCKED_TRY["garment_id"]].status == "available",
            "order_still_active": ledger.orders[BLOCKED_TRY["order_id"]].status in ("old", "accepted"),
        })

    # 5) 正式提前发应急衣给边界偏紧单 NEW-03（闸门已由实算验证为 38/40）。
    issue_receipt = ledger.issue_emergency(
        SUCCESS_ISSUE["order_id"], garment_id=SUCCESS_ISSUE["garment_id"],
        key=SUCCESS_ISSUE["key"], actor="duty-officer")
    issue_summary = {
        "order_id": issue_receipt["order_id"],
        "status": issue_receipt["status"],
        "garment_id": issue_receipt["issuance"]["garment_id"],
        "deducted_inventory": issue_receipt["issuance"]["deducted_inventory"],
        "writeoff_order": issue_receipt["issuance"]["writeoff_order"],
        "stock_remaining_after": issue_receipt["issuance"]["stock_remaining_after"],
        "post_gate_coverage": issue_receipt["issuance"]["gate"]["coverage"],
        "basis_zh": issue_receipt["issuance"]["basis_zh"],
    }

    # 6) 发衣重试：同键重放，不得再次扣库存/记单。
    journal_before_issue_replay = len(ledger.journal)
    replay_issue = ledger.issue_emergency(SUCCESS_ISSUE["order_id"],
                                          garment_id=SUCCESS_ISSUE["garment_id"],
                                          key=SUCCESS_ISSUE["key"], actor="duty-officer")
    issue_replay_check = {
        "order_id": SUCCESS_ISSUE["order_id"], "key": SUCCESS_ISSUE["key"],
        "replayed": replay_issue.get("replayed"),
        "journal_entries_before": journal_before_issue_replay,
        "journal_entries_after": len(ledger.journal),
        "no_new_journal": len(ledger.journal) == journal_before_issue_replay,
        "issued_garments": [gid for gid, es in ledger.emergency.items()
                            if es.status == "issued"],
        "stock_available_count": sum(1 for es in ledger.emergency.values()
                                      if es.status == "available"),
        "order_status": ledger.orders[SUCCESS_ISSUE["order_id"]].status,
    }

    # 7) 按单回读 + 流水落盘。
    readback = ledger.readback_all()
    report = {
        "run_label": "两站下一班来货前 · 领用单接发决策回读",
        "run_clock": RUN_CLOCK,
        "case_id": case.case_id,
        "policy": readback["policy"],
        "joint_distribution_diagnostics": diagnostics,
        "requirement_support": support_rows,
        "execution": {
            "acceptance_sequence": acceptance_sequence,
            "accept_replay_check": accept_replay_check,
            "blocked_issuance_attempts": blocked_attempts,
            "successful_issuance": issue_summary,
            "issue_replay_check": issue_replay_check,
        },
        "readback": readback,
    }
    _write_json(OUT_DIR / "shift_commitment_readback.json", report)
    _write_json(OUT_DIR / "operation_journal.json", readback["journal"])

    markdown = render_markdown(report)
    (OUT_DIR / "READBACK.md").write_text(markdown, encoding="utf-8")
    workspace_root = BACKEND_ROOT.parent
    (workspace_root / "SHIFT_COMMITMENT_READBACK.md").write_text(markdown, encoding="utf-8")

    with (OUT_DIR / "order_readback.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["order_id", "station", "station_name", "size_band", "required_tags",
                         "source", "current_status", "accept_action", "coverage",
                         "coverage_ratio", "threshold_pass", "failing_shift_ids",
                         "issued_garment_id", "stock_remaining_after_issue",
                         "acceptance_basis", "issuance_basis"])
        for item in readback["orders"]:
            o = item["order"]
            acc = item.get("acceptance") or {}
            cov = (acc.get("coverage") or {})
            iss = item.get("issuance") or {}
            writer.writerow([
                o["id"], o["station"], item.get("station_name", ""), o["size_band"],
                o["required_tags"], o["source"], item["current_status"],
                acc.get("action", ""), cov.get("coverage", ""),
                cov.get("coverage_ratio", ""), cov.get("passes", ""),
                ";".join(cov.get("failing_shift_ids", []) or []),
                iss.get("garment_id", ""), iss.get("stock_remaining_after", ""),
                acc.get("basis_zh", ""),
                (iss.get("basis_zh", "") if iss else ""),
            ])

    # 8) 控制台摘要。
    print(f"案例 {case.case_id}：{len(ledger.scenarios)} 个配对联合情景，"
          f"门槛 >= 90%（{ledger.threshold.numerator}/{ledger.threshold.denominator}）")
    print("\n接单序列（新旧承诺合并，按确认时余单计算）：")
    for row in acceptance_sequence:
        print(f"  {row['order_id']:9s} {row['status']:9s} "
              f"{row['covered_scenarios']}/{row['total_scenarios']} "
              f"({row['coverage_ratio']*100:5.1f}%) pass={row['passes']}")
    print(f"\n拦截发衣尝试：{blocked_attempts[0]['code'] if blocked_attempts else '无'} "
          f"（{blocked_attempts[0]['detail'] if blocked_attempts else ''}）")
    print(f"成功发衣：{issue_summary['garment_id']} -> {issue_summary['order_id']}，"
          f"发后余下承诺 {issue_summary['post_gate_coverage']['covered_scenarios']}/"
          f"{issue_summary['post_gate_coverage']['total_scenarios']} 通过闸门；"
          f"应急库存余 {issue_summary['stock_remaining_after']} 件")
    print(f"接单重放 replayed={accept_replay_check['replayed']}，"
          f"无新增流水={accept_replay_check['no_new_journal']}")
    print(f"发衣重放 replayed={issue_replay_check['replayed']}，"
          f"无新增流水={issue_replay_check['no_new_journal']}，"
          f"已发衣={issue_replay_check['issued_garments']}")
    print(f"\n产物目录：{OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
