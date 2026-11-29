from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import random
from typing import Dict, List, Optional, Tuple

from broodmare import GrowthType, roll_growth_type
from jockey import (
    Condition,
    Jockey,
    RaceEffect,
    STYLE_TO_JOCKEY_KEY,
    create_npc_jockeys,
    evaluate_jockey_for_race,
)


ALL_STYLES = [
    "大逃げ", "逃げ",
    "逃先行", "先行", "好位",
    "中団", "差し",
    "まくり", "直勝負",
]

PACE_PUSH_WEIGHT: Dict[str, float] = {
    "大逃げ": 2.0,
    "逃げ": 1.5,
    "逃先行": 1.1,
    "先行": 0.8,
    "好位": 0.4,
    "中団": 0.0,
    "差し": 0.0,
    "まくり": 0.2,
    "直勝負": 0.0,
}


class PaceAptitude(str, Enum):
    """裏パラメータ：ペース適正（5段階）"""
    HIGH_GREAT = "ハイ大得意"
    HIGH_GOOD = "ハイ得意"
    NORMAL = "普通"
    SLOW_GOOD = "スロー得意"
    SLOW_GREAT = "スロー大得意"

    @property
    def score_val(self) -> int:
        return {
            PaceAptitude.HIGH_GREAT: 2,
            PaceAptitude.HIGH_GOOD: 1,
            PaceAptitude.NORMAL: 0,
            PaceAptitude.SLOW_GOOD: -1,
            PaceAptitude.SLOW_GREAT: -2,
        }[self]


class VenueAptitude(str, Enum):
    """裏パラメータ：レース場適正（5段階・A場/B場）"""
    A_GREAT = "A場大得意"
    A_GOOD = "A場得意"
    BOTH_NORMAL = "どっちも普通"
    B_GOOD = "B場得意"
    B_GREAT = "B場大得意"

    @property
    def score_val(self) -> int:
        return {
            VenueAptitude.A_GREAT: 2,
            VenueAptitude.A_GOOD: 1,
            VenueAptitude.BOTH_NORMAL: 0,
            VenueAptitude.B_GOOD: -1,
            VenueAptitude.B_GREAT: -2,
        }[self]


class EvenMonthMenu(str, Enum):
    """偶数月終了時の成長メニュー（5種類）"""
    BALANCE = "バランス"
    SPEED_FOCUS = "スピード中心"
    SUSTAIN_FOCUS = "持続力中心"
    BURST_FOCUS = "瞬発力中心"
    CONDITIONING = "乗り込み"


def roll_pace_aptitude() -> PaceAptitude:
    return random.choice(list(PaceAptitude))


def roll_venue_aptitude() -> VenueAptitude:
    return random.choice(list(VenueAptitude))


@dataclass
class RaceCourse:
    """レース条件"""
    race_no: int
    name: str
    race_class: str
    distance: int
    venue: str = "A場"
    surface: str = "芝"
    track_condition: str = "良"
    is_stakes: bool = False
    age_limit: Optional[str] = None
    prize_1st: int = 10_000_000


