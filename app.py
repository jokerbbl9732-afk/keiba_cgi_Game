from __future__ import annotations

import json
import uuid
from typing import Dict, List, Optional

from flask import Flask, redirect, render_template, request, url_for

from broodmare import (
    Broodmare,
    DistanceCategory,
    GeneRank,
    breed_foal,
    change_gene_rank,
    create_starter_broodmares,
    select_initial_setup,
)
from game_loop import (
    GameClock,
    RidePriorityMode,
    Stallion,
    WeekSummary,
    check_consecutive_week_warning,
    create_default_week_courses,
    retire_horse,
    run_one_week,
)
from jockey import (
    Condition,
    GACHA_PLUS_COST,
    GACHA_RANDOM_COST,
    JOCKEY_STAT_LABELS,
    JOCKEY_TRAIN_PLANS,
    Jockey,
    create_npc_jockeys,
    roll_skill_gacha,
    value_to_rank,
)
from race_engine import ALL_STYLES, EvenMonthMenu, Horse, RaceEntry

app = Flask(__name__)


class GameState:
    def __init__(self) -> None:
        self.owner_id: int = 1
        self.clock = GameClock(year=1, month=1, week_in_month=1, total_weeks=1)
        self.ride_priority: RidePriorityMode = RidePriorityMode.FIRST_COME
        self.npc_jockeys: List[Jockey] = create_npc_jockeys()
        self.player_jockey = Jockey(
            id="pj_1",
            name="自厩舎騎手",
            is_npc=False,
            owner_id=self.owner_id,
            nige=65.0,
            senkou=65.0,
            sashi=62.0,
            oikomi=60.0,
            skill_desc="自馬騎乗で4脚質が成長",
        )

        starters = create_starter_broodmares()
        funds, starter_bm = select_initial_setup(starters[1])
        self.funds: int = funds
        self.broodmares: List[Broodmare] = [starter_bm] if starter_bm else []
        self.stallions: List[Stallion] = [
            Stallion(
                id="sire_base_1",
                name="ベース種牡馬キング",
                owner_id=0,
                stakes_wins=2,
                speed=78.0,
                sustain=75.0,
                burst=74.0,
                best_style="先行",
                distance_cat=DistanceCategory.MID,
                bloodline="B系",
                stud_fee=5_000_000,
            )
        ]

        self.horses: List[Horse] = [
            Horse(
                id="h_init_1",
                name="ファーストランナー",
                owner_id=self.owner_id,
                is_npc=False,
                sex="牡",
                age=3,
                horse_class="新馬",
                best_style="先行",
                distance_apt=1700,
                distance_min=1400,
                distance_max=2000,
                speed=74.0,
                sustain=70.0,
                burst=68.0,
                max_stamina_hp=105.0,
                stamina_hp=105.0,
                sire_name="ファーストシアー",
                dam_name="ファーストクイーン",
            )
        ]

        self.entries_by_week: Dict[int, Dict[int, List[RaceEntry]]] = {}
        self.last_week_summary: Optional[WeekSummary] = None
        self.messages: List[str] = ["1億円からスタートし、繁殖牝馬（3,000万円）を確保しました。"]

    def active_horses(self) -> List[Horse]:
        return [h for h in self.horses if not h.is_npc and not h.retired]

    def retired_horses(self) -> List[Horse]:
        return [h for h in self.horses if not h.is_npc and h.retired]

    def available_jockeys(self) -> List[Jockey]:
        return [self.player_jockey] + self.npc_jockeys

    def find_horse(self, horse_id: str) -> Optional[Horse]:
        return next((h for h in self.horses if h.id == horse_id), None)

    def find_jockey(self, jockey_id: str) -> Optional[Jockey]:
        return next((j for j in self.available_jockeys() if j.id == jockey_id), None)

    def find_broodmare(self, bm_id: str) -> Optional[Broodmare]:
        return next((b for b in self.broodmares if b.id == bm_id), None)

    def find_stallion(self, st_id: str) -> Optional[Stallion]:
        return next((s for s in self.stallions if s.id == st_id), None)


STATE = GameState()


