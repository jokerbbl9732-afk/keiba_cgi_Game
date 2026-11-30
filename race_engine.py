from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import random
from typing import Dict, List, Optional, Tuple

from broodmare import GrowthType
from jockey import (
    Condition,
    Jockey,
    RaceEffect,
    STYLE_TO_JOCKEY_KEY,
    create_npc_jockeys,
    evaluate_jockey_for_race,
)


ALL_STYLES: List[str] = [
    "大逃げ",
    "逃げ",
    "逃先行",
    "先行",
    "好位",
    "中団",
    "差し",
    "まくり",
    "直勝負",
]


class EvenMonthMenu(str, Enum):
    """偶数月（2, 4, 6, 8, 10, 12月）に選べる5つの育成メニュー"""
    SPEED_FOCUS = "スピード中心"
    SUSTAIN_FOCUS = "持続力中心"
    BURST_FOCUS = "瞬発力中心"
    BALANCE_UP = "バランス強化"
    STAMINA_CARE = "疲労回復・調整"


class PaceAptitude(str, Enum):
    """裏パラメータ：ペース適性（5段階）"""
    SS = "SS"
    S = "S"
    A = "A"
    B = "B"
    C = "C"

    @property
    def score_val(self) -> float:
        return {
            PaceAptitude.SS: 1.0,
            PaceAptitude.S: 0.5,
            PaceAptitude.A: 0.0,
            PaceAptitude.B: -0.5,
            PaceAptitude.C: -1.0,
        }[self]


class VenueAptitude(str, Enum):
    """裏パラメータ：レース場適性（5段階）"""
    SS = "SS"
    S = "S"
    A = "A"
    B = "B"
    C = "C"

    @property
    def score_val(self) -> float:
        return {
            VenueAptitude.SS: 1.0,
            VenueAptitude.S: 0.5,
            VenueAptitude.A: 0.0,
            VenueAptitude.B: -0.5,
            VenueAptitude.C: -1.0,
        }[self]


@dataclass
class RaceCourse:
    race_no: int
    name: str
    race_class: str  # "新馬", "未勝利", "Bクラス", "Aクラス"
    distance: int
    venue: str = "園田競馬場（A場）"
    surface: str = "ダート"
    track_condition: str = "良"
    is_stakes: bool = False
    age_limit: Optional[str] = None
    prize_1st: int = 10_000_000


@dataclass
class Horse:
    id: str
    name: str
    owner_id: Optional[int]
    is_npc: bool
    sex: str
    age: int
    horse_class: str
    best_style: str
    distance_apt: int
    distance_min: int = 1200
    distance_max: int = 1800
    speed: float = 70.0
    sustain: float = 70.0
    burst: float = 70.0
    max_stamina_hp: float = 100.0
    stamina_hp: float = 100.0
    condition: Condition = Condition.NORMAL
    growth_type: GrowthType = GrowthType.NORMAL
    training_menu: EvenMonthMenu = EvenMonthMenu.BALANCE_UP
    sire_name: str = "不明"
    dam_name: str = "不明"
    wins: int = 0
    stakes_wins: int = 0
    total_prize: int = 0
    consecutive_races: int = 0
    retired: bool = False
    retire_reason: str = ""
    pace_aptitude: PaceAptitude = field(default_factory=lambda: random.choice(list(PaceAptitude)))
    venue_aptitude: VenueAptitude = field(default_factory=lambda: random.choice(list(VenueAptitude)))

    def __post_init__(self) -> None:
        if self.distance_min > self.distance_max:
            self.distance_min, self.distance_max = self.distance_max, self.distance_min
        if not self.distance_apt:
            self.distance_apt = int(round((self.distance_min + self.distance_max) / 2.0 / 10.0) * 10)
        self.max_stamina_hp = round(max(70.0, float(self.max_stamina_hp)), 1)
        self.stamina_hp = round(min(self.max_stamina_hp, max(0.0, float(self.stamina_hp))), 1)

    def rest_at_farm(self, weeks: int = 1) -> None:
        """出走しなかった週の放牧・休養による体力回復"""
        if self.retired:
            return
        heal = 18.0 * weeks
        self.stamina_hp = round(min(self.max_stamina_hp, self.stamina_hp + heal), 1)
        if weeks >= 1:
            self.consecutive_races = max(0, self.consecutive_races - 1)

    def hidden_profile_summary(self) -> str:
        """引退時に公開される裏パラメータ（5段階）のまとめ"""
        return (
            f"【裏パラメータ開示】{self.name}："
            f"ペース適性={self.pace_aptitude.value} / レース場適性={self.venue_aptitude.value}"
        )


@dataclass
class RaceEntry:
    horse: Horse
    jockey: Jockey
    chosen_style: str