@dataclass
class Horse:
    """競走馬データ"""
    id: str
    name: str
    owner_id: Optional[int] = None
    is_npc: bool = False
    sex: str = "牡"
    age: int = 2
    horse_class: str = "新馬・未勝利"
    best_style: str = "先行"
    distance_apt: int = 1800
    speed: float = 65.0
    sustain: float = 65.0
    burst: float = 65.0
    growth_type: GrowthType = field(default_factory=roll_growth_type)
    training_menu: EvenMonthMenu = EvenMonthMenu.BALANCE
    stamina_hp: float = 100.0
    max_stamina_hp: float = 100.0
    condition: Condition = Condition.NORMAL
    last_ran_week: Optional[int] = None
    wins: int = 0
    stakes_wins: int = 0
    yearly_prize: int = 0
    total_prize: int = 0
    retired: bool = False
    retire_reason: str = ""
    pace_aptitude: PaceAptitude = field(default_factory=roll_pace_aptitude)
    venue_aptitude: VenueAptitude = field(default_factory=roll_venue_aptitude)

    def can_grow(self) -> bool:
        return not self.retired and (self.age < self.growth_type.peak_age)

    def hidden_profile_summary(self) -> str:
        return (
            f"【裏パラメータ公開：{self.name}】"
            f"ペース適正：{self.pace_aptitude.value} / "
            f"レース場適正：{self.venue_aptitude.value}"
        )

    def rest_at_farm(self, weeks: int = 1) -> None:
        if self.retired:
            return
        self.stamina_hp = min(
            self.max_stamina_hp,
            round(self.stamina_hp + 25.0 * weeks, 1),
        )
        if weeks >= 2:
            self.condition = self.condition.shifted(1)
        elif random.random() < 0.6:
            self.condition = self.condition.shifted(1)

    def grow_random_stat(self, amount_range: Tuple[float, float] = (1.0, 2.5)) -> Optional[Tuple[str, float]]:
        if not self.can_grow():
            return None
        stat_key = random.choice(["speed", "sustain", "burst"])
        gain = round(random.uniform(*amount_range), 1)
        cur = getattr(self, stat_key)
        setattr(self, stat_key, round(min(100.0, cur + gain), 1))
        label_map = {"speed": "スピード", "sustain": "持続力", "burst": "瞬発力"}
        return label_map[stat_key], gain

    def apply_even_month_training(self) -> str:
        if self.retired:
            return ""

        menu = self.training_menu

        if menu == EvenMonthMenu.CONDITIONING:
            before = self.stamina_hp
            self.stamina_hp = min(self.max_stamina_hp, round(self.stamina_hp + 35.0, 1))
            diff = round(self.stamina_hp - before, 1)
            return f"{self.name}［乗り込み］：体力が大回復（+{diff} → {self.stamina_hp}）"

        if not self.can_grow():
            return (
                f"{self.name}［{menu.value}］：成長ピーク（{self.growth_type.value}・"
                f"{self.growth_type.peak_age}歳ピーク）に達しているため能力変化なし"
            )

        if menu == EvenMonthMenu.BALANCE:
            g_spd = round(random.uniform(0.7, 1.3), 1)
            g_sus = round(random.uniform(0.7, 1.3), 1)
            g_bur = round(random.uniform(0.7, 1.3), 1)
            self.speed = round(min(100.0, self.speed + g_spd), 1)
            self.sustain = round(min(100.0, self.sustain + g_sus), 1)
            self.burst = round(min(100.0, self.burst + g_bur), 1)
            return f"{self.name}［バランス］：スピード+{g_spd} / 持続力+{g_sus} / 瞬発力+{g_bur}"

        if menu == EvenMonthMenu.SPEED_FOCUS:
            g_spd = round(random.uniform(1.8, 3.0), 1)
            hp_loss = round(random.uniform(10.0, 16.0), 1)
            self.speed = round(min(100.0, self.speed + g_spd), 1)
            self.stamina_hp = round(max(0.0, self.stamina_hp - hp_loss), 1)
            return f"{self.name}［スピード中心］：スピード+{g_spd}（体力 -{hp_loss} → {self.stamina_hp}）"

        if menu == EvenMonthMenu.SUSTAIN_FOCUS:
            g_sus = round(random.uniform(2.0, 3.2), 1)
            l_bur = round(random.uniform(0.6, 1.2), 1)
            self.sustain = round(min(100.0, self.sustain + g_sus), 1)
            self.burst = round(max(20.0, self.burst - l_bur), 1)
            return f"{self.name}［持続力中心］：持続力+{g_sus} / 瞬発力-{l_bur}"

        g_bur = round(random.uniform(2.0, 3.2), 1)
        l_sus = round(random.uniform(0.6, 1.2), 1)
        self.burst = round(min(100.0, self.burst + g_bur), 1)
        self.sustain = round(max(20.0, self.sustain - l_sus), 1)
        return f"{self.name}［瞬発力中心］：瞬発力+{g_bur} / 持続力-{l_sus}"


@dataclass
class RaceEntry:
    horse: Horse
    jockey: Jockey
    chosen_style: str
    gate_no: int = 0
    odds: float = 10.0


@dataclass
class RunnerResult:
    rank: int
    gate_no: int
    horse_name: str
    owner_label: str
    jockey_name: str
    chosen_style: str
    odds: float
    score: float
    prize: int
    stamina_spent: float
    triggered_skills: List[str] = field(default_factory=list)
    events: List[str] = field(default_factory=list)


@dataclass
class RaceResult:
    course: RaceCourse
    pace: str
    runners: List[RunnerResult]
    commentary: List[str]


def get_base_stamina_cost(race_class: str, is_stakes: bool) -> float:
    base_map = {
        "新馬・未勝利": 10.0,
        "Bクラス": 13.0,
        "Aクラス": 16.0,
    }
    cost = base_map.get(race_class, 12.0)
    if is_stakes:
        cost += 4.0
    return cost