def _build_races_payload(summary: Optional[WeekSummary]) -> str:
    if not summary:
        return "[]"
    payload = []
    for r in summary.race_results:
        payload.append(
            {
                "race_no": r.course.race_no,
                "name": r.course.name,
                "venue": r.course.venue,
                "surface": r.course.surface,
                "distance": r.course.distance,
                "track_condition": r.course.track_condition,
                "pace": r.pace,
                "commentary": r.commentary,
                "runners": [
                    {
                        "rank": rn.rank,
                        "gate_no": rn.gate_no,
                        "horse_name": rn.horse_name,
                        "owner_label": rn.owner_label,
                        "jockey_name": rn.jockey_name,
                        "chosen_style": rn.chosen_style,
                        "odds": rn.odds,
                        "prize": rn.prize,
                        "prize_fmt": f"{rn.prize:,}円",
                        "notes": " / ".join(rn.events + rn.triggered_skills),
                    }
                    for rn in r.runners
                ],
            }
        )
    return json.dumps(payload, ensure_ascii=False)


def _build_horses_detail_payload(horses: List[Horse]) -> str:
    items = {}
    for h in horses:
        if h.is_npc:
            continue
        items[h.id] = {
            "id": h.id,
            "name": h.name,
            "sex": h.sex,
            "age": h.age,
            "retired": h.retired,
            "horse_class": h.horse_class,
            "growth_type": f"{h.growth_type.value}（ピーク{h.growth_type.peak_age}歳）",
            "best_style": h.best_style,
            "distance_range": f"{h.distance_min}m 〜 {h.distance_max}m（前後100mまで許容）",
            "speed": h.speed,
            "sustain": h.sustain,
            "burst": h.burst,
            "stamina_hp": h.stamina_hp,
            "max_stamina_hp": h.max_stamina_hp,
            "condition": h.condition.value,
            "wins": h.wins,
            "stakes_wins": h.stakes_wins,
            "total_prize": f"{h.total_prize:,}円",
            "sire_name": h.sire_name,
            "dam_name": h.dam_name,
            "training_menu": h.training_menu.value,
            "pace_aptitude": h.pace_aptitude.value if h.retired else "非公開（引退後に判明）",
            "venue_aptitude": h.venue_aptitude.value if h.retired else "非公開（引退後に判明）",
            "retire_reason": h.retire_reason or "-",
        }
    return json.dumps(items, ensure_ascii=False)


@app.route("/")
def index():
    cur_week = STATE.clock.total_weeks
    _, next_month, next_week_in_month, next_week_total = STATE.clock.next_week_info()

    this_week_courses = create_default_week_courses(STATE.clock.month, STATE.clock.week_in_month)
    next_week_courses = create_default_week_courses(next_month, next_week_in_month)

    this_week_entries = STATE.entries_by_week.get(cur_week, {})
    next_week_entries = STATE.entries_by_week.get(next_week_total, {})

    jockey_rows = [
        {
            "id": j.id,
            "name": j.name,
            "is_npc": j.is_npc,
            "nige_rank": value_to_rank(j.nige),
            "nige_val": j.nige,
            "senkou_rank": value_to_rank(j.senkou),
            "senkou_val": j.senkou,
            "sashi_rank": value_to_rank(j.sashi),
            "sashi_val": j.sashi,
            "oikomi_rank": value_to_rank(j.oikomi),
            "oikomi_val": j.oikomi,
            "skill_desc": j.skill_desc or ("自馬騎乗で4脚質が成長" if not j.is_npc else ""),
        }
        for j in STATE.available_jockeys()
    ]

    train_cooldown = STATE.player_jockey.remaining_train_cooldown(STATE.clock.total_weeks)

    return render_template(
        "index.html",
        state=STATE,
        cur_week=cur_week,
        next_week_total=next_week_total,
        next_week_label=STATE.clock.next_week_label(),
        this_week_courses=this_week_courses,
        next_week_courses=next_week_courses,
        this_week_entries=this_week_entries,
        next_week_entries=next_week_entries,
        styles=ALL_STYLES,
        menus=list(EvenMonthMenu),
        gene_ranks=list(GeneRank),
        priority_modes=list(RidePriorityMode),
        jockey_rows=jockey_rows,
        stat_labels=JOCKEY_STAT_LABELS,
        train_plans=JOCKEY_TRAIN_PLANS,
        train_cooldown=train_cooldown,
        races_json=_build_races_payload(STATE.last_week_summary),
        horses_detail_json=_build_horses_detail_payload(STATE.horses),
    )


