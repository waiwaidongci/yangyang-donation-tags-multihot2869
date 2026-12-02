"""两站交接班决策的确定性演示数据。

数据刻意沿用工程既有词表（暖层/带帽/易穿脱/可洗/防雨壳/高亮/轻便/长款）
与五个尺码，并用固定随机种子生成 40 个历班、每班两站配对来货。
班次共用一个“天气工况”潜变量，使两站同班标签相关——这正是必须估计
**联合**分布、而不能把两站当独立边际的原因。

本模块只构造数据；所有接单/发衣结论均由 ``shiftcommit.engine`` 与
``shiftcommit.ledger`` 实算，不在此写死结果。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from random import Random

from .engine import Garment, Order, Shift, parse_tags

CASE_ID = "lingwan-two-station-joint-s24"
CASE_TITLE = "菱湾社区互助站 · 两站同班来货联合承诺交接（s24）"
STATIONS = ("west", "market")
STATION_NAMES = {"west": "西桥捐赠站", "market": "市集捐赠站"}

SIZES = ("adult_s", "adult_m", "adult_l", "child_s", "child_m")
# 捐赠来货的尺码分布偏向成人段（与社区衣物实际结构一致）。
SIZE_WEIGHTS = (0.20, 0.28, 0.24, 0.12, 0.16)
TAGS = ("warm", "hood", "easy_zip", "washable",
        "rain_shell", "high_vis", "light", "long")
TAG_NAMES_ZH = {
    "warm": "暖层", "hood": "带帽", "easy_zip": "易穿脱", "washable": "可洗",
    "rain_shell": "防雨壳", "high_vis": "高亮", "light": "轻便", "long": "长款",
}

HISTORY_SHIFTS = 40
SEED = 20261202
FIRST_SHIFT_DATE = date(2026, 10, 23)  # 第 40 班为 2026-12-01，下一班 2026-12-02 夜/03 日


# 工况 -> 该工况下常见的标签模板（同一件衣上共现，模拟纸签成套打）。
REGIME_TEMPLATES: dict[str, list[tuple[str, ...]]] = {
    "cold_rain": [("warm", "hood"), ("rain_shell", "light"), ("long", "warm"),
                  ("warm", "easy_zip"), ("rain_shell", "hood")],
    "cold_dry": [("long", "warm"), ("warm", "hood"), ("easy_zip", "warm"),
                 ("washable",), ("hood", "easy_zip")],
    "mild": [("washable",), ("easy_zip", "warm"), ("light", "washable"),
             ("hood",), ("easy_zip", "washable")],
    "warm": [("light",), ("washable", "light"), ("rain_shell", "light"),
             ("washable",), ("high_vis", "light")],
}
GENERIC_TEMPLATES: list[tuple[str, ...]] = [
    ("warm", "hood"), ("washable",), ("easy_zip", "warm"),
    ("rain_shell", "light"), ("long", "warm"),
]
# 保留旧字段名供诊断引用（标签边际概率由模板+随机辅签自然产生）。
REGIME_TAGS: dict[str, dict[str, float]] = {regime: {t: 0.0 for t in TAGS}
                                           for regime in REGIME_TEMPLATES}
REGIME_WEIGHTS = (("cold_rain", 0.30), ("cold_dry", 0.25),
                  ("mild", 0.30), ("warm", 0.15))


@dataclass
class DemoCase:
    case_id: str
    title: str
    stations: tuple[str, ...]
    station_names: dict[str, str]
    shifts: list[Shift]
    old_orders: list[Order]
    new_orders: list[Order]
    emergency: list[Garment]
    threshold: str = "0.90"
    seed: int = SEED
    history_shifts: int = HISTORY_SHIFTS
    next_shift_date: str = "2026-12-03"
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "case_id": self.case_id,
            "title": self.title,
            "threshold": self.threshold,
            "seed": self.seed,
            "history_shifts": self.history_shifts,
            "next_shift_date": self.next_shift_date,
            "stations": [{"id": st, "name": self.station_names[st]} for st in self.stations],
            "tag_vocab": [{"id": t, "name_zh": TAG_NAMES_ZH[t]} for t in TAGS],
            "shifts": [
                {"shift_id": sh.shift_id, "shift_date": _shift_date(sh.shift_id),
                 "arrivals": {st: [g.to_dict() for g in sh.garments_at(st)]
                              for st in self.stations}}
                for sh in self.shifts
            ],
            "old_orders": [o.to_dict() for o in self.old_orders],
            "new_orders": [o.to_dict() for o in self.new_orders],
            "emergency_stock": [g.to_dict() for g in self.emergency],
            "notes": self.notes,
        }


def _shift_date(shift_id: str) -> str:
    idx = int(shift_id.split("-")[-1]) - 1
    return (FIRST_SHIFT_DATE + timedelta(days=idx)).isoformat()


def _pick_regime(rng: Random) -> str:
    roll = rng.random()
    acc = 0.0
    for name, weight in REGIME_WEIGHTS:
        acc += weight
        if roll <= acc:
            return name
    return REGIME_WEIGHTS[-1][0]


def _make_garment(rng: Random, gid: str, regime: str, station: str) -> Garment:
    size = rng.choices(SIZES, weights=SIZE_WEIGHTS, k=1)[0]
    if rng.random() < 0.72:
        template = rng.choice(REGIME_TEMPLATES[regime])
    else:
        template = rng.choice(GENERIC_TEMPLATES)
    # 与工程样本一致：模板主签之外再随机打 0–3 个辅签，卡内重复只计一次。
    extras = rng.sample(TAGS, rng.randrange(0, 4))
    tags = frozenset(set(template) | set(extras))
    return Garment(id=gid, size_band=size, tags=tags, station=station)


def generate_shifts(seed: int = SEED, count: int = HISTORY_SHIFTS) -> list[Shift]:
    rng = Random(seed)
    shifts: list[Shift] = []
    for i in range(1, count + 1):
        shift_id = f"S-{i:03d}"
        regime = _pick_regime(rng)
        arrivals: dict[str, tuple[Garment, ...]] = {}
        for station, lo, hi, prefix in (("west", 34, 44, "W"), ("market", 30, 40, "M")):
            n = rng.randint(lo, hi)
            garments = tuple(
                _make_garment(rng, f"H-{prefix}-{i:03d}-{j:02d}", regime, station)
                for j in range(1, n + 1)
            )
            arrivals[station] = garments
        shifts.append(Shift(shift_id=shift_id, arrivals=arrivals))
    return shifts


def build_demo_case() -> DemoCase:
    shifts = generate_shifts()

    # 旧承诺：上一轮已接单，本轮原样保留，必须始终并入评估。
    old_orders = [
        Order.create("OLD-W-01", "west", "adult_m", "warm", source="old"),
        Order.create("OLD-W-02", "west", "adult_m", "hood", source="old"),
        Order.create("OLD-W-03", "west", "adult_l", "warm", source="old"),
        Order.create("OLD-M-01", "market", "adult_l", "rain_shell", source="old"),
        Order.create("OLD-M-02", "market", "adult_s", "washable", source="old"),
        Order.create("OLD-M-03", "market", "adult_m", "easy_zip", source="old"),
    ]

    # 本轮新单候选；列表顺序即确认到达时的规范处理顺序。
    # NEW-01/02 为高频单（预期通过）；NEW-03 为双标签偏紧单且有精确
    # 应急衣（边界通过后可提前发衣核销）；NEW-04/05/06 为低频组合，
    # 用于打出低于九成的拒绝依据。
    new_orders = [
        Order.create("NEW-01", "west", "adult_m", "easy_zip", source="new"),
        Order.create("NEW-02", "market", "adult_m", "washable", source="new"),
        Order.create("NEW-03", "west", "adult_m", "warm.hood", source="new"),
        Order.create("NEW-04", "market", "adult_l", "rain_shell.hood", source="new"),
        Order.create("NEW-05", "west", "child_s", "warm.hood", source="new"),
        Order.create("NEW-06", "market", "child_m", "warm.washable", source="new"),
    ]

    # 两站共用应急衣物（当前实物库存，发出即扣）。
    emergency = [
        Garment.create("EMG-01", "adult_m", "warm.hood.easy_zip"),
        Garment.create("EMG-02", "child_s", "warm.hood"),
        Garment.create("EMG-03", "adult_l", "rain_shell.hood.light"),
        Garment.create("EMG-04", "adult_s", "washable.easy_zip"),
        Garment.create("EMG-05", "child_m", "long.warm"),
        Garment.create("EMG-06", "adult_m", "light.high_vis"),
    ]

    return DemoCase(
        case_id=CASE_ID,
        title=CASE_TITLE,
        stations=STATIONS,
        station_names=STATION_NAMES,
        shifts=shifts,
        old_orders=old_orders,
        new_orders=new_orders,
        emergency=emergency,
        notes=[
            "40 个历班按班次配对两站来货，经验联合分布等权；",
            "两站同班共享天气工况，标签到达相关，不做独立边际假设；",
            "本站来货优先配本站领用单；应急衣物两站共用且同情景最多抵一单；",
            "所有结论由 src/shiftcommit 引擎实算，固定种子可复现。",
        ],
    )


def case_from_dict(data: dict) -> DemoCase:
    """从 CLI/API 导入的 JSON 重建案例（与 ``DemoCase.to_dict`` 对应）。"""
    stations = tuple(s["id"] for s in data["stations"])
    names = {s["id"]: s.get("name", s["id"]) for s in data["stations"]}
    shifts = []
    for sh in data["shifts"]:
        arrivals = {}
        for st, cards in sh["arrivals"].items():
            arrivals[st] = tuple(
                Garment(g["id"], g["size_band"], parse_tags(g["tags"]), g.get("station"))
                for g in cards
            )
        shifts.append(Shift(sh["shift_id"], arrivals))
    old_orders = [
        Order(o["id"], o["station"], o["size_band"], parse_tags(o["required_tags"]),
              o.get("source", "old"))
        for o in data["old_orders"]
    ]
    new_orders = [
        Order(o["id"], o["station"], o["size_band"], parse_tags(o["required_tags"]),
              o.get("source", "new"))
        for o in data["new_orders"]
    ]
    emergency = [
        Garment(g["id"], g["size_band"], parse_tags(g["tags"]), g.get("station"))
        for g in data["emergency_stock"]
    ]
    return DemoCase(
        case_id=data["case_id"], title=data.get("title", data["case_id"]),
        stations=stations, station_names=names, shifts=shifts,
        old_orders=old_orders, new_orders=new_orders, emergency=emergency,
        threshold=str(data.get("threshold", "0.90")),
    )