def get_interval_multiplier(last_ran_week: Optional[int], current_week: int) -> Tuple[float, str, bool]:
    if last_ran_week is None:
        return 1.0, "初出走/間隔なし", False

    week_diff = current_week - last_ran_week
    if week_diff <= 1:
        return 3.0, "連闘(体力3倍)", False
    if week_diff == 2:
        return 2.0, "中一週(体力2倍)", False

    return 1.0, f"中{week_diff - 1}週", week_diff >= 5


def determine_pace(styles: List[str]) -> str:
    total_push = sum(PACE_PUSH_WEIGHT.get(s, 0.0) for s in styles)
    if total_push >= 8.5:
        return "ハイペース"
    if total_push <= 4.5:
        return "スローペース"
    return "ミドルペース"


def create_npc_horse(slot_idx: int, course: RaceCourse) -> Horse:
    if course.is_stakes:
        low, high = 78.0, 92.0
    elif course.race_class == "Aクラス":
        low, high = 72.0, 84.0
    elif course.race_class == "Bクラス":
        low, high = 62.0, 74.0
    else:
        low, high = 50.0, 63.0

    age = 2 if course.age_limit == "2歳" else (3 if course.age_limit == "3歳" else random.randint(3, 7))
    dist_apt = max(800, min(2400, int(round((course.distance + random.randint(-250, 250)) / 50.0) * 50)))

    return Horse(
        id=f"npc_h_{course.race_no}_{slot_idx}_{random.randint(100, 999)}",
        name=f"NPCホース{slot_idx}",
        owner_id=None,
        is_npc=True,
        sex=random.choice(["牡", "牝"]),
        age=age,
        horse_class=course.race_class,
        best_style=random.choice(ALL_STYLES),
        distance_apt=dist_apt,
        speed=round(random.uniform(low, high), 1),
        sustain=round(random.uniform(low, high), 1),
        burst=round(random.uniform(low, high), 1),
        stamina_hp=100.0,
        max_stamina_hp=100.0,
        condition=random.choice(list(Condition)),
    )


def build_12_entries(
    course: RaceCourse,
    player_entries: List[RaceEntry],
    npc_jockeys: Optional[List[Jockey]] = None,
) -> List[RaceEntry]:
    if npc_jockeys is None:
        npc_jockeys = create_npc_jockeys()

    entries = list(player_entries[:12])
    slot = 1
    while len(entries) < 12:
        npc_horse = create_npc_horse(slot, course)
        npc_jockey = random.choice(npc_jockeys)
        entries.append(
            RaceEntry(
                horse=npc_horse,
                jockey=npc_jockey,
                chosen_style=npc_horse.best_style,
            )
        )
        slot += 1

    random.shuffle(entries)
    for idx, entry in enumerate(entries, start=1):
        entry.gate_no = idx

    strengths = []
    for e in entries:
        s = e.horse.speed * 1.15 + e.horse.sustain * 1.0 + e.horse.burst * 1.0
        strengths.append(max(50.0, s))
    total_s = sum(strengths)
    for e, s in zip(entries, strengths):
        prob = s / total_s
        raw_odds = 0.80 / max(prob, 0.01)
        e.odds = round(max(1.2, min(99.9, raw_odds)), 1)

    return entries


def _style_pace_modifier(style: str, pace: str, sustain: float) -> float:
    sus_ratio = sustain / 100.0
    if pace == "ハイペース":
        modifiers = {
            "大逃げ": 0.80 + sus_ratio * 0.14,
            "逃げ": 0.85 + sus_ratio * 0.13,
            "逃先行": 0.90 + sus_ratio * 0.10,
            "先行": 0.95 + sus_ratio * 0.06,
            "好位": 1.01,
            "中団": 1.05,
            "差し": 1.08,
            "まくり": 1.04 + sus_ratio * 0.04,
            "直勝負": 1.10,
        }
        return modifiers.get(style, 1.0)

    if pace == "スローペース":
        modifiers = {
            "大逃げ": 1.11,
            "逃げ": 1.09,
            "逃先行": 1.07,
            "先行": 1.05,
            "好位": 1.02,
            "中団": 0.97,
            "差し": 0.93,
            "まくり": 0.96,
            "直勝負": 0.89,
        }
        return modifiers.get(style, 1.0)

    return 1.0