@app.route("/set_ride_priority", methods=["POST"])
def set_ride_priority_route():
    mode_val = request.form.get("ride_priority", "")
    try:
        STATE.ride_priority = RidePriorityMode(mode_val)
        STATE.messages.append(f"騎乗順（競合時の優先ルール）を「{STATE.ride_priority.value}順」に変更しました。")
    except ValueError:
        pass
    return redirect(url_for("index"))


@app.route("/register_race", methods=["POST"])
def register_race():
    target_week = int(request.form.get("target_week", STATE.clock.total_weeks))
    allowed_weeks = {STATE.clock.total_weeks, STATE.clock.total_weeks + 1}
    if target_week not in allowed_weeks:
        STATE.messages.append("登録できるのは今週と来週（2週間分）までです。")
        return redirect(url_for("index"))

    race_no = int(request.form["race_no"])
    horse_id = request.form["horse_id"]
    jockey_id = request.form["jockey_id"]
    chosen_style = request.form["chosen_style"]

    horse = STATE.find_horse(horse_id)
    jockey = STATE.find_jockey(jockey_id)
    if horse and not horse.retired and jockey and chosen_style in ALL_STYLES:
        warn = check_consecutive_week_warning(STATE.entries_by_week, target_week, horse)
        entry = RaceEntry(
            horse=horse,
            jockey=jockey,
            chosen_style=chosen_style,
        )
        week_map = STATE.entries_by_week.setdefault(target_week, {})
        week_map.setdefault(race_no, []).append(entry)

        week_tag = "今週" if target_week == STATE.clock.total_weeks else "来週"
        STATE.messages.append(
            f"[{week_tag}] 第{race_no}Rに {horse.name}（騎手:{jockey.name} / 作戦:{chosen_style}）を登録しました。"
        )
        if warn:
            STATE.messages.append(warn)
    return redirect(url_for("index"))


@app.route("/cancel_registration", methods=["POST"])
def cancel_registration_route():
    target_week = int(request.form["target_week"])
    race_no = int(request.form["race_no"])
    idx = int(request.form["idx"])

    week_map = STATE.entries_by_week.get(target_week, {})
    r_list = week_map.get(race_no, [])
    if 0 <= idx < len(r_list):
        removed = r_list.pop(idx)
        if not r_list:
            week_map.pop(race_no, None)
        if not week_map:
            STATE.entries_by_week.pop(target_week, None)
        week_tag = "今週" if target_week == STATE.clock.total_weeks else "来週"
        STATE.messages.append(f"[{week_tag}] 第{race_no}Rの {removed.horse.name} の登録を取り消しました。")
    return redirect(url_for("index"))


@app.route("/advance_week", methods=["POST"])
def advance_week():
    executed_week = STATE.clock.total_weeks
    week_entries = STATE.entries_by_week.pop(executed_week, {})

    summary = run_one_week(
        clock=STATE.clock,
        horses=STATE.horses,
        entries_by_race_no=week_entries,
        broodmares=STATE.broodmares,
        stallions=STATE.stallions,
        npc_jockeys=STATE.npc_jockeys,
        ride_priority=STATE.ride_priority,
    )
    STATE.last_week_summary = summary

    earned = 0
    for r in summary.race_results:
        for runner in r.runners:
            if runner.owner_label == f"馬主#{STATE.owner_id}" and runner.prize > 0:
                earned += runner.prize
    if earned > 0:
        STATE.funds += earned
        STATE.messages.append(f"今週のレースで賞金 {earned:,}円 を獲得しました！")

    if summary.month_logs:
        STATE.messages.extend(summary.month_logs)

    return redirect(url_for("index"))


@app.route("/train_jockey", methods=["POST"])
def train_jockey_route():
    stat_key = request.form.get("stat_key", "senkou")
    plan_key = request.form.get("plan_key", "normal")
    plan = JOCKEY_TRAIN_PLANS.get(plan_key, JOCKEY_TRAIN_PLANS["normal"])
    cost = int(plan["cost"])

    if STATE.funds < cost:
        STATE.messages.append(f"資金が不足しています（必要額：{cost:,}円）。")
        return redirect(url_for("index"))

    ok, spent, msg = STATE.player_jockey.train_stat(
        stat_key=stat_key,
        current_week=STATE.clock.total_weeks,
        plan_key=plan_key,
    )
    if ok:
        STATE.funds -= spent
    STATE.messages.append(msg)
    return redirect(url_for("index"))


