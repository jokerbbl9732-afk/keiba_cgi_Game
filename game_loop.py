from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
import random
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from broodmare import (
    Broodmare,
    DistanceCategory,
    can_enter_broodmare,
    retire_mare_to_broodmare,
)
from jockey import Jockey, create_npc_jockeys
from race_engine import (
    EvenMonthMenu,
    GrowthType,
    Horse,
    RaceCourse,
    RaceEntry,
    RaceResult,
    process_end_of_month,
    simulate_race,
)

JST = ZoneInfo("Asia/Tokyo")
AUTO_START_ANCHOR_JST = datetime(2026, 12, 5, 10, 0, 0, tzinfo=JST)
RACE_INTERVAL_MINUTES = 10
RACES_PER_WEEK = 10


class RidePriorityMode(str, Enum):
    """同じレースで騎手が競合した際の騎乗優先ルール"""
    FIRST_COME = "先着"
    PRIZE = "賞金"
    ABILITY = "能力"


@dataclass
class Stallion:
    """引退後に重賞2勝以上で種牡馬入りしたデータ"""
    id: str
    name: str
    owner_id: int
    stakes_wins: int
    speed: float
    sustain: float
    burst: float
    best_style: str
    distance_cat: DistanceCategory = DistanceCategory.MID
    bloodline: str = "A系"
    stud_fee: int = 10_000_000


@dataclass
class GameClock:
    """1週=10R、1ヶ月=4週(40R)、1年=12ヶ月(48週)"""
    year: int = 1
    month: int = 1
    week_in_month: int = 1
    total_weeks: int = 1

    def advance_week(self) -> bool:
        self.total_weeks += 1
        if self.week_in_month < 4:
            self.week_in_month += 1
            return False
        self.week_in_month = 1
        if self.month < 12:
            self.month += 1
        else:
            self.month = 1
            self.year += 1
        return True

    def next_week_info(self) -> Tuple[int, int, int, int]:
        """来週の (year, month, week_in_month, total_weeks) を計算"""
        next_total = self.total_weeks + 1
        if self.week_in_month < 4:
            return self.year, self.month, self.week_in_month + 1, next_total
        if self.month < 12:
            return self.year, self.month + 1, 1, next_total
        return self.year + 1, 1, 1, next_total

    def label(self) -> str:
        return f"{self.year}年目 {self.month}月 第{self.week_in_month}週（通算{self.total_weeks}週）"

    def next_week_label(self) -> str:
        ny, nm, nw, nt = self.next_week_info()
        return f"{ny}年目 {nm}月 第{nw}週（通算{nt}週）"


@dataclass
class WeekSummary:
    clock_label: str
    race_results: List[RaceResult] = field(default_factory=list)
    month_logs: List[str] = field(default_factory=list)


@dataclass
class CompletedWeekEvent:
    """1週完了時にアプリ側へ通知するイベント"""
    summary: WeekSummary
    finished_week_no: int
    prize_by_horse_id: Dict[str, int] = field(default_factory=dict)


@dataclass
class ScheduleRuntime:
    """現在進行中の週における自動レース発走の進捗状態"""
    active_week_no: int = 1
    next_race_index: int = 0  # 0..9（次に消化するレースの0始まりインデックス）
    partial_results: List[RaceResult] = field(default_factory=list)
    partial_logs: List[str] = field(default_factory=list)
    jockey_weekly_rides: Dict[str, int] = field(default_factory=dict)
    registered_horse_ids: set[str] = field(default_factory=set)

    def reset_for_week(self, week_no: int) -> None:
        self.active_week_no = week_no
        self.next_race_index = 0
        self.partial_results = []
        self.partial_logs = []
        self.jockey_weekly_rides = {}
        self.registered_horse_ids = set()


def week_start_jst(total_weeks: int) -> datetime:
    """通算週（1始まり）の開始日時（10:00 / 15:00 JST）を返す"""
    w = max(1, total_weeks)
    k = w - 1
    day_offset = k // 2
    hour = 10 if (k % 2 == 0) else 15
    base_date = AUTO_START_ANCHOR_JST.date() + timedelta(days=day_offset)
    return datetime(
        base_date.year,
        base_date.month,
        base_date.day,
        hour,
        0,
        0,
        tzinfo=JST,
    )


