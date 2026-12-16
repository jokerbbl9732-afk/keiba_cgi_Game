from __future__ import annotations

import json
import os
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from flask import Flask, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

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
    CompletedWeekEvent,
    GameClock,
    RidePriorityMode,
    ScheduleRuntime,
    Stallion,
    WeekSummary,
    check_consecutive_week_warning,
    create_default_week_courses,
    describe_next_schedule,
    retire_horse,
    run_one_week_manual,
    sync_auto_schedule,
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
from race_engine import ALL_STYLES, EvenMonthMenu, Horse, RaceEntry, RaceResult

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "cgi-keiba-dev-secret-key")


@dataclass
class OwnerAccount:
    owner_id: int
    username: str
    password_hash: str
    funds: int
    player_jockey: Jockey
    custom_jockey: Optional[Jockey] = None
    broodmares: List[Broodmare] = field(default_factory=list)
    messages: List[str] = field(default_factory=list)
    ride_priority: RidePriorityMode = RidePriorityMode.FIRST_COME

@dataclass
class OwnerViewState:
    """テンプレート互換のための馬主視点ビュー"""
    owner_id: int
    owner_name: str
    funds: int
    clock: GameClock
    broodmares: List[Broodmare]
    stallions: List[Stallion]
    player_jockey: Jockey
    npc_jockeys: List[Jockey]
    ride_priority: RidePriorityMode
    messages: List[str]
    horses: List[Horse]
    last_week_summary: Optional[WeekSummary] = None
    custom_jockey: Optional[Jockey] = None



    @property
    def _all_horses(self) -> List[Horse]:
        return self.horses

    def active_horses(self) -> List[Horse]:
        return [
            h for h in self.horses
            if not h.is_npc and not h.retired and h.owner_id == self.owner_id
        ]

    def retired_horses(self) -> List[Horse]:
        return [
            h for h in self.horses
            if not h.is_npc and h.retired and h.owner_id == self.owner_id
        ]

    def available_jockeys(self) -> List[Jockey]:
        jockeys: List[Jockey] = []
        if self.custom_jockey is not None:
            jockeys.append(self.custom_jockey)
        return jockeys + self.npc_jockeys