@app.route("/skill_gacha", methods=["POST"])
def skill_gacha_route():
    jockey_id = request.form.get("jockey_id", "")
    gacha_mode = request.form.get("gacha_mode", "random")
    jockey = STATE.find_jockey(jockey_id)

    if not jockey:
        STATE.messages.append("対象の騎手が見つかりませんでした。")
        return redirect(url_for("index"))

    plus_only = gacha_mode == "plus"
    cost = GACHA_PLUS_COST if plus_only else GACHA_RANDOM_COST

    if STATE.funds < cost:
        STATE.messages.append(f"資金が不足しています（必要額：{cost:,}円）。")
        return redirect(url_for("index"))

    STATE.funds -= cost
    picked, msg = roll_skill_gacha(jockey, plus_only=plus_only)
    if picked is None:
        STATE.funds += cost
    STATE.messages.append(msg)
    return redirect(url_for("index"))


@app.route("/set_menu/<horse_id>", methods=["POST"])
def set_menu_route(horse_id: str):
    horse = STATE.find_horse(horse_id)
    menu_val = request.form.get("training_menu", "")
    if horse:
        horse.training_menu = EvenMonthMenu(menu_val)
        STATE.messages.append(f"{horse.name} の偶数月メニューを「{horse.training_menu.value}」に設定しました。")
    return redirect(url_for("index"))


@app.route("/retire_horse/<horse_id>", methods=["POST"])
def retire_horse_route(horse_id: str):
    horse = STATE.find_horse(horse_id)
    if horse:
        msg = retire_horse(horse, STATE.broodmares, STATE.stallions, force=False)
        STATE.messages.append(msg)
    return redirect(url_for("index"))


@app.route("/breed", methods=["POST"])
def breed_route():
    bm_id = request.form["broodmare_id"]
    st_id = request.form["stallion_id"]
    foal_name = request.form.get("foal_name", "").strip() or f"仔馬_{uuid.uuid4().hex[:4]}"

    dam = STATE.find_broodmare(bm_id)
    sire = STATE.find_stallion(st_id)
    if dam and sire:
        if STATE.funds < sire.stud_fee:
            STATE.messages.append("種付け料の資金が不足しています。")
            return redirect(url_for("index"))

        STATE.funds -= sire.stud_fee
        foal = breed_foal(
            dam=dam,
            sire_id=sire.id,
            sire_name=sire.name,
            sire_bloodline=sire.bloodline,
            sire_speed=sire.speed,
            sire_sustain=sire.sustain,
            sire_burst=sire.burst,
            sire_distance_cat=sire.distance_cat,
            sire_stakes_wins=sire.stakes_wins,
            foal_name=foal_name,
        )
        new_horse = Horse(
            id=f"h_{uuid.uuid4().hex[:8]}",
            name=foal.name,
            owner_id=STATE.owner_id,
            is_npc=False,
            sex=foal.sex,
            age=foal.age,
            horse_class="新馬",
            best_style=foal.best_style,
            distance_apt=foal.distance_apt,
            distance_min=foal.distance_min,
            distance_max=foal.distance_max,
            speed=foal.speed,
            sustain=foal.sustain,
            burst=foal.burst,
            max_stamina_hp=foal.max_stamina_hp,
            stamina_hp=foal.max_stamina_hp,
            sire_name=foal.sire_name,
            dam_name=foal.dam_name,
            growth_type=foal.growth_type,
            condition=Condition.NORMAL,
        )
        STATE.horses.append(new_horse)
        STATE.messages.append(
            f"新馬「{new_horse.name}」（{new_horse.sex}/{new_horse.age}歳/成長:{foal.growth_type.value}/"
            f"距離:{foal.distance_min}〜{foal.distance_max}m/体力:{foal.max_stamina_hp}/"
            f"遺伝:{foal.gene_rank.value}/適性:{new_horse.best_style}）が誕生！"
        )

    return redirect(url_for("index"))


@app.route("/change_gene/<horse_id>", methods=["POST"])
def change_gene_route(horse_id: str):
    horse = STATE.find_horse(horse_id)
    target_val = request.form.get("target_rank", "")
    cost = 5_000_000
    if horse:
        try:
            target_rank = GeneRank(target_val) if target_val else None
            STATE.funds, new_rank = change_gene_rank(STATE.funds, cost=cost, target_rank=target_rank)
            STATE.messages.append(
                f"{horse.name} の遺伝ランクを {new_rank.value} に変更しました（-{cost:,}円）。"
            )
        except ValueError as e:
            STATE.messages.append(str(e))
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