def _style_aptitude_bonus(best_style: str, chosen_style: str) -> float:
    if best_style == chosen_style:
        return 1.06
    if STYLE_TO_JOCKEY_KEY.get(best_style) == STYLE_TO_JOCKEY_KEY.get(chosen_style):
        return 1.02
    return 0.96


def _distance_aptitude_modifier(horse_dist: int, race_dist: int) -> float:
    diff = abs(horse_dist - race_dist)
    if diff <= 100:
        return 1.05
    if diff <= 200:
        return 1.02
    if diff <= 400:
        return 1.0 - (diff - 200) * 0.0003
    penalty = 0.06 + (diff - 400) * 0.00018
    return max(0.75, 1.0 - penalty)


def _pace_aptitude_modifier(apt: PaceAptitude, pace: str) -> float:
    v = apt.score_val
    if pace == "ハイペース":
        return 1.0 + v * 0.04
    if pace == "スローペース":
        return 1.0 - v * 0.04
    return 1.0


def _venue_aptitude_modifier(apt: VenueAptitude, venue: str) -> float:
    v = apt.score_val
    if "A場" in venue:
        return round(1.0 + v * 0.03, 4)
    if "B場" in venue:
        return round(1.0 + v * 0.03, 4)
    return 1.0



def _apply_class_promotion_on_win(horse: Horse) -> Optional[str]:
    if horse.horse_class == "新馬・未勝利":
        if horse.age <= 2:
            horse.horse_class = "Aクラス"
            return "Aクラス昇級（2歳戦勝利）"
        horse.horse_class = "Bクラス"
        return "Bクラス昇級"

    if horse.horse_class == "Bクラス":
        horse.horse_class = "Aクラス"
        return "Aクラス昇級"

    return None


