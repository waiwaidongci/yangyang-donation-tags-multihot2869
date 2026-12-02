"""纯引擎测试：标准库 + pytest，不依赖数据库与网络。

覆盖：九成阈值的含边界比较、多标签/尺码/唯一性匹配、站点亲和、
共用应急衣“同一情景最多抵一单”、联合情景配对校验、确定性，
以及一个小规模暴力 oracle 对拍。
"""

import itertools
import random
import sys
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.shiftcommit.engine import (  # noqa: E402
    Garment, Order, Scenario, Shift, build_scenarios, evaluate_commitment,
    garment_matches_order, maximum_matching, scenario_feasibility,
)
from src.shiftcommit.fixture import build_demo_case  # noqa: E402


def g(gid, size="adult_m", tags="warm", station="west"):
    return Garment.create(gid, size, tags, station)


def o(oid, station="west", size="adult_m", tags="warm", source="new"):
    return Order.create(oid, station, size, tags, source)


def scenario_with(west=(), market=()):
    return Scenario("S-1", Fraction(1, 1),
                    {"west": tuple(west), "market": tuple(market)})


# ---------------------------------------------------------------- threshold

@pytest.mark.parametrize("covered,total,expected", [
    (9, 10, True),    # 正好九成，“至少”含等号
    (8, 10, False),
    (36, 40, True),  # 0.9 边界（演示案例的关键计数）
    (35, 40, False),
    (40, 40, True),
    (0, 10, False),
])
def test_threshold_is_inclusive_and_exact(covered, total, expected):
    shifts = []
    for i in range(total):
        if i < covered:
            west = (g(f"gw{i}", tags="warm"),)
        else:
            west = (g(f"gb{i}", tags="hood"),)
        shifts.append(scenario_with(west=west))
    report = evaluate_commitment([o("O1")], shifts, emergency=[])
    assert report.covered_scenarios == covered
    assert report.passes is expected


# ------------------------------------------------------- matching basics

def test_multi_label_size_and_tag_requirements():
    order = o("O1", tags="warm.hood")
    assert not garment_matches_order(g("a", tags="warm"), order)
    assert not garment_matches_order(g("b", size="adult_s", tags="warm.hood"), order)
    assert garment_matches_order(g("c", tags="warm.hood.easy_zip"), order)


def test_one_garment_cannot_serve_two_orders():
    orders = [o("O1"), o("O2")]
    one = [g("G1")]
    assignment = maximum_matching(orders, one)
    assert len(assignment) == 1
    with_two = [g("G1"), g("G2")]
    assignment2 = maximum_matching(orders, with_two)
    assert len(assignment2) == 2
    assert len(set(assignment2.values())) == 2


def test_station_affinity_enforced_for_regular_arrivals():
    order = o("O1", station="west")
    market_only = scenario_with(market=(g("M1", station="market"),))
    assert scenario_feasibility([order], market_only, []).feasible is False
    pooled = scenario_feasibility([order], market_only, [], station_affinity=False)
    assert pooled.feasible is True


# ------------------------------------------------------------- emergency

def test_emergency_rescues_single_order_shared_across_stations():
    order = o("O1", station="west", tags="warm.hood")
    sc = scenario_with(west=(), market=())
    emg = [Garment.create("E1", "adult_m", "warm.hood")]
    evidence = scenario_feasibility([order], sc, emg)
    assert evidence.feasible is True
    assert evidence.emergency_order_id == "O1"
    assert evidence.emergency_garment_id == "E1"
    assert evidence.assignments["O1"] == "E1"


def test_emergency_can_offset_at_most_one_order_per_scenario():
    orders = [o("O1"), o("O2")]
    sc = scenario_with()  # 两站常规来货为空
    emg = [Garment.create("E1", "adult_m", "warm"),
           Garment.create("E2", "adult_m", "warm")]
    evidence = scenario_feasibility(orders, sc, emg)
    assert evidence.feasible is False
    assert evidence.reason  # 给出失败依据


def test_regular_match_does_not_use_emergency():
    order = o("O1")
    sc = scenario_with(west=(g("G1"),))
    emg = [Garment.create("E1", "adult_m", "warm")]
    evidence = scenario_feasibility([order], sc, emg)
    assert evidence.feasible is True
    assert evidence.emergency_order_id is None
    assert evidence.assignments["O1"] == "G1"


def test_emergency_garment_uniqueness_in_witness():
    # 一单被应急配出时，其余单走常规；应急衣不会同时出现在两个单上。
    orders = [o("O1", tags="warm"), o("O2", tags="hood")]
    sc = scenario_with(west=(g("G-hood", tags="hood"),))
    emg = [Garment.create("E-warm", "adult_m", "warm")]
    evidence = scenario_feasibility(orders, sc, emg)
    assert evidence.feasible is True
    assigned = list(evidence.assignments.values())
    assert len(assigned) == len(set(assigned)) == 2