def race_start_jst(total_weeks: int, race_no: int) -> datetime:
    """指定週・指定レース番号（1..10）の発走予定日時（10分間隔・JST）を返す"""
    r_idx = max(0, race_no - 1)
    return week_start_jst(total_weeks) + timedelta(minutes=RACE_INTERVAL_MINUTES * r_idx)


def describe_next_schedule(clock: GameClock, runtime: ScheduleRuntime, now: Optional[datetime] = None) -> str:
    """画面表示用の次回発走案内テキスト"""
    now_jst = (now or datetime.now(JST)).astimezone(JST)
    if runtime.active_week_no != clock.total_weeks:
        runtime.reset_for_week(clock.total_weeks)

    if runtime.next_race_index < RACES_PER_WEEK:
        next_race_no = runtime.next_race_index + 1
        dt = race_start_jst(clock.total_weeks, next_race_no)
        return f"通算{clock.total_weeks}週 第{next_race_no}R：{dt.strftime('%m/%d %H:%M')}（JST）発走予定"

    next_start = week_start_jst(clock.total_weeks)
    if now_jst < next_start:
        return f"通算{clock.total_weeks}週 第1R：{next_start.strftime('%m/%d %H:%M')}（JST）発走予定"
    return f"通算{clock.total_weeks}週：発走スケジュール反映待ち"


def can_enter_stallion(horse: Horse) -> bool:
    return horse.sex == "牡" and horse.stakes_wins >= 2


def retire_horse(
    horse: Horse,
    broodmares: List[Broodmare],
    stallions: List[Stallion],
    force: bool = False,
) -> str:
    if horse.retired:
        return f"{horse.name} はすでに引退済みです。"

    if not force and not (3 <= horse.age <= 9):
        return f"{horse.name}（{horse.age}歳）は任意引退の対象年齢（3〜9歳）ではありません。"

    horse.retired = True
    horse.retire_reason = "9歳終了による強制引退" if force else "馬主判断による引退"
    messages = [
        f"【引退】{horse.name}（{horse.retire_reason}）",
        horse.hidden_profile_summary(),
    ]

    if horse.owner_id is not None:
        if horse.sex == "牡" and can_enter_stallion(horse):
            bonus = 1.0 + min(0.15, horse.stakes_wins * 0.025)
            dist_cat = (
                DistanceCategory.SHORT if horse.distance_apt <= 1200
                else DistanceCategory.SHORT_MID if horse.distance_apt <= 1550
                else DistanceCategory.MID if horse.distance_apt <= 1900
                else DistanceCategory.MID_LONG if horse.distance_apt <= 2150
                else DistanceCategory.LONG
            )
            stallion = Stallion(
                id=f"st_{horse.id}",
                name=horse.name,
                owner_id=horse.owner_id,
                stakes_wins=horse.stakes_wins,
                speed=round(min(95.0, horse.speed * bonus), 1),
                sustain=round(min(95.0, horse.sustain * bonus), 1),
                burst=round(min(95.0, horse.burst * bonus), 1),
                best_style=horse.best_style,
                distance_cat=dist_cat,
                bloodline="A系",
            )
            stallions.append(stallion)
            messages.append(f"  → 重賞{horse.stakes_wins}勝の実績で【種牡馬入り】しました！")

        elif horse.sex == "牝" and can_enter_broodmare(horse.wins):
            bm = retire_mare_to_broodmare(
                horse_id=horse.id,
                horse_name=horse.name,
                horse_sex=horse.sex,
                total_wins=horse.wins,
                stakes_wins=horse.stakes_wins,
                speed=horse.speed,
                sustain=horse.sustain,
                burst=horse.burst,
                best_style=horse.best_style,
                distance_apt=horse.distance_apt,
                bloodline="A系",
                owner_id=horse.owner_id,
            )
            if bm is not None:
                broodmares.append(bm)
                messages.append(
                    f"  → {horse.wins}勝（重賞{horse.stakes_wins}勝）の実績で【繁殖牝馬入り】しました！"
                )

    return "\n".join(messages)


SONODA_DISTANCES = [820, 1230, 1400, 1700, 1870, 2400]
HIMEJI_DISTANCES = [800, 1400, 1500, 1800, 2000]


