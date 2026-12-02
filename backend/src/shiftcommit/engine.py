"""两站同班来货的联合分布与九成情景承诺决策。

口径（与交接规则逐条对应）：

* 历班记录按``班次``把西站、市集站的多标签来货配成同一联合情景，
  经验联合分布即 ``1 / 历班数`` 的情景权重，不假设两站独立；
* 每个情景内，领用单按``站点 + 尺码 + 全部必需标签``与本站来货做
  一一匹配（一件衣物最多配一单），可用增广路保证最大匹配；
* 共用应急衣物是两站之外的确定性共享库存，但在**同一情景内最多
  抵一单**：要么不用应急，要么恰有一单由一件应急衣物配出；
* ``新旧承诺合在一起``评估：旧承诺（已接单）原样保留，与本轮已确认
  接单的新单、待确认新单组成承诺集；
* 覆盖率 = 可配齐情景数 / 历班情景数，``覆盖率 >= 0.90``（整数交叉
  相乘比较，避免浮点边界）才允许确认接单；
* 提前发应急衣物：选定一件符合的应急衣，扣库存并把该单核销（移出
  后续承诺集），再对``余下承诺 + 余下应急库存``重算，仍须 >= 90%。

本模块只依赖标准库，便于在无数据库/无第三方包的环境直接运行与测试。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from fractions import Fraction
from typing import Iterable, Mapping, Sequence

THRESHOLD = Fraction(9, 10)  # 至少九成情景


# ---------------------------------------------------------------------------
# 基础数据类型
# ---------------------------------------------------------------------------

def parse_tags(raw: str | Iterable[str] | None) -> frozenset[str]:
    """把 ``a.b.c`` / ``none`` / 可迭代标签归一成去重标签集合。"""
    if raw is None:
        return frozenset()
    if isinstance(raw, str):
        text = raw.strip()
        if not text or text == "none":
            return frozenset()
        parts = [part.strip() for part in text.split(".") if part.strip()]
    else:
        parts = [str(part).strip() for part in raw if str(part).strip()]
    return frozenset(parts)


def tags_to_dot(tags: Iterable[str]) -> str:
    ordered = sorted(set(tags))
    return ".".join(ordered) if ordered else "none"


@dataclass(frozen=True)
class Garment:
    """一件衣物卡。``station`` 为 None 表示两站共用的应急衣物。"""

    id: str
    size_band: str
    tags: frozenset[str]
    station: str | None = None

    @classmethod
    def create(cls, gid: str, size_band: str, tags: str | Iterable[str],
               station: str | None = None) -> "Garment":
        return cls(gid, size_band, parse_tags(tags), station)

    def to_dict(self) -> dict:
        return {"id": self.id, "size_band": self.size_band,
                "tags": tags_to_dot(self.tags), "station": self.station}


@dataclass(frozen=True)
class Order:
    """一张领用单（承诺）。"""

    id: str
    station: str
    size_band: str
    required: frozenset[str]
    source: str = "new"  # "old" = 历已接承诺；"new" = 本轮新单

    @classmethod
    def create(cls, oid: str, station: str, size_band: str,
               required: str | Iterable[str], source: str = "new") -> "Order":
        return cls(oid, station, size_band, parse_tags(required), source)

    def to_dict(self) -> dict:
        return {"id": self.id, "station": self.station,
                "size_band": self.size_band,
                "required_tags": tags_to_dot(self.required), "source": self.source}


@dataclass(frozen=True)
class Shift:
    """一个历班情景：同一班次两站的来货清单（联合观测的配对单元）。"""

    shift_id: str
    arrivals: Mapping[str, tuple[Garment, ...]]

    def garments_at(self, station: str) -> tuple[Garment, ...]:
        return tuple(self.arrivals.get(station, ()))


@dataclass(frozen=True)
class Scenario:
    shift_id: str
    weight: Fraction
    arrivals: Mapping[str, tuple[Garment, ...]]


@dataclass
class ScenarioEvidence:
    shift_id: str
    feasible: bool
    assignments: dict[str, str] = field(default_factory=dict)
    emergency_order_id: str | None = None
    emergency_garment_id: str | None = None
    reason: str | None = None

    def to_dict(self) -> dict:
        return {
            "shift_id": self.shift_id,
            "feasible": self.feasible,
            "assignments": dict(sorted(self.assignments.items())),
            "emergency_order_id": self.emergency_order_id,
            "emergency_garment_id": self.emergency_garment_id,
            "reason": self.reason,
        }


@dataclass
class CoverageReport:
    """一组承诺在全部历班情景下的配齐覆盖结果。"""

    total_scenarios: int
    covered_scenarios: int
    threshold: Fraction = THRESHOLD
    evidence: list[ScenarioEvidence] = field(default_factory=list)

    @property
    def coverage(self) -> Fraction:
        if self.total_scenarios == 0:
            return Fraction(0)
        return Fraction(self.covered_scenarios, self.total_scenarios)

    @property
    def coverage_ratio(self) -> float:
        return float(self.coverage)

    @property
    def passes(self) -> bool:
        # covered / total >= threshold  =>  covered * denom >= num * total
        return (self.covered_scenarios * self.threshold.denominator
                >= self.threshold.numerator * self.total_scenarios)

    @property
    def failing_shift_ids(self) -> list[str]:
        return [e.shift_id for e in self.evidence if not e.feasible]

    def summary(self) -> dict:
        return {
            "total_scenarios": self.total_scenarios,
            "covered_scenarios": self.covered_scenarios,
            "coverage": f"{self.covered_scenarios}/{self.total_scenarios}",
            "coverage_ratio": round(self.coverage_ratio, 6),
            "threshold_ratio": float(self.threshold),
            "threshold_rule": f">= {self.threshold.numerator}/{self.threshold.denominator}",
            "passes": self.passes,
            "failing_shift_ids": self.failing_shift_ids,
        }

    def to_dict(self) -> dict:
        return {**self.summary(),
                "scenario_evidence": [e.to_dict() for e in self.evidence]}


# ---------------------------------------------------------------------------
# 联合分布估计
# ---------------------------------------------------------------------------

def build_scenarios(shifts: Sequence[Shift], stations: Sequence[str],
                    weights: Mapping[str, Fraction] | None = None) -> list[Scenario]:
    """把历班配对来货转成等权（或指定权重）的联合情景列表。

    校验每个班次都含两站观测，避免把缺站的班次误当联合样本。
    """
    if not shifts:
        raise ValueError("至少需要一个历班来货情景。")
    scenarios: list[Scenario] = []
    default_weight = Fraction(1, len(shifts))
    for shift in sorted(shifts, key=lambda s: s.shift_id):
        missing = [st for st in stations if st not in shift.arrivals]
        if missing:
            raise ValueError(f"班次 {shift.shift_id} 缺少站点来货: {','.join(missing)}")
        weight = weights.get(shift.shift_id, default_weight) if weights else default_weight
        scenarios.append(Scenario(shift.shift_id, weight, dict(shift.arrivals)))
    return scenarios


def joint_distribution_diagnostics(scenarios: Sequence[Scenario],
                                   stations: Sequence[str],
                                   tag_vocab: Sequence[str] | None = None) -> dict:
    """联合分布的可核对诊断：情景配对、每站来货量/尺码结构与标签班频。

    决策层面的“某需求在多少历史情景里有本站单件可配”由调用方按订单
    需求计算（见 CLI 的 requirement_support），这里只给分布本身的统计。
    """
    vocab = sorted(set(tag_vocab or [
        tag for sc in scenarios for st in stations
        for g in sc.arrivals.get(st, ()) for tag in g.tags
    ]))
    per_station_tag_shifts = {st: {tag: 0 for tag in vocab} for st in stations}
    station_garment_counts = {st: [] for st in stations}
    station_size_counts: dict[str, dict[str, int]] = {st: {} for st in stations}
    for sc in scenarios:
        for st in stations:
            garments = sc.arrivals.get(st, ())
            station_garment_counts[st].append(len(garments))
            tags = {tag for g in garments for tag in g.tags}
            for tag in tags:
                if tag in per_station_tag_shifts[st]:
                    per_station_tag_shifts[st][tag] += 1
            for g in garments:
                station_size_counts[st][g.size_band] = \
                    station_size_counts[st].get(g.size_band, 0) + 1
    h = len(scenarios)
    return {
        "estimator": "empirical_joint_paired_shifts",
        "scenario_count": h,
        "weighting": "equal_per_historical_shift",
        "pairing": "same_shift_id_pairs_two_station_manifests",
        "station_garment_count_mean": {
            st: round(sum(counts) / len(counts), 3) if counts else 0.0
            for st, counts in station_garment_counts.items()
        },
        "station_size_totals": station_size_counts,
        "station_tag_shift_frequency": {
            st: {tag: {"shifts": n, "frequency": round(n / h, 4)}
                 for tag, n in sorted(tags.items()) if n}
            for st, tags in per_station_tag_shifts.items()
        },
    }


def requirement_support(orders: Sequence[Order], scenarios: Sequence[Scenario],
                        station_affinity: bool = True) -> list[dict]:
    """每张单在历史情景中“仅靠本站常规来货（不含应急）”的单件支持度。

    用于回读报告说明需求本身的历史稀缺度；最终接单判定仍以
    ``evaluate_commitment`` 的整单集匹配 + 应急上限为准。
    """
    rows = []
    for order in orders:
        supported = 0
        for sc in scenarios:
            supplies = list(sc.arrivals.get(order.station, ())) if station_affinity \
                else [g for st in sc.arrivals.values() for g in st]
            if any(garment_matches_order(g, order, station_affinity) for g in supplies):
                supported += 1
        rows.append({"order_id": order.id, "station": order.station,
                     "size_band": order.size_band,
                     "required_tags": tags_to_dot(order.required),
                     "regular_supported_scenarios": supported,
                     "total_scenarios": len(scenarios),
                     "support_ratio": round(supported / len(scenarios), 4)})
    return rows


# ---------------------------------------------------------------------------
# 单情景匹配
# ---------------------------------------------------------------------------

def garment_matches_order(garment: Garment, order: Order,
                          station_affinity: bool = False) -> bool:
    """尺码一致、标签覆盖全部必需标签；站点约束开启时本站来货只配本站单。

    ``station is None`` 的衣物视为两站共享（应急库存），不受站点限制。
    """
    if garment.size_band != order.size_band:
        return False
    if not order.required <= garment.tags:
        return False
    if station_affinity and garment.station is not None and garment.station != order.station:
        return False
    return True


def maximum_matching(orders: Sequence[Order], supplies: Sequence[Garment],
                     station_affinity: bool = False) -> dict[str, str]:
    """求一一匹配，返回 ``order_id -> garment_id``（确定性字典序候选）。

    采用 Kuhn 增广路；候选按衣物 id 排序，保证同数据同结果。
    """
    garments = sorted(supplies, key=lambda g: (g.id, g.station or ""))
    candidates: dict[str, list[str]] = {}
    for order in sorted(orders, key=lambda o: o.id):
        candidates[order.id] = [g.id for g in garments
                                if garment_matches_order(g, order, station_affinity)]
    garment_owner: dict[str, str] = {}
    order_garment: dict[str, str] = {}

    def augment(order_id: str, seen: set[str]) -> bool:
        for garment_id in candidates[order_id]:
            if garment_id in seen:
                continue
            seen.add(garment_id)
            owner = garment_owner.get(garment_id)
            if owner is None or augment(owner, seen):
                garment_owner[garment_id] = order_id
                order_garment[order_id] = garment_id
                return True
        return False

    for order in sorted(orders, key=lambda o: o.id):
        augment(order.id, set())
    return dict(order_garment)


def _station_regular_supplies(scenario: Scenario, station: str,
                              on_hand: Mapping[str, Sequence[Garment]] | None) -> list[Garment]:
    supplies = list(scenario.arrivals.get(station, ()))
    if on_hand and station in on_hand:
        supplies.extend(on_hand[station])
    return supplies


def scenario_feasibility(orders: Sequence[Order], scenario: Scenario,
                          emergency: Sequence[Garment],
                          on_hand: Mapping[str, Sequence[Garment]] | None = None,
                          station_affinity: bool = True) -> ScenarioEvidence:
    """判定一个联合情景下承诺集能否全部配齐。

    ``station_affinity=True``（默认）时，本站来货只能配本站领用单；
    应急衣物两站通用，但全情景最多抵一单。
    """
    # 常规供给 = 本情景两站同班来货 + 各站常备现货（均带站点归属）。
    regular: list[Garment] = []
    for station in scenario.arrivals:
        regular.extend(scenario.arrivals[station])
    if on_hand:
        for station, garments in on_hand.items():
            for g in garments:
                regular.append(Garment(id=g.id, size_band=g.size_band, tags=g.tags,
                                       station=g.station or station))

    # 第一步：完全不用应急衣物，靠（站点约束下的）本班来货+常备现货。
    regular_assignment = maximum_matching(orders, regular, station_affinity)
    if len(regular_assignment) == len(orders):
        return ScenarioEvidence(scenario.shift_id, True, assignments=regular_assignment)

    # 第二步：应急衣物在本情景至多抵一单。枚举唯一的应急配单 (订单, 应急衣)。
    emergency_sorted = sorted(emergency, key=lambda g: g.id)
    for order in sorted(orders, key=lambda o: o.id):
        for eg in emergency_sorted:
            if not garment_matches_order(eg, order):
                continue
            remaining = [o for o in orders if o.id != order.id]
            rest_assignment = maximum_matching(remaining, regular, station_affinity)
            if len(rest_assignment) == len(remaining):
                assignment = dict(rest_assignment)
                assignment[order.id] = eg.id
                return ScenarioEvidence(
                    scenario.shift_id, True, assignments=assignment,
                    emergency_order_id=order.id, emergency_garment_id=eg.id,
                )

    # 失败依据：普通匹配下仍缺配的订单及其候选数。
    unmatched = [o for o in sorted(orders, key=lambda o: o.id)
                 if o.id not in regular_assignment]
    reasons = []
    for order in unmatched[:3]:
        candidates = [g.id for g in sorted(regular, key=lambda g: g.id)
                      if garment_matches_order(g, order, station_affinity)]
        if not candidates:
            scope = order.station if station_affinity else "全库"
            reasons.append(f"{order.id} 在 {scope} 无尺码/标签全符合的来货")
        else:
            reasons.append(f"{order.id} 有候选但库存被其他单占用（候选 {','.join(candidates[:4])}）")
    return ScenarioEvidence(
        scenario.shift_id, False, assignments=regular_assignment,
        reason="；".join(reasons) or "承诺集超过本情景可供匹配的衣物",
    )


def evaluate_commitment(orders: Sequence[Order], scenarios: Sequence[Scenario],
                        emergency: Sequence[Garment],
                        threshold: Fraction = THRESHOLD,
                        on_hand: Mapping[str, Sequence[Garment]] | None = None,
                        station_affinity: bool = True) -> CoverageReport:
    """对给定承诺集计算全部情景的配齐覆盖。"""
    evidence = [
        scenario_feasibility(orders, sc, emergency, on_hand, station_affinity)
        for sc in scenarios
    ]
    covered = sum(1 for e in evidence if e.feasible)
    return CoverageReport(len(scenarios), covered, threshold, evidence)


def choose_emergency_garment(order: Order, emergency: Sequence[Garment]) -> Garment | None:
    """为某单挑选唯一应急衣：全符合前提下标签冗余最少，再按 id 确定性 tie-break。"""
    eligible = [g for g in emergency if garment_matches_order(g, order)]
    if not eligible:
        return None
    return min(eligible, key=lambda g: (len(g.tags - order.required), g.id))