# ------------------------------------------------------- distribution io

def test_build_scenarios_pairs_stations_and_weights():
    shifts = [
        Shift("S-001", {"west": (g("w1", station="west"),),
                        "market": (g("m1", station="market"),)}),
        Shift("S-002", {"west": (g("w2", station="west"),),
                        "market": (g("m2", station="market"),)}),
    ]
    scenarios = build_scenarios(shifts, ("west", "market"))
    assert len(scenarios) == 2
    assert all(sc.weight == Fraction(1, 2) for sc in scenarios)
    bad = [Shift("S-003", {"west": (g("w3", station="west"),)})]
    with pytest.raises(ValueError):
        build_scenarios(bad, ("west", "market"))
    with pytest.raises(ValueError):
        build_scenarios([], ("west", "market"))


def test_matching_deterministic():
    case = build_demo_case()
    scenarios = build_scenarios(case.shifts, case.stations)
    rep1 = evaluate_commitment(case.old_orders + case.new_orders, scenarios, case.emergency)
    rep2 = evaluate_commitment(case.old_orders + case.new_orders, scenarios, case.emergency)
    assert [e.to_dict() for e in rep1.evidence] == [e.to_dict() for e in rep2.evidence]


def test_demo_fixture_shape_and_seed_determinism():
    case1 = build_demo_case()
    case2 = build_demo_case()
    assert len(case1.shifts) == 40
    assert len(case1.old_orders) == 6
    assert len(case1.new_orders) == 6
    assert len(case1.emergency) == 6
    assert case1.to_dict() == case2.to_dict()
    # 每个历班都有两站配对来货且衣 id 全局唯一
    ids = [gar.id for sh in case1.shifts for st in case1.stations
           for gar in sh.garments_at(st)]
    assert len(ids) == len(set(ids))


# --------------------------------------------- brute-force oracle crosscheck

def _brute_feasible(orders, scenario, emergency, affinity=True):
    """独立暴力判定：DFS 枚举订单→衣物的单射，限制应急配单数 <=1。"""
    candidates = {}
    for order in orders:
        regular = [gar for st in scenario.arrivals.values() for gar in st]
        choices = [gar for gar in regular
                   if garment_matches_order(gar, order, affinity)]
        choices += [gar for gar in emergency if garment_matches_order(gar, order, False)]
        # 同 id 去重（常规与应急池不相交，这里仅保险）
        seen, uniq = set(), []
        for gar in choices:
            if gar.id not in seen:
                seen.add(gar.id)
                uniq.append(gar)
        candidates[order.id] = uniq

    order_ids = [o.id for o in orders]
    garment_owner: dict[str, str] = {}

    def dfs(idx: int, emergency_used: int) -> bool:
        if idx == len(order_ids):
            return True
        oid = order_ids[idx]
        order = next(o for o in orders if o.id == oid)
        for gar in candidates[oid]:
            is_emergency = gar.station is None
            if is_emergency and emergency_used >= 1:
                continue
            if gar.id in garment_owner:
                continue
            garment_owner[gar.id] = oid
            if dfs(idx + 1, emergency_used + (1 if is_emergency else 0)):
                return True
            del garment_owner[gar.id]
        return False

    return dfs(0, 0)


def test_engine_matches_brute_force_oracle_on_random_worlds():
    rng = random.Random(424242)
    tags_pool = ("warm", "hood", "easy_zip", "washable", "rain_shell")
    sizes = ("adult_m", "adult_l", "child_s")
    for trial in range(300):
        stations = ("west", "market")
        arrivals = {}
        for st in stations:
            n = rng.randrange(0, 5)
            arrivals[st] = tuple(
                Garment(f"R-{trial}-{st}-{j}", rng.choice(sizes),
                        frozenset(rng.sample(tags_pool, rng.randrange(1, 3))), st)
                for j in range(n)
            )
        scenario = Scenario(f"T{trial}", Fraction(1), arrivals)
        orders = [
            Order(f"O{j}", rng.choice(stations), rng.choice(sizes),
                  frozenset(rng.sample(tags_pool, rng.randrange(1, 3))))
            for j in range(rng.randrange(1, 5))
        ]
        emergency = [
            Garment(f"E-{trial}-{j}", rng.choice(sizes),
                    frozenset(rng.sample(tags_pool, rng.randrange(1, 3))))
            for j in range(rng.randrange(0, 4))
        ]
        got = scenario_feasibility(orders, scenario, emergency).feasible
        want = _brute_feasible(orders, scenario, emergency)
        assert got == want, f"trial {trial}: engine={got} oracle={want}"