class WorldState:
    def __init__(self) -> None:
        self.clock = GameClock(year=1, month=1, week_in_month=1, total_weeks=1)
        self.schedule = ScheduleRuntime(active_week_no=1)
        self.npc_jockeys: List[Jockey] = create_npc_jockeys()
        self.stallions: List[Stallion] = [
            Stallion(
                id="sire_base_1",
                name="キングスピカ",
                owner_id=0,
                stakes_wins=2,
                speed=98.0,
                sustain=85.0,
                burst=74.0,
                best_style="先行",
                distance_cat=DistanceCategory.MID,
                bloodline="B系",
                stud_fee=5_000_000,
            )
        ]
        self.horses: List[Horse] = []
        self.entries_by_week: Dict[int, Dict[int, List[RaceEntry]]] = {}
        self.last_week_summary: Optional[WeekSummary] = None

        self.owners: Dict[int, OwnerAccount] = {}
        self.username_to_id: Dict[str, int] = {}
        self._next_owner_id: int = 1

    def create_owner(self, username: str, password: str) -> OwnerAccount:
        owner_id = self._next_owner_id
        self._next_owner_id += 1

        starters = create_starter_broodmares()
        _, starter_bm = select_initial_setup(starters[1])
        initial_funds: int = 100_000_000

        player_jockey = Jockey(
            id=f"pj_{owner_id}_{uuid.uuid4().hex[:4]}",
            name=f"{username}専属騎手",
            is_npc=False,
            owner_id=owner_id,
            nige=75.0,
            senkou=75.0,
            sashi=62.0,
            oikomi=60.0,
            skill_desc="自馬騎乗で4脚質が成長",
        )

        starter_horse = Horse(
            id=f"h_{owner_id}_{uuid.uuid4().hex[:6]}",
            name=f"{username}号",
            owner_id=owner_id,
            is_npc=False,
            sex="牡",
            age=3,
            horse_class="新馬",
            best_style="先行",
            distance_apt=1700,
            distance_min=1400,
            distance_max=2000,
            speed=94.0,
            sustain=78.0,
            burst=78.0,
            max_stamina_hp=105.0,
            stamina_hp=105.0,
            sire_name="ファーストシアー",
            dam_name="ファーストクイーン",
        )
        self.horses.append(starter_horse)

        account = OwnerAccount(
            owner_id=owner_id,
            username=username,
            password_hash=generate_password_hash(password),
            funds=initial_funds,
            player_jockey=player_jockey,
            broodmares=[starter_bm] if starter_bm else [],
            messages=[
                f"馬主「{username}」として登録しました！資金1億円・現役馬1頭・繁殖牝馬1頭からスタートです。"
            ],
        )
        self.owners[owner_id] = account
        self.username_to_id[username] = owner_id
        return account

    def get_owner(self, owner_id: Optional[int]) -> Optional[OwnerAccount]:
        if owner_id is None:
            return None
        return self.owners.get(owner_id)

    def find_horse(self, horse_id: str) -> Optional[Horse]:
        return next((h for h in self.horses if h.id == horse_id), None)

    def find_jockey(self, owner: OwnerAccount, jockey_id: str) -> Optional[Jockey]:
        pool: List[Jockey] = []
        if owner.custom_jockey is not None:
            pool.append(owner.custom_jockey)
        pool.extend(self.npc_jockeys)
        return next((j for j in pool if j.id == jockey_id), None)



    def find_broodmare(self, owner: OwnerAccount, bm_id: str) -> Optional[Broodmare]:
        return next((b for b in owner.broodmares if b.id == bm_id), None)

    def find_stallion(self, st_id: str) -> Optional[Stallion]:
        return next((s for s in self.stallions if s.id == st_id), None)

    def build_owner_view(self, owner: OwnerAccount) -> OwnerViewState:
        return OwnerViewState(
            owner_id=owner.owner_id,
            owner_name=owner.username,
            funds=owner.funds,
            clock=self.clock,
            broodmares=owner.broodmares,
            stallions=self.stallions,
            player_jockey=owner.player_jockey,
            custom_jockey=owner.custom_jockey,
            npc_jockeys=self.npc_jockeys,
            ride_priority=owner.ride_priority,
            messages=owner.messages,
            horses=self.horses,
            last_week_summary=self.last_week_summary,
        )

    def _apply_completed_events(self, events: List[CompletedWeekEvent]) -> None:
        if not events:
            return

        earned_by_owner: Dict[int, int] = {}
        for ev in events:
            self.last_week_summary = ev.summary
            for horse_id, prize in ev.prize_by_horse_id.items():
                h_obj = self.find_horse(horse_id)
                if h_obj and h_obj.owner_id is not None:
                    earned_by_owner[h_obj.owner_id] = (
                        earned_by_owner.get(h_obj.owner_id, 0) + prize
                    )

            for oid, earned in earned_by_owner.items():
                acc = self.get_owner(oid)
                if acc:
                    acc.funds += earned
                    acc.messages.append(
                        f"[{ev.summary.clock_label}] のレースで賞金 {earned:,}円 を獲得しました！"
                    )
            earned_by_owner.clear()

            if ev.summary.month_logs:
                for acc in self.owners.values():
                    acc.messages.extend(ev.summary.month_logs)

    def sync_time(self) -> None:
        ref_owner = next(iter(self.owners.values()), None)
        priority = ref_owner.ride_priority if ref_owner else RidePriorityMode.FIRST_COME
        broodmares_pool: List[Broodmare] = []
        for acc in self.owners.values():
            broodmares_pool.extend(acc.broodmares)

        events = sync_auto_schedule(
            clock=self.clock,
            horses=self.horses,
            entries_by_week=self.entries_by_week,
            broodmares=broodmares_pool,
            stallions=self.stallions,
            runtime=self.schedule,
            npc_jockeys=self.npc_jockeys,
            ride_priority=priority,
        )
        self._apply_completed_events(events)

    def advance_week_manually(self, actor: OwnerAccount) -> None:
        broodmares_pool: List[Broodmare] = []
        for acc in self.owners.values():
            broodmares_pool.extend(acc.broodmares)

        event = run_one_week_manual(
            clock=self.clock,
            horses=self.horses,
            entries_by_week=self.entries_by_week,
            broodmares=broodmares_pool,
            stallions=self.stallions,
            runtime=self.schedule,
            npc_jockeys=self.npc_jockeys,
            ride_priority=actor.ride_priority,
        )
        self._apply_completed_events([event])


