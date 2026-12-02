"""HTTP 层测试：用 TestClient + 内存台账与鉴权覆盖，不依赖 PostgreSQL/Redis。"""

import sys
import uuid
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.errors import Problem  # noqa: E402
from src.shiftcommit import routes as sc_routes  # noqa: E402
from src.shiftcommit.fixture import build_demo_case  # noqa: E402
from src.shiftcommit.ledger import CommitmentLedger  # noqa: E402


@pytest.fixture()
def client():
    ledger = CommitmentLedger(build_demo_case())
    app = FastAPI()
    app.include_router(sc_routes.router, prefix="/api")

    @app.exception_handler(Problem)
    async def problem_handler(_request, exc: Problem):
        return JSONResponse(status_code=exc.status,
                            content={"code": exc.code, "detail": exc.detail})

    analyst = {"id": str(uuid.uuid4()), "username": "analyst", "role": "analyst"}
    reader = {"id": str(uuid.uuid4()), "username": "reader", "role": "reader"}
    app.dependency_overrides[sc_routes.get_ledger] = lambda: ledger
    app.dependency_overrides[sc_routes._analyst] = lambda: analyst
    app.dependency_overrides[sc_routes.current_user] = lambda: reader
    with TestClient(app) as test_client:
        yield test_client, ledger


def test_case_and_readback_endpoints(client):
    http, _ledger = client
    r = http.get("/api/shift-commitment/case")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["case_id"] == "lingwan-two-station-joint-s24"
    assert body["policy"]["threshold_ratio"] == 0.9

    r = http.get("/api/shift-commitment/joint-distribution")
    assert r.status_code == 200
    assert r.json()["diagnostics"]["scenario_count"] == 40

    r = http.get("/api/shift-commitment/readback")
    assert r.status_code == 200
    assert len(r.json()["orders"]) == 12


def test_accept_idempotent_and_reject_via_http(client):
    http, ledger = client
    r = http.post("/api/shift-commitment/orders/NEW-01/accept",
                  headers={"Idempotency-Key": "http-k-accept-1"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "accepted"
    assert body["decision"]["coverage"]["covered_scenarios"] == 39

    r2 = http.post("/api/shift-commitment/orders/NEW-01/accept",
                   headers={"Idempotency-Key": "http-k-accept-1"})
    assert r2.status_code == 200
    assert r2.json()["replayed"] is True
    assert len([e for e in ledger.journal if e.kind == "order.accepted"]) == 1

    # 按规范顺序先确认 N2/N3（后确认者按当时余单合并），再确认 N4：
    # 此时合并集与 CLI 规范序列一致，N4 为 35/40，不通过九成。
    for oid, key in (("NEW-02", "http-k-accept-2"), ("NEW-03", "http-k-accept-3")):
        r = http.post(f"/api/shift-commitment/orders/{oid}/accept",
                      headers={"Idempotency-Key": key})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "accepted"
    r = http.post("/api/shift-commitment/orders/NEW-04/accept",
                  headers={"Idempotency-Key": "http-k-accept-4"})
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"
    assert r.json()["decision"]["coverage"]["covered_scenarios"] == 33
    assert r.json()["decision"]["coverage"]["passes"] is False


def test_issue_gate_block_then_success_and_readback(client):
    http, ledger = client
    for oid in ("NEW-01", "NEW-02", "NEW-03"):
        r = http.post(f"/api/shift-commitment/orders/{oid}/accept",
                     headers={"Idempotency-Key": f"http-acc-{oid}"})
        assert r.status_code == 200, r.text

    # 闸门不过：HTTP 409，且库存/订单不变
    r = http.post("/api/shift-commitment/emergency-issues",
                  json={"order_id": "NEW-01", "garment_id": "EMG-01"},
                  headers={"Idempotency-Key": "http-issue-block"})
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "issuance_gate_failed"
    assert ledger.emergency["EMG-01"].status == "available"

    # 闸门通过的发衣
    r = http.post("/api/shift-commitment/emergency-issues",
                  json={"order_id": "NEW-03", "garment_id": "EMG-01"},
                  headers={"Idempotency-Key": "http-issue-ok"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "written_off"
    assert body["issuance"]["stock_remaining_after"] == 5

    # 同键重试不重复扣
    r = http.post("/api/shift-commitment/emergency-issues",
                  json={"order_id": "NEW-03", "garment_id": "EMG-01"},
                  headers={"Idempotency-Key": "http-issue-ok"})
    assert r.status_code == 200
    assert r.json()["replayed"] is True
    assert [gid for gid, es in ledger.emergency.items() if es.status == "issued"] == ["EMG-01"]

    r = http.get("/api/shift-commitment/orders/NEW-03/readback")
    assert r.status_code == 200
    rb = r.json()
    assert rb["current_status"] == "written_off"
    assert rb["issuance"]["garment_id"] == "EMG-01"


def test_missing_order_and_evaluate_endpoint(client):
    http, _ledger = client
    r = http.get("/api/shift-commitment/orders/NOPE/readback")
    assert r.status_code == 404
    assert r.json()["code"] == "order_missing"

    r = http.post("/api/shift-commitment/evaluate", json={"order_ids": ["NEW-06"]})
    assert r.status_code == 200
    body = r.json()
    assert "coverage" in body
    # NEW-06 的低频组合无应急衣可抵，单单试算即 17/40（与引擎口径一致）
    assert body["coverage"]["covered_scenarios"] == 17
    assert body["coverage"]["passes"] is False

    r = http.post("/api/shift-commitment/evaluate", json={"order_ids": ["NOPE"]})
    assert r.status_code == 404