@dataclass
class RunnerResult:
    rank: int
    gate_no: int
    horse_id: str
    horse_name: str
    owner_label: str
    jockey_name: str
    chosen_style: str
    odds: float
    prize: int
    events: List[str] = field(default_factory=list)
    triggered_skills: List[str] = field(default_factory=list)


@dataclass
class RaceResult:
    course: RaceCourse
    pace: str
    commentary: List[str]
    runners: List[RunnerResult]


def get_base_stamina_cost(race_class: str, is_stakes: bool) -> float:
    base = {
        "新馬": 10.0,
        "未勝利": 11.0,
        "Bクラス": 13.0,
        "Aクラス": 15.0,
    }.get(race_class, 12.0)
    if is_stakes:
        base += 3.0
    return base


def determine_pace(styles: List[str]) -> str:
    front_count = sum(1 for s in styles if s in ("大逃げ", "逃げ", "逃先行"))
    if front_count >= 4:
        return "ハイペース"
    if front_count <= 1:
        return "スローペース"
    return "ミドルペース"


def _pace_style_modifier(pace: str, style: str) -> float:
    if pace == "ハイペース":
        table = {
            "大逃げ": 0.86, "逃げ": 0.91, "逃先行": 0.96, "先行": 0.99,
            "好位": 1.02, "中団": 1.04, "差し": 1.07, "まくり": 1.05, "直勝負": 1.06,
        }
    elif pace == "スローペース":
        table = {
            "大逃げ": 1.08, "逃げ": 1.06, "逃先行": 1.04, "先行": 1.02,
            "好位": 1.00, "中団": 0.97, "差し": 0.94, "まくり": 0.98, "直勝負": 0.95,
        }
    else:
        table = {
            "大逃げ": 0.96, "逃げ": 1.00, "逃先行": 1.01, "先行": 1.01,
            "好位": 1.01, "中団": 1.00, "差し": 1.01, "まくり": 1.01, "直勝負": 1.00,
        }
    return table.get(style, 1.0)


def _style_aptitude_bonus(best_style: str, chosen_style: str) -> float:
    if best_style == chosen_style:
        return 1.06
    if STYLE_TO_JOCKEY_KEY.get(best_style) == STYLE_TO_JOCKEY_KEY.get(chosen_style):
        return 1.02
    return 0.96


def _distance_aptitude_modifier(dist_min: int, dist_max: int, race_dist: int) -> float:
    """
    距離適性レンジ（dist_min〜dist_max）内の判定。
    前後100mまでは問題なく能力を発揮し、100mを超えた分から徐々に能力が落ちる。
    """
    if dist_min <= race_dist <= dist_max:
        return 1.03

    if race_dist < dist_min:
        over = dist_min - race_dist
    else:
        over = race_dist - dist_max

    if over <= 100:
        return 1.00

    excess = over - 100
    penalty = excess * 0.00045
    return round(max(0.75, 1.00 - penalty), 4)


def _pace_aptitude_modifier(apt: PaceAptitude, pace: str) -> float:
    v = apt.score_val
    if pace == "ハイペース":
        return round(1.0 + v * 0.04, 4)
    if pace == "スローペース":
        return round(1.0 - v * 0.04, 4)
    return 1.0


def _venue_aptitude_modifier(apt: VenueAptitude, venue: str) -> float:
    v = apt.score_val
    if "A場" in venue or "B場" in venue:
        return round(1.0 + v * 0.03, 4)
    return 1.0


def _apply_class_result(horse: Horse, rank: int) -> Optional[str]:
    """
    新馬と未勝利を分離したクラス変動ロジック：
    - 新馬：1着で昇格、2着以下は「未勝利」クラスへ移行
    - 未勝利：1着で昇格
    - Bクラス：1着でAクラス昇格
    """
    if horse.horse_class == "新馬":
        if rank == 1:
            if horse.age <= 2:
                horse.horse_class = "Aクラス"
                return "新馬勝ち！（2歳特典でAクラス昇格）"
            horse.horse_class = "Bクラス"
            return "新馬勝ち！（Bクラス昇格）"
        horse.horse_class = "未勝利"
        return "新馬戦敗退（未勝利クラスへ移行）"

    if horse.horse_class == "未勝利" and rank == 1:
        if horse.age <= 2:
            horse.horse_class = "Aクラス"
            return "未勝利脱出！（2歳特典でAクラス昇格）"
        horse.horse_class = "Bクラス"
        return "未勝利脱出！（Bクラス昇格）"

       if horse.horse_class == "Bクラス" and rank == 1:
        horse.horse_class = "Aクラス"
        return "Aクラス昇格"