def is_sonoda_open(month: int, week_in_month: int) -> bool:
    """園田（A場）：1月1週、または 3月3週〜12月4週（6月4週を除く）"""
    if month == 1 and week_in_month == 1:
        return True
    if month == 1 or month == 2:
        return False
    if month == 3 and week_in_month < 3:
        return False
    if month == 6 and week_in_month == 4:
        return False
    return True


def is_himeji_open(month: int, week_in_month: int) -> bool:
    """姫路（B場）：1月2週〜3月2週"""
    if month == 1 and week_in_month >= 2:
        return True
    if month == 2:
        return True
    if month == 3 and week_in_month <= 2:
        return True
    return False


def _race_spec(race_no: int, month: int, week_in_month: int, is_early_3yo_season: bool):
    if race_no <= 3:
        r_class = "新馬・未勝利"
        is_stakes = False
        age_limit = "2歳" if month >= 6 else "3歳"
        prize = 8_000_000
        title = f"第{race_no}R 新馬・未勝利戦"
    elif race_no <= 8:
        if is_early_3yo_season:
            r_class = "Aクラス"
            age_limit = "3歳上半期限定" if race_no == 8 else None
        else:
            r_class = "Bクラス" if race_no <= 6 else "Aクラス"
            age_limit = None
        is_stakes = False
        prize = 16_000_000 if r_class == "Aクラス" else 11_000_000
        title = f"第{race_no}R {r_class}戦"
    else:
        r_class = "Aクラス"
        is_stakes = True
        age_limit = "3歳" if (is_early_3yo_season and race_no == 9) else None
        prize = 35_000_000
        title = f"第{race_no}R {month}月{week_in_month}週重賞"
    return r_class, is_stakes, age_limit, prize, title


def create_default_week_courses(month: int, week_in_month: int) -> List[RaceCourse]:
    """
    園田（A場）と姫路（B場）の開催日程・距離・ダート限定ルールに基づいて1週（10R）を生成する。
    """
    sonoda_open = is_sonoda_open(month, week_in_month)
    himeji_open = is_himeji_open(month, week_in_month)
    is_early_3yo_season = month <= 6

    courses: List[RaceCourse] = []

    for r_no in range(1, RACES_PER_WEEK + 1):
        if sonoda_open and himeji_open:
            venue_label = "園田競馬場（A場）" if r_no % 2 == 1 else "姫路競馬場（B場）"
            dist_pool = SONODA_DISTANCES if r_no % 2 == 1 else HIMEJI_DISTANCES
        elif sonoda_open:
            venue_label = "園田競馬場（A場）"
            dist_pool = SONODA_DISTANCES
        elif himeji_open:
            venue_label = "姫路競馬場（B場）"
            dist_pool = HIMEJI_DISTANCES
        else:
            venue_label = "園田競馬場（A場）"
            dist_pool = SONODA_DISTANCES

        distance = dist_pool[(r_no - 1 + month + week_in_month) % len(dist_pool)]
        r_class, is_stakes, age_limit, prize, title = _race_spec(
            r_no, month, week_in_month, is_early_3yo_season
        )

        courses.append(
            RaceCourse(
                race_no=r_no,
                name=f"{title}（{venue_label}）",
                race_class=r_class,
                distance=distance,
                venue=venue_label,
                surface="ダート",
                track_condition="良",
                is_stakes=is_stakes,
                age_limit=age_limit,
                prize_1st=prize,
            )
        )

    return courses


def is_horse_registered_in_week(
    entries_by_week: Dict[int, Dict[int, List[RaceEntry]]],
    target_week: int,
    horse_id: str,
) -> bool:
    week_map = entries_by_week.get(target_week, {})
    for r_entries in week_map.values():
        for ent in r_entries:
            if ent.horse.id == horse_id:
                return True
    return False


def check_consecutive_week_warning(
    entries_by_week: Dict[int, Dict[int, List[RaceEntry]]],
    target_week: int,
    horse: Horse,
) -> Optional[str]:
    """前週または翌週に同じ馬が登録されている場合の連闘警告文を返す"""
    prev_reg = is_horse_registered_in_week(entries_by_week, target_week - 1, horse.id)
    next_reg = is_horse_registered_in_week(entries_by_week, target_week + 1, horse.id)
    if prev_reg or next_reg:
        return (
            f"【連闘警告】{horse.name} は連続週での出走登録になります！"
            f"連闘時は消費体力が大きく増えるためご注意ください（登録は完了しています）。"
        )
    return None


