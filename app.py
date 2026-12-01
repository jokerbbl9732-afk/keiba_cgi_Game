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
        return [self.player_jockey] + self.npc_jockeys


class WorldState:
    def __init__(self) -> None:
        self.clock = GameClock(year=1, month=1, week_in_month=1, total_weeks=1)
        self.schedule = ScheduleRuntime(active_week_no=1)
        self.npc_jockeys: List[Jockey] = create_npc_jockeys()
        self.stallions: List[Stallion] = [
            Stallion(
                id="sire_base_1",
                name="ベース種牡馬キング",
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
            sustain=70.0,
            burst=68.0,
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
        pool = [owner.player_jockey] + self.npc_jockeys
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

