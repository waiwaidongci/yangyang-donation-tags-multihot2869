"""台账测试：接单/发衣判定、幂等重试、闸门拒发、并发串行化与按单回读。"""

import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.shiftcommit.engine import Garment, Order, Scenario, Shift  # noqa: E402
from src.shiftcommit.fixture import DemoCase, build_demo_case  # noqa: E402
from src.shiftcommit.ledger import CommitmentLedger, LedgerProblem  # noqa: E402


def run_canonical_accepts(ledger, key_prefix="run"):
    receipts = {}
    for order in ledger.case.new_orders:
        receipts[order.id] = ledger.accept_order(
            order.id, key=f"{key_prefix}-accept-{order.id}", actor="tester")
    return receipts


def test_demo_canonical_decisions_are_stable_and_correct():
    ledger = CommitmentLedger(build_demo_case())
    receipts = run_canonical_accepts(ledger)
    expected = {
        "NEW-01": ("accepted", 39, True),
        "NEW-02": ("accepted", 39, True),
        "NEW-03": ("accepted", 37, True),
        "NEW-04": ("rejected", 33, False),
        "NEW-05": ("rejected", 35, False),
        "NEW-06": ("rejected", 17, False),
    }
    for oid, (status, covered, passes) in expected.items():
        r = receipts[oid]
        cov = r["decision"]["coverage"]
        assert r["status"] == status, oid
        assert cov["covered_scenarios"] == covered, oid
        assert cov["passes"] is passes, oid
    assert {k: v.status for k, v in ledger.orders.items()
            if k.startswith("NEW-")} == {
        "NEW-01": "accepted", "NEW-02": "accepted", "NEW-03": "accepted",
        "NEW-04": "rejected", "NEW-05": "rejected", "NEW-06": "rejected"}


def test_accept_retry_with_same_key_replays_without_new_journal():
    ledger = CommitmentLedger(build_demo_case())
    first = ledger.accept_order("NEW-01", key="K-ACCEPT-1")
    assert first["replayed"] is False
    journal_len = len(ledger.journal)
    assert len(ledger.idempotency) == 1

    replay = ledger.accept_order("NEW-01", key="K-ACCEPT-1")
    assert replay["replayed"] is True
    assert replay["status"] == "accepted"
    assert len(ledger.journal) == journal_len
    assert len(ledger.idempotency) == 1
    accepted_entries = [e for e in ledger.journal
                       if e.kind == "order.accepted" and e.order_id == "NEW-01"]
    assert len(accepted_entries) == 1


def test_same_key_with_different_payload_conflicts():
    ledger = CommitmentLedger(build_demo_case())
    ledger.accept_order("NEW-01", key="K-DUP")
    with pytest.raises(LedgerProblem) as ei:
        ledger.accept_order("NEW-02", key="K-DUP")
    assert ei.value.status == 409
    assert ei.value.code == "request_key_conflict"
    # 冲突不得改变 NEW-02 的待确认状态
    assert ledger.orders["NEW-02"].status == "pending"


def test_issue_success_deducts_stock_and_writes_off_order():
    ledger = CommitmentLedger(build_demo_case())
    run_canonical_accepts(ledger)
    receipt = ledger.issue_emergency("NEW-03", garment_id="EMG-01", key="K-ISSUE-1")
    assert receipt["status"] == "written_off"
    iss = receipt["issuance"]
    assert iss["garment_id"] == "EMG-01"
    assert iss["deducted_inventory"] is True
    assert iss["writeoff_order"] is True
    assert iss["stock_remaining_after"] == 5
    assert iss["gate"]["coverage"]["covered_scenarios"] == 37
    assert iss["gate"]["coverage"]["passes"] is True
    assert ledger.emergency["EMG-01"].status == "issued"
    assert ledger.emergency["EMG-01"].issued_to == "NEW-03"
    assert ledger.orders["NEW-03"].status == "written_off"
    assert sum(1 for es in ledger.emergency.values() if es.status == "available") == 5
    assert any(e.kind == "emergency.issued" and e.order_id == "NEW-03"
               for e in ledger.journal)


def test_issue_gate_failure_performs_no_mutation():
    ledger = CommitmentLedger(build_demo_case())
    run_canonical_accepts(ledger)
    with pytest.raises(LedgerProblem) as ei:
        ledger.issue_emergency("NEW-01", garment_id="EMG-01", key="K-BLOCK")
    assert ei.value.code == "issuance_gate_failed"
    assert ei.value.status == 409
    assert ei.value.payload["coverage"]["covered_scenarios"] == 35
    # 无扣库存、无核销、无成功幂等记录；只留一条拦截流水
    assert ledger.emergency["EMG-01"].status == "available"
    assert ledger.orders["NEW-01"].status == "accepted"
    assert ledger.orders["NEW-01"].issuance is None
    assert "K-BLOCK" not in ledger.idempotency
    assert any(e.kind == "emergency.issue_blocked" and e.order_id == "NEW-01"
               for e in ledger.journal)
    # 重试同一被拦请求：仍按当前余货重算并拒绝，依旧不产生变更
    with pytest.raises(LedgerProblem):
        ledger.issue_emergency("NEW-01", garment_id="EMG-01", key="K-BLOCK")
    assert ledger.emergency["EMG-01"].status == "available"