WORLD = WorldState()


def current_owner() -> Optional[OwnerAccount]:
    raw_id = session.get("owner_id")
    if raw_id is None:
        return None
    owner = WORLD.get_owner(int(raw_id))
    if owner is None:
        session.pop("owner_id", None)
    return owner


def _is_horse_registered_anywhere(horse_id: str) -> bool:
    for week_map in WORLD.entries_by_week.values():
        for r_entries in week_map.values():
            if any(ent.horse.id == horse_id for ent in r_entries):
                return True
    return False


def _can_rename_before_debut(horse: Horse, owner_id: int) -> Tuple[bool, str]:
    if horse.owner_id != owner_id or horse.is_npc:
        return False, "自分の所有馬のみ名前を変更できます。"
    if horse.retired:
        return False, "引退済みの馬の名前は変更できません。"
    if (
        horse.wins > 0
        or getattr(horse, "starts", 0) > 0
        or _is_horse_registered_anywhere(horse.id)
    ):
        return False, "デビュー済みまたは出走登録中の馬は名前を変更できません。"
    return True, ""


def _serialize_race_results(results: List[RaceResult]) -> List[dict]:
    payload = []
    for r in results:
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
    return payload


def _build_races_payload(
    summary: Optional[WeekSummary],
    partial_results: Optional[List[RaceResult]] = None,
) -> str:
    if partial_results:
        return json.dumps(_serialize_race_results(partial_results), ensure_ascii=False)
    if not summary:
        return "[]"
    return json.dumps(_serialize_race_results(summary.race_results), ensure_ascii=False)