def resolve_jockey_conflicts(
    race_no: int,
    entries: List[RaceEntry],
    priority_mode: RidePriorityMode,
    npc_jockeys: List[Jockey],
) -> Tuple[List[RaceEntry], List[str]]:
    """同一レース内で同じ騎手への登録が重複した際、騎乗順（先着／賞金／能力）で優先馬を決定する。"""
    if len(entries) <= 1:
        return entries, []

    indexed: List[Tuple[int, RaceEntry]] = list(enumerate(entries))

    if priority_mode == RidePriorityMode.PRIZE:
        indexed.sort(key=lambda pair: (-pair[1].horse.total_prize, pair[0]))
    elif priority_mode == RidePriorityMode.ABILITY:
        indexed.sort(
            key=lambda pair: (
                -(pair[1].horse.speed + pair[1].horse.sustain + pair[1].horse.burst),
                pair[0],
            )
        )
    else:
        indexed.sort(key=lambda pair: pair[0])

    used_jockey_ids = set()
    logs: List[str] = []

    for _, entry in indexed:
        if entry.jockey.id not in used_jockey_ids:
            used_jockey_ids.add(entry.jockey.id)
        else:
            old_name = entry.jockey.name
            candidates = [j for j in npc_jockeys if j.id not in used_jockey_ids]
            fallback = random.choice(candidates) if candidates else random.choice(npc_jockeys)
            entry.jockey = fallback
            used_jockey_ids.add(fallback.id)
            logs.append(
                f"騎乗順（{priority_mode.value}優先）：第{race_no}R {entry.horse.name} は"
                f"「{old_name}」競合のため「{fallback.name}」へ乗り替わり"
            )

    indexed.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in indexed], logs


def _simulate_single_race_in_runtime(
    clock: GameClock,
    course: RaceCourse,
    raw_entries: List[RaceEntry],
    runtime: ScheduleRuntime,
    npc_jockeys: List[Jockey],
    ride_priority: RidePriorityMode,
) -> RaceResult:
    fixed_entries, logs = resolve_jockey_conflicts(
        course.race_no, raw_entries, ride_priority, npc_jockeys
    )
    runtime.partial_logs.extend(logs)

    for ent in fixed_entries:
        runtime.jockey_weekly_rides[ent.jockey.id] = (
            runtime.jockey_weekly_rides.get(ent.jockey.id, 0) + 1
        )
        runtime.registered_horse_ids.add(ent.horse.id)

    return simulate_race(
        course=course,
        player_entries=fixed_entries,
        current_week=clock.total_weeks,
        current_month=clock.month,
        jockey_weekly_rides=runtime.jockey_weekly_rides,
        npc_jockeys=npc_jockeys,
    )


def _finalize_current_week(
    clock: GameClock,
    horses: List[Horse],
    entries_by_week: Dict[int, Dict[int, List[RaceEntry]]],
    broodmares: List[Broodmare],
    stallions: List[Stallion],
    runtime: ScheduleRuntime,
) -> CompletedWeekEvent:
    """10R消化後の放牧回復・週進行・月末処理を確定する"""
    finished_week_no = clock.total_weeks
    current_label = clock.label()
    entries_by_week.pop(finished_week_no, None)

    for h in horses:
        if not h.is_npc and not h.retired and h.id not in runtime.registered_horse_ids:
            h.rest_at_farm(weeks=1)

    finished_month = clock.month
    month_changed = clock.advance_week()

    month_logs: List[str] = list(runtime.partial_logs)
    if month_changed:
        month_logs.extend(process_end_of_month(horses, finished_month))
        for h in horses:
            if h.retired and h.retire_reason == "9歳終了による強制引退":
                msg = retire_horse(h, broodmares, stallions, force=True)
                month_logs.append(msg)

    prize_by_horse_id: Dict[str, int] = {}
    for res in runtime.partial_results:
        for rn in res.runners:
            if rn.prize > 0 and rn.owner_label != "NPC" and rn.horse_id:
                prize_by_horse_id[rn.horse_id] = (
                    prize_by_horse_id.get(rn.horse_id, 0) + rn.prize
                )

    summary = WeekSummary(
        clock_label=current_label,
        race_results=list(runtime.partial_results),
        month_logs=month_logs,
    )

    runtime.reset_for_week(clock.total_weeks)

    return CompletedWeekEvent(
        summary=summary,
        finished_week_no=finished_week_no,
        prize_by_horse_id=prize_by_horse_id,
    )


