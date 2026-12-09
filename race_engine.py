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
    starts: int = 0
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
            "好位": 1.02, "中団": 1.04, "差し": 1.07, "まくり": 1.05, "直勝負": 1.16,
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

    return None


def _build_npc_field(
    course: RaceCourse,
    needed_count: int,
    npc_jockeys: List[Jockey],
) -> List[RaceEntry]:
    npc_pool: List[RaceEntry] = []
    base_rating_by_class = {
        "新馬": 64.0,
        "未勝利": 62.0,
        "Bクラス": 75.0,
        "Aクラス": 85.0,
    }
    base_r = base_rating_by_class.get(course.race_class, 72.0)

    for i in range(needed_count):
        rating = base_r + random.uniform(-6.0, 7.0)
        d_min = max(800, course.distance - random.choice([200, 250, 300]))
        d_max = min(2400, course.distance + random.choice([200, 250, 300]))
        max_hp = round(random.uniform(90.0, 125.0), 1)
        npc_horse = Horse(
            id=f"npc_{course.race_no}_{i}_{random.randint(100,999)}",
            name=f"NPCホース{i+1}",
            owner_id=None,
            is_npc=True,
            sex=random.choice(["牡", "牝"]),
            age=random.choice([2, 3, 4, 5]),
            horse_class=course.race_class,
            best_style=random.choice(ALL_STYLES),
            distance_apt=course.distance,
            distance_min=d_min,
            distance_max=d_max,
            speed=round(rating + random.uniform(-3, 4), 1),
            sustain=round(rating + random.uniform(-3, 4), 1),
            burst=round(rating + random.uniform(-3, 4), 1),
            max_stamina_hp=max_hp,
            stamina_hp=max_hp,
            condition=random.choice(list(Condition)),
        )
        jockey = random.choice(npc_jockeys)
        style = npc_horse.best_style if random.random() < 0.75 else random.choice(ALL_STYLES)
        npc_pool.append(RaceEntry(horse=npc_horse, jockey=jockey, chosen_style=style))
    return npc_pool