def _build_horses_detail_payload(horses: List[Horse], owners: Dict[int, OwnerAccount]) -> str:
    items = {}
    for h in horses:
        if h.is_npc:
            continue
        owner_acc = owners.get(h.owner_id) if h.owner_id is not None else None
        owner_text = owner_acc.username if owner_acc else (f"馬主#{h.owner_id}" if h.owner_id else "-")
        items[h.id] = {
            "id": h.id,
            "name": h.name,
            "owner_name": owner_text,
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


@app.route("/login", methods=["GET", "POST"])
def login_route():
    WORLD.sync_time()
    error: Optional[str] = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not username or not password:
            error = "馬主名とパスワードの両方を入力してください。"
        else:
            existing_id = WORLD.username_to_id.get(username)
            if existing_id is not None:
                acc = WORLD.owners[existing_id]
                if check_password_hash(acc.password_hash, password):
                    session["owner_id"] = acc.owner_id
                    return redirect(url_for("index"))
                error = "パスワードが一致しません。"
            else:
                acc = WORLD.create_owner(username=username, password=password)
                session["owner_id"] = acc.owner_id
                return redirect(url_for("index"))

    return render_template("login.html", error=error)


import copy
from types import SimpleNamespace
@app.route("/logout")
def logout_route():
    session.pop("owner_id", None)
    return redirect(url_for("login_route"))
import random

SPECIAL_TRAIT_POOL = [
    # 良性スキル
    "牝馬◯", "剛腕", "風車ムチ", "折り合い◯", "平場◯",
    "園田◯", "姫路◯", "3歳戦◯", "古馬戦◯", "ゲート◯", "外枠◯",
    # マイナス特殊能力（ガチャや訓練で消去可能）
    "牝馬×", "折り合い×", "パワー不足", "差し損ね",
    "園田×", "姫路×", "3歳戦×", "古馬戦×", "ゲート×", "外枠×",
]

NEGATIVE_TRAITS = {
    "牝馬×", "折り合い×", "パワー不足", "差し損ね",
    "園田×", "姫路×", "3歳戦×", "古馬戦×", "ゲート×", "外枠×",
}


OPPOSITE_INITIAL_TRAITS: dict[str, str] = {
    "牝馬◯": "牝馬×",
    "牝馬×": "牝馬◯",
    "折り合い◯": "折り合い×",
    "折り合い×": "折り合い◯",
    "園田◯": "園田×",
    "園田×": "園田◯",
    "姫路◯": "姫路×",
    "姫路×": "姫路◯",
    "3歳戦◯": "3歳戦×",
    "3歳戦×": "3歳戦◯",
    "古馬戦◯": "古馬戦×",
    "古馬戦×": "古馬戦◯",
    "ゲート◯": "ゲート×",
    "ゲート×": "ゲート◯",
    "外枠◯": "外枠×",
    "外枠×": "外枠◯",
}


def roll_initial_traits(count: int = 2) -> list[str]:
    # マイナス能力を1つは混ぜつつ、良性・マイナスから反対特性の重複なしで抽選
    neg_pool = list(NEGATIVE_TRAITS)
    pos_pool = [t for t in SPECIAL_TRAIT_POOL if t not in NEGATIVE_TRAITS]

    picked: list[str] = []
    if count >= 2 and neg_pool and random.random() < 0.75:
        picked.append(random.choice(neg_pool))

    combined = [t for t in (pos_pool + neg_pool) if t not in picked]
    random.shuffle(combined)
    while len(picked) < count and combined:
        cand = combined.pop()
        opp = OPPOSITE_INITIAL_TRAITS.get(cand)
        if opp and opp in picked:
            continue
        picked.append(cand)
    return picked


@app.route("/jockeys/create", methods=["POST"])
def create_jockey_route():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    jockey_name = (request.form.get("jockey_name") or "").strip()[:12]
    specialty = (request.form.get("specialty") or "senkou").strip()

    if owner.custom_jockey is not None or bool(getattr(owner, "custom_jockey_created", False)):
        owner.messages.append("自分で作成できる騎手は1人までです。名前を変える場合は「騎手名変更」を使ってください。")
        return redirect(url_for("index"))

    if not jockey_name:
        owner.messages.append("騎手名を入力してください。")
        return redirect(url_for("index"))

    # 得意脚質をB帯（72.0）、残り3脚質をC〜D帯（48.0〜56.0）に設定
    stat_map = {
        "nige": 50.0,
        "senkou": 56.0,
        "sashi": 50.0,
        "oikomi": 48.0,
    }
    if specialty in stat_map:
        stat_map[specialty] = 72.0

    label_map = {
        "nige": "逃げ得意（B・他C〜D）",
        "senkou": "先行得意（B・他C〜D）",
        "sashi": "差し得意（B・他C〜D）",
        "oikomi": "追込得意（B・他C〜D）",
    }
    skill_text = label_map.get(specialty, "カスタム騎手（B・他C〜D）")

    new_jockey = Jockey(
        id=f"custom_jockey_{owner.owner_id}_1",
        name=jockey_name,
        is_npc=False,
        owner_id=owner.owner_id,
        nige=stat_map["nige"],
        senkou=stat_map["senkou"],
        sashi=stat_map["sashi"],
        oikomi=stat_map["oikomi"],
        skill_desc=skill_text,
    )
    initial_traits = roll_initial_traits(count=random.randint(1, 3))
    existing_traits = list(getattr(new_jockey, "traits", []) or [])
    for tr in initial_traits:
        if tr not in existing_traits:
            existing_traits.append(tr)
    setattr(new_jockey, "traits", existing_traits)

    owner.custom_jockey = new_jockey
    setattr(owner, "custom_jockey_created", True)
    traits_label = "、".join(existing_traits) if existing_traits else "なし"
    owner.messages.append(
        f"1人目の騎手「{jockey_name}」を作成しました（{skill_text}／初期特殊能力：{traits_label}）。"
    )
    return redirect(url_for("index"))

    owner.custom_jockey = new_jockey
    setattr(owner, "custom_jockey_created", True)
    owner.messages.append(f"1人目の騎手「{jockey_name}」を作成しました（{skill_text}）。")
    return redirect(url_for("index"))


    
    if hasattr(owner, "messages"):
            owner.messages.append(text)
    elif hasattr(WORLD, "messages"):
            WORLD.messages.append(text)
    elif hasattr(view_state, "messages"):
            view_state.messages.append(text)

    # すでに自分で作成した1人目の騎手がいる場合は追加させない
    if bool(getattr(owner, "custom_jockey_created", False)):
        add_msg("自分で作成できる騎手は1人までです。名前を変える場合は「騎手名変更」を使ってください。")
        return redirect(url_for("index"))

    if not jockey_name:
        add_msg("騎手名を入力してください。")
        return redirect(url_for("index"))

    # 得意脚質をB帯（72）、残り3脚質をC〜D帯（48〜58）に設定
    stat_map = {
        "nige": 50,
        "senkou": 56,
        "sashi": 50,
        "oikomi": 48,
    }
    if specialty in stat_map:
        stat_map[specialty] = 72

    avail = list(view_state.available_jockeys())
    sample = avail[0] if avail else None
    owner_key = getattr(owner, "owner_id", None) or getattr(owner, "id", "owner")
    new_id = f"custom_jockey_{owner_key}_1"

    label_map = {
        "nige": "逃げ得意（B・他C〜D）",
        "senkou": "先行得意（B・他C〜D）",
        "sashi": "差し得意（B・他C〜D）",
        "oikomi": "追込得意（B・他C〜D）",
    }
    skill_text = label_map.get(specialty, "カスタム騎手（B・他C〜D）")

    attrs = {
        "id": new_id,
        "name": jockey_name,
        "is_npc": False,
        "nige": stat_map["nige"],
        "senkou": stat_map["senkou"],
        "sashi": stat_map["sashi"],
        "oikomi": stat_map["oikomi"],
        "skill_desc": skill_text,
    }

    if sample is not None and not isinstance(sample, dict):
        cls = type(sample)
        new_jockey = None
        try:
            new_jockey = cls(**attrs)
        except Exception:
            try:
                new_jockey = cls()
            except Exception:
                try:
                    new_jockey = copy.copy(sample)
                except Exception:
                    new_jockey = SimpleNamespace()

        for k, v in attrs.items():
            try:
                setattr(new_jockey, k, v)
            except Exception:
                pass
    else:
        new_jockey = dict(attrs)

    # 騎手リストの格納先へ追加
    added = False
    for container in (
        getattr(owner, "jockeys", None),
        getattr(WORLD, "custom_jockeys", None),
        getattr(WORLD, "jockeys", None),
    ):
        if isinstance(container, list):
            container.append(new_jockey)
            added = True
            break

    if not added and isinstance(view_state.available_jockeys(), list):
        view_state.available_jockeys().append(new_jockey)

    setattr(owner, "custom_jockey_created", True)
    add_msg(f"1人目の騎手「{jockey_name}」を作成しました（{skill_text}）。")
    return redirect(url_for("index"))

@app.route("/jockeys/rename", methods=["POST"])
def rename_jockey_route():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    jockey_id = (request.form.get("jockey_id") or "").strip()
    new_name = (request.form.get("new_name") or "").strip()[:12]
    view_state = WORLD.build_owner_view(owner)

    if not new_name:
        owner.messages.append("新しい騎手名を入力してください。")
        return redirect(url_for("index"))

    target = None
    for j in view_state.available_jockeys():
        jid = j["id"] if isinstance(j, dict) else getattr(j, "id", None)
        if str(jid) == jockey_id:
            target = j
            break

    if target is None:
        owner.messages.append("対象の騎手が見つかりませんでした。")
        return redirect(url_for("index"))

    is_npc = target.get("is_npc", False) if isinstance(target, dict) else getattr(target, "is_npc", False)
    if is_npc:
        owner.messages.append("NPC騎手の名前は変更できません。プレイヤー騎手を選択してください。")
        return redirect(url_for("index"))

    if isinstance(target, dict):
        old_name = target.get("name", "")
        target["name"] = new_name
    else:
        old_name = getattr(target, "name", "")
        target.name = new_name

    owner.messages.append(f"騎手名を「{old_name}」から「{new_name}」に変更しました。")
    return redirect(url_for("index"))

@app.route("/")
def index():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    view_state = WORLD.build_owner_view(owner)
    cur_week = WORLD.clock.total_weeks
    _, next_month, next_week_in_month, next_week_total = WORLD.clock.next_week_info()

    this_week_courses = create_default_week_courses(WORLD.clock.month, WORLD.clock.week_in_month)
    next_week_courses = create_default_week_courses(next_month, next_week_in_month)

    this_week_entries = WORLD.entries_by_week.get(cur_week, {})
    next_week_entries = WORLD.entries_by_week.get(next_week_total, {})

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
        for j in view_state.available_jockeys()
    ]

    train_cooldown = owner.player_jockey.remaining_train_cooldown(WORLD.clock.total_weeks)
    next_schedule_text = describe_next_schedule(WORLD.clock, WORLD.schedule)
    partial_results = (
        WORLD.schedule.partial_results
        if WORLD.schedule.active_week_no == cur_week and WORLD.schedule.partial_results
        else None
    )

    return render_template(
        "index.html",
        state=view_state,
        cur_week=cur_week,
        next_week_total=next_week_total,
        next_week_label=WORLD.clock.next_week_label(),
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
        next_schedule_text=next_schedule_text,
        races_json=_build_races_payload(WORLD.last_week_summary, partial_results=partial_results),
        horses_detail_json=_build_horses_detail_payload(WORLD.horses, WORLD.owners),
    )