def sync_auto_schedule(
    clock: GameClock,
    horses: List[Horse],
    entries_by_week: Dict[int, Dict[int, List[RaceEntry]]],
    broodmares: List[Broodmare],
    stallions: List[Stallion],
    runtime: ScheduleRuntime,
    npc_jockeys: Optional[List[Jockey]] = None,
    ride_priority: RidePriorityMode = RidePriorityMode.FIRST_COME,
    now: Optional[datetime] = None,
) -> List[CompletedWeekEvent]:
    """
    現在時刻（JST）をもとに、発走時刻を過ぎたレースを10分間隔で順次自動消化し、
    10R完了した週は次週へ進める。
    """
    if npc_jockeys is None:
        npc_jockeys = create_npc_jockeys()

    now_jst = (now or datetime.now(JST)).astimezone(JST)
    completed_events: List[CompletedWeekEvent] = []

    while True:
        if runtime.active_week_no != clock.total_weeks:
            runtime.reset_for_week(clock.total_weeks)

        courses = create_default_week_courses(clock.month, clock.week_in_month)
        week_entries = entries_by_week.get(clock.total_weeks, {})

        advanced_any_race = False
        while runtime.next_race_index < RACES_PER_WEEK:
            course = courses[runtime.next_race_index]
            start_dt = race_start_jst(clock.total_weeks, course.race_no)
            if now_jst < start_dt:
                break

            res = _simulate_single_race_in_runtime(
                clock=clock,
                course=course,
                raw_entries=week_entries.get(course.race_no, []),
                runtime=runtime,
                npc_jockeys=npc_jockeys,
                ride_priority=ride_priority,
            )
            runtime.partial_results.append(res)
            runtime.next_race_index += 1
            advanced_any_race = True

        if runtime.next_race_index >= RACES_PER_WEEK:
            event = _finalize_current_week(
                clock=clock,
                horses=horses,
                entries_by_week=entries_by_week,
                broodmares=broodmares,
                stallions=stallions,
                runtime=runtime,
            )
            completed_events.append(event)
            continue

        if not advanced_any_race:
            break

    return completed_events


def run_one_week_manual(
    clock: GameClock,
    horses: List[Horse],
    entries_by_week: Dict[int, Dict[int, List[RaceEntry]]],
    broodmares: List[Broodmare],
    stallions: List[Stallion],
    runtime: ScheduleRuntime,
    npc_jockeys: Optional[List[Jockey]] = None,
    ride_priority: RidePriorityMode = RidePriorityMode.FIRST_COME,
) -> CompletedWeekEvent:
    """テスト用：現在週の残りレースをまとめて消化し、1週進める"""
    if npc_jockeys is None:
        npc_jockeys = create_npc_jockeys()

    if runtime.active_week_no != clock.total_weeks:
        runtime.reset_for_week(clock.total_weeks)

    courses = create_default_week_courses(clock.month, clock.week_in_month)
    week_entries = entries_by_week.get(clock.total_weeks, {})

    while runtime.next_race_index < RACES_PER_WEEK:
        course = courses[runtime.next_race_index]
        res = _simulate_single_race_in_runtime(
            clock=clock,
            course=course,
            raw_entries=week_entries.get(course.race_no, []),
            runtime=runtime,
            npc_jockeys=npc_jockeys,
            ride_priority=ride_priority,
        )
        runtime.partial_results.append(res)
        runtime.next_race_index += 1

    return _finalize_current_week(
        clock=clock,
        horses=horses,
        entries_by_week=entries_by_week,
        broodmares=broodmares,
        stallions=stallions,
        runtime=runtime,
    )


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