def simulate_race(
    course: RaceCourse,
    player_entries: List[RaceEntry],
    current_week: int,
    current_month: int,
    jockey_weekly_rides: Dict[str, int],
    npc_jockeys: Optional[List[Jockey]] = None,
) -> RaceResult:
    entries = build_12_entries(course, player_entries, npc_jockeys=npc_jockeys)
    pace = determine_pace([e.chosen_style for e in entries])
    base_cost = get_base_stamina_cost(course.race_class, course.is_stakes)

    scored: List[Tuple[float, RaceEntry, RaceEffect, float, List[str]]] = []

    for entry in entries:
        h = entry.horse
        j = entry.jockey
        events: List[str] = []

        i_mult, i_label, can_interval_grow = get_interval_multiplier(h.last_ran_week, current_week)
        if not h.is_npc and h.last_ran_week is not None:
            events.append(i_label)

        rides_cnt = jockey_weekly_rides.get(j.id, 1)
        j_eff: RaceEffect = evaluate_jockey_for_race(
            jockey=j,
            horse_style=entry.chosen_style,
            horse_best_style=h.best_style,
            horse_condition=h.condition,
            odds=entry.odds,
            gate_no=entry.gate_no,
            is_stakes=course.is_stakes,
            weekly_rides=rides_cnt,
        )

        eff_cond = j_eff.effective_condition or h.condition
        cond_mult = {
            Condition.BAD: 0.94,
            Condition.NORMAL: 1.00,
            Condition.GOOD: 1.04,
            Condition.EXCELLENT: 1.08,
        }[eff_cond]

        if pace == "ハイペース":
            base_ability = h.speed * 1.15 + h.sustain * 1.20 + h.burst * 0.85
        elif pace == "スローペース":
            base_ability = h.speed * 1.15 + h.sustain * 0.85 + h.burst * 1.20
        else:
            base_ability = h.speed * 1.15 + h.sustain * 1.00 + h.burst * 1.00

        style_apt_mult = _style_aptitude_bonus(h.best_style, entry.chosen_style)
        pace_mult = _style_pace_modifier(entry.chosen_style, pace, h.sustain)
        dist_mult = _distance_aptitude_modifier(h.distance_apt, course.distance)
        h_pace_mult = _pace_aptitude_modifier(h.pace_aptitude, pace)
        h_venue_mult = _venue_aptitude_modifier(h.venue_aptitude, course.venue)
        random_factor = random.uniform(0.92, 1.08)

        raw_score = (
            base_ability
            * style_apt_mult
            * pace_mult
            * dist_mult
            * h_pace_mult
            * h_venue_mult
            * cond_mult
            * j_eff.score_mult
            * random_factor
        )

        if j_eff.force_poor_run:
            raw_score *= 0.70

        spent_stamina = round(base_cost * i_mult * j_eff.stamina_mult, 1)
        h.stamina_hp = round(max(0.0, h.stamina_hp - spent_stamina), 1)
        h.last_ran_week = current_week

        if j_eff.allow_condition_change and not h.is_npc:
            if spent_stamina >= 25.0 and random.random() < 0.5:
                h.condition = h.condition.shifted(-1)
                events.append("疲労で調子ダウン")
            elif random.random() < 0.25:
                h.condition = h.condition.shifted(1)
                events.append("好走で調子アップ")

        if can_interval_grow and not h.is_npc and random.random() < 0.45:
            grown = h.grow_random_stat((1.0, 2.0))
            if grown:
                events.append(f"間隔成長:{grown[0]}+{grown[1]}")

        if not h.is_npc and not j.is_npc and j.owner_id == h.owner_id:
            j.grow_on_own_horse(entry.chosen_style, is_stakes=course.is_stakes)

        scored.append((raw_score, entry, j_eff, spent_stamina, events))

    scored.sort(key=lambda item: item[0], reverse=True)

    prize_shares = [1.0, 0.40, 0.25, 0.14, 0.09]
    runner_results: List[RunnerResult] = []

    for rank_idx, (sc, entry, j_eff, spent_stam, events) in enumerate(scored, start=1):
        h = entry.horse
        share = prize_shares[rank_idx - 1] if rank_idx <= len(prize_shares) else 0.0
        prize = int(course.prize_1st * share)

        if not h.is_npc and prize > 0:
            h.total_prize += prize
            if h.age >= 4:
                h.yearly_prize += prize

        if rank_idx == 1 and not h.is_npc:
            h.wins += 1
            if course.is_stakes:
                h.stakes_wins += 1
                events.append(f"重賞制覇(通算重賞{h.stakes_wins}勝)")
            promo = _apply_class_promotion_on_win(h)
            if promo:
                events.append(promo)

        if not h.is_npc and not entry.jockey.is_npc and entry.jockey.owner_id == h.owner_id and rank_idx <= 3:
            entry.jockey.grow_on_own_horse(
                entry.chosen_style, is_stakes=course.is_stakes, finished_top3=True
            )

        runner_results.append(
            RunnerResult(
                rank=rank_idx,
                gate_no=entry.gate_no,
                horse_name=h.name,
                owner_label="NPC" if h.is_npc else f"馬主#{h.owner_id}",
                jockey_name=entry.jockey.name,
                chosen_style=entry.chosen_style,
                odds=entry.odds,
                score=round(sc, 1),
                prize=prize,
                stamina_spent=spent_stam,
                triggered_skills=j_eff.triggered_skills,
                events=events,
            )
        )

    winner = runner_results[0]
    second = runner_results[1]
    commentary = [
        f"【{course.venue}・{course.name}（{course.surface}{course.distance}m・{course.track_condition}）】レースは{pace}で進行！",
        f"最後の直線に入り、{winner.chosen_style}で運んだ{winner.horse_name}（{winner.jockey_name}）が抜け出す！",
        f"{second.horse_name}も追い込みましたが、{winner.horse_name}が1着でゴールイン！",
    ]

    return RaceResult(
        course=course,
        pace=pace,
        runners=runner_results,
        commentary=commentary,
    )


def process_end_of_month(horses: List[Horse], month: int) -> List[str]:
    logs: List[str] = []

    for h in horses:
        if h.retired:
            continue

        if month % 2 == 0 and not h.is_npc:
            log = h.apply_even_month_training()
            if log:
                logs.append(f"偶数月育成：{log}")

        if month == 12:
            if h.age >= 4 and not h.is_npc:
                threshold = 15_000_000
                if h.yearly_prize < threshold and h.horse_class == "Aクラス":
                    h.horse_class = "Bクラス"
                    logs.append(f"年間賞金未達({h.yearly_prize:,}円)：{h.name} はBクラスへ降級")
                elif h.yearly_prize >= threshold and h.horse_class == "Bクラス":
                    h.horse_class = "Aクラス"
                    logs.append(f"年間賞金達成({h.yearly_prize:,}円)：{h.name} はAクラスへ昇級")
                h.yearly_prize = 0

            if h.age >= 9:
                h.retired = True
                h.retire_reason = "9歳終了による強制引退"
                logs.append(f"引退：{h.name}（{h.retire_reason}）")
            else:
                h.age += 1

    return logs