@app.route("/set_ride_priority", methods=["POST"])
def set_ride_priority_route():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    mode_val = request.form.get("ride_priority", "")
    try:
        owner.ride_priority = RidePriorityMode(mode_val)
        owner.messages.append(f"騎乗順（競合時の優先ルール）を「{owner.ride_priority.value}順」に変更しました。")
    except ValueError:
        pass
    return redirect(url_for("index"))


@app.route("/register_race", methods=["POST"])
def register_race():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    target_week = int(request.form.get("target_week", WORLD.clock.total_weeks))
    allowed_weeks = {WORLD.clock.total_weeks, WORLD.clock.total_weeks + 1}
    if target_week not in allowed_weeks:
        owner.messages.append("登録できるのは今週と来週（2週間分）までです。")
        return redirect(url_for("index"))

    race_no = int(request.form["race_no"])
    if target_week == WORLD.clock.total_weeks and WORLD.schedule.active_week_no == WORLD.clock.total_weeks:
        if race_no <= WORLD.schedule.next_race_index:
            owner.messages.append(f"今週の第{race_no}Rはすでに発走済みのため登録できません。")
            return redirect(url_for("index"))

    horse_id = request.form["horse_id"]
    jockey_id = request.form["jockey_id"]
    chosen_style = request.form["chosen_style"]

    horse = WORLD.find_horse(horse_id)
    jockey = WORLD.find_jockey(owner, jockey_id)
    if horse and horse.owner_id == owner.owner_id and not horse.retired and jockey and chosen_style in ALL_STYLES:
        warn = check_consecutive_week_warning(WORLD.entries_by_week, target_week, horse)
        entry = RaceEntry(
            horse=horse,
            jockey=jockey,
            chosen_style=chosen_style,
        )
        week_map = WORLD.entries_by_week.setdefault(target_week, {})
        week_map.setdefault(race_no, []).append(entry)

        week_tag = "今週" if target_week == WORLD.clock.total_weeks else "来週"
        owner.messages.append(
            f"[{week_tag}] 第{race_no}Rに {horse.name}（騎手:{jockey.name} / 作戦:{chosen_style}）を登録しました。"
        )
        if warn:
            owner.messages.append(warn)
    return redirect(url_for("index"))