def test_issue_retry_with_same_key_does_not_double_deduct():
    ledger = CommitmentLedger(build_demo_case())
    run_canonical_accepts(ledger)
    ledger.issue_emergency("NEW-03", garment_id="EMG-01", key="K-ISSUE-2")
    journal_len = len(ledger.journal)
    replay = ledger.issue_emergency("NEW-03", garment_id="EMG-01", key="K-ISSUE-2")
    assert replay["replayed"] is True
    assert len(ledger.journal) == journal_len
    issued = [gid for gid, es in ledger.emergency.items() if es.status == "issued"]
    assert issued == ["EMG-01"]
    assert ledger.orders["NEW-03"].status == "written_off"


def test_readback_covers_every_order_with_basis():
    ledger = CommitmentLedger(build_demo_case())
    run_canonical_accepts(ledger)
    ledger.issue_emergency("NEW-03", garment_id="EMG-01", key="K-RB")
    rb = ledger.readback_all()
    assert len(rb["orders"]) == 12
    by_id = {o["order"]["id"]: o for o in rb["orders"]}
    for item in rb["orders"]:
        assert item["readback_lines"], item["order"]["id"]
    new03 = by_id["NEW-03"]
    assert new03["current_status"] == "written_off"
    assert new03["acceptance"]["action"] == "accept"
    assert new03["acceptance"]["coverage"]["covered_scenarios"] == 37
    assert new03["issuance"]["garment_id"] == "EMG-01"
    assert "核销" in new03["issuance"]["basis_zh"]
    old01 = by_id["OLD-W-01"]
    assert old01["acceptance"]["action"] == "legacy_commitment"
    assert old01["acceptance"]["included_in_decisions"]
    # 回读产物必须可 JSON 序列化
    import json
    json.dumps(rb, ensure_ascii=False, default=str)


def test_concurrent_same_key_accept_has_single_effect():
    ledger = CommitmentLedger(build_demo_case())
    barrier = threading.Barrier(8)

    def call(_):
        barrier.wait()
        return ledger.accept_order("NEW-02", key="K-CONC-ACCEPT")

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(call, range(8)))
    assert all(r["status"] == "accepted" for r in results)
    assert sum(1 for r in results if r.get("replayed")) == 7
    entries = [e for e in ledger.journal
               if e.kind == "order.accepted" and e.order_id == "NEW-02"]
    assert len(entries) == 1


def _race_case():
    """10 个情景常规货充足；应急库只有一件 E1，同时合 O1/O2。"""
    shifts = []
    for i in range(10):
        west = tuple(Garment(f"W{i}-{j}", "adult_m", frozenset({"warm"}), "west")
                     for j in range(4))
        shifts.append(Shift(f"S-{i:03d}", {"west": west, "market": ()}))
    return DemoCase(
        case_id="race-case", title="并发发衣竞态", stations=("west", "market"),
        station_names={"west": "西站", "market": "市集站"}, shifts=shifts,
        old_orders=[Order.create("O1", "west", "adult_m", "warm", source="old"),
                    Order.create("O2", "west", "adult_m", "warm", source="old")],
        new_orders=[], emergency=[Garment.create("E1", "adult_m", "warm")])


def test_concurrent_issue_of_one_garment_later_confirmation_uses_remaining_stock():
    ledger = CommitmentLedger(_race_case())
    barrier = threading.Barrier(2)
    outcomes = {}

    def issue(order_id):
        barrier.wait()
        try:
            r = ledger.issue_emergency(order_id, garment_id="E1", key=f"K-RACE-{order_id}")
            return ("ok", r["order_id"])
        except LedgerProblem as exc:
            return ("error", exc.code)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(issue, "O1"), pool.submit(issue, "O2")]
        outcomes = [f.result() for f in futures]
    oks = [x for x in outcomes if x[0] == "ok"]
    errs = [x for x in outcomes if x[0] == "error"]
    assert len(oks) == 1, outcomes
    assert len(errs) == 1 and errs[0][1] == "emergency_depleted", outcomes
    winner = oks[0][1]
    assert ledger.emergency["E1"].status == "issued"
    assert ledger.emergency["E1"].issued_to == winner
    assert ledger.orders[winner].status == "written_off"
    loser = "O2" if winner == "O1" else "O1"
    assert ledger.orders[loser].status == "old"


def test_concurrent_accept_batch_is_serialized_and_consistent():
    ledger = CommitmentLedger(build_demo_case())
    barrier = threading.Barrier(len(ledger.case.new_orders))

    def accept(order):
        barrier.wait()
        return ledger.accept_order(order.id, key=f"K-CONC-{order.id}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(accept, ledger.case.new_orders))
    assert len(results) == 6
    for r in results:
        assert r["status"] in ("accepted", "rejected")
        if r["status"] == "accepted":
            assert r["decision"]["coverage"]["passes"] is True
    pending = [oid for oid, st in ledger.orders.items() if st.status == "pending"]
    assert pending == []
    decision_entries = [e for e in ledger.journal
                        if e.kind in ("order.accepted", "order.rejected")]
    assert len(decision_entries) == 6


def test_dry_run_evaluate_does_not_mutate():
    ledger = CommitmentLedger(build_demo_case())
    before = {oid: st.status for oid, st in ledger.orders.items()}
    report = ledger.evaluate_set()  # 当前只有旧承诺
    assert report["coverage"]["passes"] is True
    assert report["coverage"]["covered_scenarios"] == 40
    probe = ledger.evaluate_set(["NEW-04"])
    assert "scenario_evidence" in probe
    after = {oid: st.status for oid, st in ledger.orders.items()}
    assert before == after
