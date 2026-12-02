"""两站同班联合承诺的 HTTP 接口（挂在 ``/api/shift-commitment``）。

写操作要求 analyst 角色；读操作要求任意已登录用户。幂等键与并发
串行化由 ``CommitmentLedger`` 保证；路由只做参数与错误转换。
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header

from src.enums import Role
from src.errors import Problem
from src.security import current_user, require

from .engine import joint_distribution_diagnostics
from .fixture import build_demo_case
from .ledger import CommitmentLedger, LedgerProblem
from .schemas import EvaluateRequest, IssueRequest

router = APIRouter(prefix="/shift-commitment", tags=["Two-station commitment"])

_analyst = require(Role.ANALYST)

_default_ledger: CommitmentLedger | None = None


def get_ledger() -> CommitmentLedger:
    """进程内默认台账：由固定种子的演示案例确定性初始化。

    生产部署若要跨进程持久化，可在此换成 ``sql_store.SqlCommitmentLedger``
    （实现相同方法）；测试通过 ``dependency_overrides[get_ledger]`` 注入内存台账。
    """
    global _default_ledger
    if _default_ledger is None:
        _default_ledger = CommitmentLedger(build_demo_case())
    return _default_ledger


def _actor(user: dict[str, Any]) -> str:
    return str(user.get("username") or user.get("id") or "analyst")


def _raise_problem(exc: LedgerProblem) -> None:
    raise Problem(exc.status, exc.code, exc.detail) from exc


@router.get("/case", summary="案例口径、政策与当前计数")
def case_overview(ledger: CommitmentLedger = Depends(get_ledger),
                  _user=Depends(current_user)) -> dict[str, Any]:
    full = ledger.readback_all()
    return {
        "case_id": full["case_id"],
        "title": full["title"],
        "policy": full["policy"],
        "station_names": full["station_names"],
        "counts": full["counts"],
        "emergency_stock": {"total": full["emergency_stock"]["total"],
                            "available": full["emergency_stock"]["available"],
                            "issued": full["emergency_stock"]["issued"]},
        "order_status": [{"order_id": o["order"]["id"], "station": o["order"]["station"],
                          "status": o["current_status"]} for o in full["orders"]],
    }


@router.get("/joint-distribution", summary="历班两站同班联合分布估计与诊断")
def joint_distribution(ledger: CommitmentLedger = Depends(get_ledger),
                       _user=Depends(current_user)) -> dict[str, Any]:
    return {
        "estimator": "empirical_joint_paired_shifts",
        "scenarios": [{"shift_id": sc.shift_id, "weight": str(sc.weight),
                       "west_garments": len(sc.arrivals.get("west", ())),
                       "market_garments": len(sc.arrivals.get("market", ()))}
                      for sc in ledger.scenarios],
        "diagnostics": joint_distribution_diagnostics(ledger.scenarios, ledger.stations),
    }


@router.get("/readback", summary="按单回读全部接单与发衣依据")
def readback_all(ledger: CommitmentLedger = Depends(get_ledger),
                 _user=Depends(current_user)) -> dict[str, Any]:
    return ledger.readback_all()


@router.get("/orders/{order_id}/readback", summary="按单回读接单和发衣依据")
def readback_order(order_id: str,
                   ledger: CommitmentLedger = Depends(get_ledger),
                   _user=Depends(current_user)) -> dict[str, Any]:
    try:
        return ledger.readback_order(order_id)
    except LedgerProblem as exc:
        _raise_problem(exc)


@router.post("/orders/{order_id}/accept", summary="确认接新单（九成情景闸门）",
             status_code=200)
def accept_order(
    order_id: str,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    ledger: CommitmentLedger = Depends(get_ledger),
    user=Depends(_analyst),
) -> dict[str, Any]:
    try:
        return ledger.accept_order(order_id, key=key, actor=_actor(user))
    except LedgerProblem as exc:
        _raise_problem(exc)


@router.post("/emergency-issues", summary="提前发共用应急衣（过闸后扣库存并核销）",
             status_code=200)
def issue_emergency(
    body: IssueRequest,
    key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=96)] = None,
    ledger: CommitmentLedger = Depends(get_ledger),
    user=Depends(_analyst),
) -> dict[str, Any]:
    try:
        return ledger.issue_emergency(body.order_id, garment_id=body.garment_id,
                                      key=key, actor=_actor(user) or body.actor)
    except LedgerProblem as exc:
        _raise_problem(exc)


@router.post("/evaluate", summary="只读试算承诺集的情景覆盖率")
def evaluate(body: EvaluateRequest,
             ledger: CommitmentLedger = Depends(get_ledger),
             _user=Depends(current_user)) -> dict[str, Any]:
    try:
        return ledger.evaluate_set(body.order_ids)
    except LedgerProblem as exc:
        _raise_problem(exc)