@app.route("/cancel_registration", methods=["POST"])
def cancel_registration_route():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    target_week = int(request.form["target_week"])
    race_no = int(request.form["race_no"])
    idx = int(request.form["idx"])

    week_map = WORLD.entries_by_week.get(target_week, {})
    r_list = week_map.get(race_no, [])
    if 0 <= idx < len(r_list):
        target_entry = r_list[idx]
        if target_entry.horse.owner_id != owner.owner_id:
            owner.messages.append("他の馬主の登録馬は取り消せません。")
            return redirect(url_for("index"))

        removed = r_list.pop(idx)
        if not r_list:
            week_map.pop(race_no, None)
        if not week_map:
            WORLD.entries_by_week.pop(target_week, None)
        week_tag = "今週" if target_week == WORLD.clock.total_weeks else "来週"
        owner.messages.append(f"[{week_tag}] 第{race_no}Rの {removed.horse.name} の登録を取り消しました。")
    return redirect(url_for("index"))


@app.route("/advance_week", methods=["POST"])
def advance_week():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    WORLD.advance_week_manually(owner)
    return redirect(url_for("index"))


@app.route("/train_jockey", methods=["POST"])
def train_jockey_route():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    stat_key = request.form.get("stat_key", "senkou")
    plan_key = request.form.get("plan_key", "normal")
    plan = JOCKEY_TRAIN_PLANS.get(plan_key, JOCKEY_TRAIN_PLANS["normal"])
    cost = int(plan["cost"])

    if owner.funds < cost:
        owner.messages.append(f"資金が不足しています（必要額：{cost:,}円）。")
        return redirect(url_for("index"))

    ok, spent, msg = owner.player_jockey.train_stat(
        stat_key=stat_key,
        current_week=WORLD.clock.total_weeks,
        plan_key=plan_key,
    )
    if ok:
        owner.funds -= spent
    owner.messages.append(msg)
    return redirect(url_for("index"))