def simulate_race(
    course: RaceCourse,
    player_entries: List[RaceEntry],
    current_week: int,
    current_month: int,
    jockey_weekly_rides: Optional[Dict[str, int]] = None,
    npc_jockeys: Optional[List[Jockey]] = None,
) -> RaceResult:
    if npc_jockeys is None:
        npc_jockeys = create_npc_jockeys()
    if jockey_weekly_rides is None:
        jockey_weekly_rides = {}

    field_size = 12
    entries: List[RaceEntry] = list(player_entries[:field_size])
    if len(entries) < field_size:
        entries.extend(_build_npc_field(course, field_size - len(entries), npc_jockeys))
    random.shuffle(entries)

    nige_group = {"大逃げ", "逃げ"}
    senko_group = {"逃先行", "先行", "好位"}
    sashi_group = {"中団", "差し", "まくり"}
    oikomi_group = {"追込", "直勝負"}

    nige_count = sum(1 for e in entries if e.chosen_style in nige_group)
    is_lone_nige = (nige_count == 1)
    is_age_2_race = (
        getattr(course, "age_limit", None) == 2
        or "2歳" in getattr(course, "name", "")
        or "2歳" in getattr(course, "race_class", "")
    )
    base_cost = get_base_stamina_cost(course.race_class, course.is_stakes)

    # 先に全頭の騎手評価と前進位置取りを確定させ、レース全体のペースを決定する
    eval_list: List[Tuple[int, RaceEntry, RaceEffect, List[str], str]] = []
    for gate_idx, ent in enumerate(entries, start=1):
        h = ent.horse
        j = ent.jockey
        events: List[str] = []

        h.starts += 1
        h.consecutive_races += 1

        ren_tou_mult = 1.0
        if h.consecutive_races >= 2:
            ren_tou_mult = 1.5 + (h.consecutive_races - 2) * 0.5
            events.append(f"連闘({h.consecutive_races}週連続)")

        prev_jockey_id = getattr(h, "last_jockey_id", None)
        prev_consec = getattr(h, "consecutive_jockey_rides", 0)
        is_jockey_change = (prev_jockey_id is not None and prev_jockey_id != j.id)
        consec_rides = (prev_consec + 1) if (prev_jockey_id == j.id) else 0

        eff: RaceEffect = evaluate_jockey_for_race(
            jockey=j,
            horse_style=ent.chosen_style,
            horse_best_style=h.best_style,
            horse_condition=h.condition,
            odds=0.0,
            gate_no=gate_idx,
            is_stakes=course.is_stakes,
            weekly_rides=jockey_weekly_rides.get(j.id, 1),
            distance=course.distance,
            distance_min=h.distance_min,
            distance_max=h.distance_max,
            horse_speed=h.speed,
            is_age_2_race=is_age_2_race,
            consecutive_rides=consec_rides,
            is_jockey_change=is_jockey_change,
            is_lone_nige=is_lone_nige,
        )

        # 今回の騎手履歴を馬に保存
        setattr(h, "last_jockey_id", j.id)
        setattr(h, "consecutive_jockey_rides", consec_rides + 1)

        stamina_cost = round(base_cost * ren_tou_mult * eff.stamina_mult, 1)
        if not h.is_npc:
            h.stamina_hp = round(max(0.0, h.stamina_hp - stamina_cost), 1)
            events.append(f"体力-{stamina_cost}")

        active_style = eff.effective_style or ent.chosen_style
        eval_list.append((gate_idx, ent, eff, events, active_style))

    pace = determine_pace([item[4] for item in eval_list])

    prepared: List[Tuple[int, RaceEntry, RaceEffect, List[str], str, float]] = []
    base_powers: List[float] = []

    for gate_idx, ent, eff, events, active_style in eval_list:
        h = ent.horse
        cond = eff.effective_condition or h.condition
        cond_mult = {
            Condition.BAD: 0.94,
            Condition.NORMAL: 1.00,
            Condition.GOOD: 1.04,
            Condition.EXCELLENT: 1.08,
        }[cond]

        hp_ratio = (h.stamina_hp / h.max_stamina_hp) if h.max_stamina_hp > 0 else 1.0
        fatigue_mult = 1.0 if hp_ratio >= 0.35 else (0.85 + 0.42 * hp_ratio)

        raw_dist_mod = _distance_aptitude_modifier(h.distance_min, h.distance_max, course.distance)
        if raw_dist_mod < 1.0:
            dist_mod = 1.0 - (1.0 - raw_dist_mod) * eff.dist_debuff_mult
            if eff.dist_debuff_mult < 1.0:
                events.append(f"距離適性外・デバフ軽減({h.distance_min}〜{h.distance_max}m)")
            else:
                events.append(f"距離適性外({h.distance_min}〜{h.distance_max}m)")
        else:
            dist_mod = raw_dist_mod

        base_stat = h.speed * 0.42 + h.sustain * 0.30 + h.burst * 0.28
        power = (
            base_stat
            * cond_mult
            * fatigue_mult
            * dist_mod
            * _pace_style_modifier(pace, active_style)
            * _style_aptitude_bonus(h.best_style, active_style)
            * _pace_aptitude_modifier(h.pace_aptitude, pace)
            * _venue_aptitude_modifier(h.venue_aptitude, course.venue)
            * eff.score_mult
        )
        if eff.force_poor_run:
            power *= 0.72

        clamped_power = max(10.0, power)
        base_powers.append(clamped_power)
        prepared.append((gate_idx, ent, eff, events, active_style, clamped_power))

    # 基準オッズと人気順位を算出
    total_base_p = sum(base_powers) or 1.0
    base_odds_list: List[float] = []
    for idx in range(len(prepared)):
        win_prob = max(0.03, min(0.65, base_powers[idx] / total_base_p))
        base_odds_list.append(round(max(1.2, 0.82 / win_prob), 1))

    # オッズが低い順（人気順）に1位〜12位のランクを付与
    sorted_indices = sorted(range(len(base_odds_list)), key=lambda i: (base_odds_list[i], -base_powers[i]))
    popularity_rank: Dict[int, int] = {orig_idx: pop for pop, orig_idx in enumerate(sorted_indices, start=1)}

    raw_powers: List[float] = []
    scored: List[Tuple[float, int, RaceEntry, RaceEffect, List[str]]] = []

    for idx, (gate_idx, ent, eff, events, active_style, clamped_power) in enumerate(prepared):
        cur_odds = base_odds_list[idx]
        pop = popularity_rank[idx]
        skills = set(getattr(ent.jockey, "skills", None) or [])
        final_power = clamped_power

        if "pop_top3_boost" in skills and pop <= 3:
            final_power *= 1.06
            eff.triggered_skills.append(f"{pop}番人気(3番人気以内)で能力アップ")

        if "pop_4th_or_lower_boost" in skills and pop >= 4:
            final_power *= 1.06
            eff.triggered_skills.append(f"{pop}番人気(4番人気以下)で能力アップ")

        if "odds_15_boost" in skills and cur_odds >= 15.0:
            final_power *= 1.08
            eff.triggered_skills.append(f"オッズ{cur_odds:.1f}倍(15倍以上)で能力アップ")

        if "odds_30_big_boost" in skills and cur_odds >= 30.0:
            final_power *= 1.15
            eff.triggered_skills.append(f"オッズ{cur_odds:.1f}倍(30倍以上)で能力大アップ")

        if "nige_oikomi_odds10_big_boost" in skills and active_style in (nige_group | oikomi_group) and cur_odds >= 10.0:
            final_power *= 1.13
            eff.triggered_skills.append(f"逃げ/追込×オッズ{cur_odds:.1f}倍(10倍以上)で能力大アップ")

        if "senko_sashi_odds10_big_boost" in skills and active_style in (senko_group | sashi_group) and cur_odds >= 10.0:
            final_power *= 1.13
            eff.triggered_skills.append(f"先行/差し×オッズ{cur_odds:.1f}倍(10倍以上)で能力大アップ")

        final_power = max(10.0, final_power)
        raw_powers.append(final_power)
        final_score = final_power * random.uniform(0.93, 1.07)
        scored.append((final_score, gate_idx, ent, eff, events))

    scored.sort(key=lambda item: item[0], reverse=True)

    total_p = sum(raw_powers) or 1.0
    odds_by_horse_id: Dict[str, float] = {}
    for idx, ent in enumerate(entries):
        win_prob = max(0.03, min(0.65, raw_powers[idx] / total_p))
        odds_by_horse_id[ent.horse.id] = round(max(1.2, 0.82 / win_prob), 1)

    prize_table = {


    prize_table = {
        1: course.prize_1st,
        2: int(course.prize_1st * 0.40),
        3: int(course.prize_1st * 0.25),
        4: int(course.prize_1st * 0.14),
        5: int(course.prize_1st * 0.08),
    }

    runners: List[RunnerResult] = []
    for rank_idx, (_, gate_no, ent, eff, events) in enumerate(scored, start=1):
        h = ent.horse
        j = ent.jockey
        prize = prize_table.get(rank_idx, 0)

        if not h.is_npc:
            h.total_prize += prize
            if rank_idx == 1:
                h.wins += 1
                if course.is_stakes:
                    h.stakes_wins += 1
            promo = _apply_class_result(h, rank_idx)
            if promo:
                events.append(promo)

            if not j.is_npc:
                j.grow_on_own_horse(
                    horse_style=ent.chosen_style,
                    is_stakes=course.is_stakes,
                    finished_top3=(rank_idx <= 3),
                )

            if eff.allow_condition_change:
                delta = random.choice([-1, 0, 0, 1])
                if rank_idx == 1 and random.random() < 0.5:
                    delta = max(delta, 1)
                h.condition = h.condition.shifted(delta)

        owner_label = f"馬主#{h.owner_id}" if not h.is_npc and h.owner_id is not None else "NPC"
        runners.append(
            RunnerResult(
                rank=rank_idx,
                gate_no=gate_no,
                horse_id=h.id,
                horse_name=h.name,
                owner_label=owner_label,
                jockey_name=j.name,
                chosen_style=ent.chosen_style,
                odds=odds_by_horse_id.get(h.id, 10.0),
                prize=prize,
                events=events,
                triggered_skills=list(eff.triggered_skills),
            )
        )

    winner = runners[0]
    commentary = [
        f"{course.name}（{course.venue}・{course.surface}{course.distance}m）は{pace}で進行。",
        f"勝ったのは {winner.horse_name}（鞍上：{winner.jockey_name}・単勝{winner.odds}倍）！",
    ]
    return RaceResult(course=course, pace=pace, commentary=commentary, runners=runners)


def _apply_even_month_menu(horse: Horse, month: int) -> Optional[str]:
    """偶数月（2, 4, 6, 8, 10, 12月）の育成メニュー反映"""
    if month % 2 != 0 or horse.retired or horse.is_npc:
        return None

    menu = horse.training_menu
    if menu == EvenMonthMenu.SPEED_FOCUS:
        horse.speed = round(min(99.0, horse.speed + random.uniform(0.8, 1.8)), 1)
        return f"{horse.name}：{menu.value}でスピード上昇（現在 {horse.speed}）"
    if menu == EvenMonthMenu.SUSTAIN_FOCUS:
        horse.sustain = round(min(99.0, horse.sustain + random.uniform(0.8, 1.8)), 1)
        return f"{horse.name}：{menu.value}で持続力上昇（現在 {horse.sustain}）"
    if menu == EvenMonthMenu.BURST_FOCUS:
        horse.burst = round(min(99.0, horse.burst + random.uniform(0.8, 1.8)), 1)
        return f"{horse.name}：{menu.value}で瞬発力上昇（現在 {horse.burst}）"
    if menu == EvenMonthMenu.BALANCE_UP:
        horse.speed = round(min(99.0, horse.speed + random.uniform(0.4, 1.0)), 1)
        horse.sustain = round(min(99.0, horse.sustain + random.uniform(0.4, 1.0)), 1)
        horse.burst = round(min(99.0, horse.burst + random.uniform(0.4, 1.0)), 1)
        return f"{horse.name}：{menu.value}で全能力がバランス良く成長"
    if menu == EvenMonthMenu.STAMINA_CARE:
        horse.stamina_hp = round(min(horse.max_stamina_hp, horse.stamina_hp + 25.0), 1)
        horse.condition = horse.condition.shifted(1)
        return f"{horse.name}：{menu.value}で体力回復＆調子アップ（体力 {horse.stamina_hp}/{horse.max_stamina_hp}）"
    return None


def _apply_growth_curve(horse: Horse) -> Optional[str]:
    """成長型（早熟・普通・晩成・超晩成）に応じた加齢・成長カーブ"""
    if horse.retired or horse.is_npc:
        return None

    gt = horse.growth_type
    peak = gt.peak_age

    if horse.age <= peak:
        gain_mult = 1.25 if gt in (GrowthType.LATE, GrowthType.SUPER_LATE) else 1.0
    else:
        gain_mult = 0.45 if gt == GrowthType.EARLY else 0.75

    horse.speed = round(min(99.0, horse.speed + 0.5 * gain_mult), 1)
    horse.sustain = round(min(99.0, horse.sustain + 0.5 * gain_mult), 1)
    horse.burst = round(min(99.0, horse.burst + 0.5 * gain_mult), 1)
    return None


def process_end_of_month(horses: List[Horse], finished_month: int) -> List[str]:
    """月末処理（偶数月メニュー・成長型成長・12月終了時の加齢と9歳引退判定）"""
    logs: List[str] = []
    for h in horses:
        if h.is_npc or h.retired:
            continue

        menu_log = _apply_even_month_menu(h, finished_month)
        if menu_log:
            logs.append(menu_log)

        growth_log = _apply_growth_curve(h)
        if growth_log:
            logs.append(growth_log)

        if finished_month == 12:
            h.age += 1
            if h.age > 9:
                h.retired = True
                h.retire_reason = "9歳終了による強制引退"
                logs.append(f"{h.name} は9歳シーズンを終え引退となりました。")
            else:
                logs.append(f"{h.name} が {h.age}歳になりました。")

    return logs