from jockey import (
    SIGNATURE_GACHA_COST,
    TRAIT_GACHA_COST,
    is_owned_jockey,
    roll_signature_skill_gacha,
    roll_special_trait_gacha,
)


@app.route("/skill_gacha", methods=["POST"])
def skill_gacha_route():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    jockey_id = (request.form.get("jockey_id") or "").strip()
    gacha_mode = (request.form.get("gacha_mode") or "trait").strip()
    jockey = WORLD.find_jockey(owner, jockey_id)

    if not jockey:
        owner.messages.append("対象の騎手が見つかりませんでした。")
        return redirect(url_for("index"))

    if gacha_mode in ("signature", "sig", "100m", "plus"):
        cost = SIGNATURE_GACHA_COST
        if owner.funds < cost:
            owner.messages.append(f"資金が不足しています（必要額：{cost:,}円）。")
            return redirect(url_for("index"))

        owner.funds -= cost
        picked, msg = roll_signature_skill_gacha(jockey)
        if picked is None:
            owner.funds += cost
        owner.messages.append(msg)
        return redirect(url_for("index"))

    if not is_owned_jockey(owner, jockey):
        owner.messages.append("3,000万円の特殊能力ガチャは自分の騎手限定です。")
        return redirect(url_for("index"))

    cost = TRAIT_GACHA_COST
    if owner.funds < cost:
        owner.messages.append(f"資金が不足しています（必要額：{cost:,}円）。")
        return redirect(url_for("index"))

    owner.funds -= cost
    picked, msg = roll_special_trait_gacha(jockey)
    if picked is None:
        owner.funds += cost
    owner.messages.append(msg)
    return redirect(url_for("index"))



@app.route("/set_menu/<horse_id>", methods=["POST"])
def set_menu_route(horse_id: str):
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    horse = WORLD.find_horse(horse_id)
    menu_val = request.form.get("training_menu", "")
    if horse and horse.owner_id == owner.owner_id:
        horse.training_menu = EvenMonthMenu(menu_val)
        owner.messages.append(f"{horse.name} の偶数月メニューを「{horse.training_menu.value}」に設定しました。")
    return redirect(url_for("index"))


@app.route("/retire_horse/<horse_id>", methods=["POST"])
def retire_horse_route(horse_id: str):
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    horse = WORLD.find_horse(horse_id)
    if horse and horse.owner_id == owner.owner_id:
        msg = retire_horse(horse, owner.broodmares, WORLD.stallions, force=False)
        owner.messages.append(msg)
    return redirect(url_for("index"))


@app.route("/breed", methods=["POST"])
def breed_route():
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    bm_id = request.form["broodmare_id"]
    st_id = request.form["stallion_id"]
    foal_name = request.form.get("foal_name", "").strip() or f"仔馬_{uuid.uuid4().hex[:4]}"

    dam = WORLD.find_broodmare(owner, bm_id)
    sire = WORLD.find_stallion(st_id)
    if dam and sire:
        if owner.funds < sire.stud_fee:
            owner.messages.append("種付け料の資金が不足しています。")
            return redirect(url_for("index"))

        owner.funds -= sire.stud_fee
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
            owner_id=owner.owner_id,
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
        WORLD.horses.append(new_horse)
        owner.messages.append(
            f"新馬「{new_horse.name}」（{new_horse.sex}/{new_horse.age}歳/成長:{foal.growth_type.value}/"
            f"距離:{foal.distance_min}〜{foal.distance_max}m/体力:{foal.max_stamina_hp}/"
            f"遺伝:{foal.gene_rank.value}/適性:{new_horse.best_style}）が誕生！"
        )

    return redirect(url_for("index"))


@app.route("/change_gene/<horse_id>", methods=["POST"])
def change_gene_route(horse_id: str):
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    horse = WORLD.find_horse(horse_id)
    target_val = request.form.get("target_rank", "")
    cost = 5_000_000
    if horse and horse.owner_id == owner.owner_id:
        try:
            target_rank = GeneRank(target_val) if target_val else None
            owner.funds, new_rank = change_gene_rank(owner.funds, cost=cost, target_rank=target_rank)
            owner.messages.append(
                f"{horse.name} の遺伝ランクを {new_rank.value} に変更しました（-{cost:,}円）。"
            )
        except ValueError as e:
            owner.messages.append(str(e))
    return redirect(url_for("index"))


@app.route("/rename_horse/<horse_id>", methods=["POST"])
def rename_horse_route(horse_id: str):
    WORLD.sync_time()
    owner = current_owner()
    if owner is None:
        return redirect(url_for("login_route"))

    horse = WORLD.find_horse(horse_id)
    if not horse:
        owner.messages.append("対象の馬が見つかりませんでした。")
        return redirect(url_for("index"))

    allowed, reason = _can_rename_before_debut(horse, owner.owner_id)
    if not allowed:
        owner.messages.append(reason)
        return redirect(url_for("index"))

    new_name = request.form.get("new_name", "").strip()
    if not new_name:
        owner.messages.append("新しい馬名を入力してください。")
        return redirect(url_for("index"))
    if len(new_name) > 9:
        owner.messages.append("馬名は9文字以内で入力してください。")
        return redirect(url_for("index"))

    old_name = horse.name
    horse.name = new_name
    owner.messages.append(f"デビュー前の馬名を変更しました：「{old_name}」→「{new_name}」")
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run(debug=True)
