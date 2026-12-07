from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import random
from typing import Dict, List, Optional, Tuple


# 馬の9脚質 -> 騎手の4脚質パラメータへの対応表
STYLE_TO_JOCKEY_KEY: Dict[str, str] = {
    "大逃げ": "nige",
    "逃げ": "nige",
    "逃先行": "senkou",
    "先行": "senkou",
    "好位": "senkou",
    "中団": "sashi",
    "差し": "sashi",
    "まくり": "oikomi",
    "直勝負": "oikomi",
}

JOCKEY_STAT_LABELS: Dict[str, str] = {
    "nige": "逃げ系",
    "senkou": "先行",
    "sashi": "差し",
    "oikomi": "追込系",
}

JOCKEY_TRAIN_COOLDOWN_WEEKS = 16  # 4ヶ月（1ヶ月4週 × 4）

JOCKEY_TRAIN_PLANS: Dict[str, Dict[str, object]] = {
    "normal": {
        "label": "通常トレーニング（1,000万円）",
        "cost": 10_000_000,
        "min_gain": 3.0,
        "max_gain": 5.0,
    },
    "camp": {
        "label": "特別合宿（3,000万円）",
        "cost": 30_000_000,
        "min_gain": 6.0,
        "max_gain": 9.0,
    },
}

GACHA_RANDOM_COST = 30_000_000
GACHA_PLUS_COST = 100_000_000


def value_to_rank(val: float) -> str:
    """数値(50〜100)を S / A / B / C / D ランクに変換"""
    if val >= 90:
        return "S"
    if val >= 80:
        return "A"
    if val >= 70:
        return "B"
    if val >= 60:
        return "C"
    return "D"


class Condition(str, Enum):
    """馬の調子"""
    BAD = "不調"
    NORMAL = "普通"
    GOOD = "好調"
    EXCELLENT = "絶好調"

    @property
    def level(self) -> int:
        order = {
            Condition.BAD: 1,
            Condition.NORMAL: 2,
            Condition.GOOD: 3,
            Condition.EXCELLENT: 4,
        }
        return order[self]

    def shifted(self, delta: int) -> "Condition":
        levels = [Condition.BAD, Condition.NORMAL, Condition.GOOD, Condition.EXCELLENT]
        idx = max(0, min(len(levels) - 1, self.level - 1 + delta))
        return levels[idx]


@dataclass(frozen=True)
class SkillSpec:
    code: str
    name: str
    desc: str
    is_plus: bool


SKILL_CATALOG: Dict[str, SkillSpec] = {
    "stakes_boost": SkillSpec(
        code="stakes_boost",
        name="重賞巧者",
        desc="重賞レースに騎乗すると能力アップ",
        is_plus=True,
    ),
    "weekly_rides_boost": SkillSpec(
        code="weekly_rides_boost",
        name="多忙の鞍上",
        desc="その週（1週10R）に騎乗するレースが多いほど能力アップ",
        is_plus=True,
    ),
    "inner_gate_boost": SkillSpec(
        code="inner_gate_boost",
        name="内枠職人",
        desc="内枠（1〜4枠）のレースで能力アップ",
        is_plus=True,
    ),
    "odds_15_boost": SkillSpec(
        code="odds_15_boost",
        name="穴の刺客",
        desc="単勝オッズ15倍以上で能力アップ",
        is_plus=True,
    ),
    "true_nige_boost": SkillSpec(
        code="true_nige_boost",
        name="逃げ適性マイスター",
        desc="大逃げ・逃げが得意脚質の馬で逃げ系を選択すると能力アップ",
        is_plus=True,
    ),
    "stamina_175_cond_up": SkillSpec(
        code="stamina_175_cond_up",
        name="強気勝負",
        desc="消費体力1.75倍になるが、調子を一段階上げて出走",
        is_plus=False,
    ),
    "good_or_poor_zero_stam": SkillSpec(
        code="good_or_poor_zero_stam",
        name="見極め・変動型",
        desc="好調以下なら凡走するが、消費体力0＆調子は通常通り変動",
        is_plus=False,
    ),
}


@dataclass
class Jockey:
    id: str
    name: str
    is_npc: bool = True
    owner_id: Optional[int] = None
    # 4脚質の熟練度（50.0〜100.0）
    nige: float = 55.0
    senkou: float = 55.0
    sashi: float = 55.0
    oikomi: float = 55.0
    skills: List[str] = field(default_factory=list)
    skill_desc: str = ""
    last_trained_week: Optional[int] = None

    def get_proficiency(self, horse_style: str) -> float:
        key = STYLE_TO_JOCKEY_KEY.get(horse_style, "senkou")
        return float(getattr(self, key))

    def get_rank(self, horse_style: str) -> str:
        return value_to_rank(self.get_proficiency(horse_style))

    def rank_summary(self) -> str:
        return " / ".join(
            f"{label}:{value_to_rank(getattr(self, key))}({getattr(self, key):.1f})"
            for key, label in JOCKEY_STAT_LABELS.items()
        )

    def remaining_train_cooldown(self, current_week: int) -> int:
        """再強化までに必要な残り週数を返す（0なら強化可能・NPCは対象外）"""
        if self.is_npc or self.last_trained_week is None:
            return 0
        elapsed = current_week - self.last_trained_week
        return max(0, JOCKEY_TRAIN_COOLDOWN_WEEKS - elapsed)

    def train_stat(
        self,
        stat_key: str,
        current_week: int,
        plan_key: str = "normal",
    ) -> Tuple[bool, int, str]:
        """自厩舎騎手の指定脚質を強化する（NPC騎手は対象外・4ヶ月クールタイム）"""
        if self.is_npc:
            return False, 0, "NPC騎手は強化対象外です。"

        if stat_key not in JOCKEY_STAT_LABELS:
            return False, 0, "強化対象の脚質が不正です。"

        remain = self.remaining_train_cooldown(current_week)
        if remain > 0:
            return (
                False,
                0,
                f"{self.name} はクールタイム中です（あと{remain}週／約{(remain + 3) // 4}ヶ月後に再強化可能）。",
            )

        current_val = float(getattr(self, stat_key))
        if current_val >= 100.0:
            return False, 0, f"{self.name} の{JOCKEY_STAT_LABELS[stat_key]}はすでに上限（100.0）です。"

        plan = JOCKEY_TRAIN_PLANS.get(plan_key, JOCKEY_TRAIN_PLANS["normal"])
        cost = int(plan["cost"])
        gain = round(random.uniform(float(plan["min_gain"]), float(plan["max_gain"])), 1)
        new_val = min(100.0, round(current_val + gain, 1))
        actual_gain = round(new_val - current_val, 1)

        setattr(self, stat_key, new_val)
        self.last_trained_week = current_week
        label = JOCKEY_STAT_LABELS[stat_key]
        return (
            True,
            cost,
            f"{self.name} の【{label}】を強化！（{current_val:.1f} → {new_val:.1f} / +{actual_gain}、次回強化は4ヶ月後）",
        )

    def grow_on_own_horse(
        self,
        horse_style: str,
        is_stakes: bool = False,
        finished_top3: bool = False,
    ) -> Dict[str, float]:
        """自分の馬に騎乗した際、該当脚質パラメータを伸ばす"""
        if self.is_npc:
            return {}

        key = STYLE_TO_JOCKEY_KEY.get(horse_style, "senkou")
        current = getattr(self, key)
        if current >= 100.0:
            return {}

        gain = random.uniform(0.3, 0.8)
        if is_stakes:
            gain += 0.4
        if finished_top3:
            gain += 0.3

        new_val = min(100.0, round(current + gain, 1))
        actual_gain = round(new_val - current, 1)
        setattr(self, key, new_val)
        return {key: actual_gain}


def refresh_jockey_skill_desc(jockey: Jockey) -> None:
    """保有スキルの説明文を最新状態に同期"""
    parts: List[str] = []
    if not jockey.is_npc:
        parts.append("自馬騎乗で4脚質が成長")
    for code in jockey.skills:
        spec = SKILL_CATALOG.get(code)
        if spec:
            tag = "プラス" if spec.is_plus else "特殊/リスク"
            parts.append(f"【{tag}】{spec.name}：{spec.desc}")
        else:
            parts.append(code)
    jockey.skill_desc = " / ".join(parts)


def roll_skill_gacha(
    jockey: Jockey,
    plus_only: bool = False,
) -> Tuple[Optional[SkillSpec], str]:
    """特殊能力ガチャ（3,000万円ランダム / 1億円プラス確定）"""
    candidates = [
        spec for spec in SKILL_CATALOG.values()
        if (not plus_only or spec.is_plus) and spec.code not in jockey.skills
    ]
    if not candidates:
        pool_label = "プラス系" if plus_only else "全"
        return None, f"{jockey.name} は獲得可能な{pool_label}特殊能力をすでにすべて習得済みです。"

    picked = random.choice(candidates)
    jockey.skills.append(picked.code)
    refresh_jockey_skill_desc(jockey)
    gacha_type = "プラス確定ガチャ（1億円）" if plus_only else "ランダム特殊能力ガチャ（3,000万円）"
    return picked, f"{gacha_type}で {jockey.name} が「{picked.name}」を習得！（{picked.desc}）"


@dataclass
class RaceEffect:
    """レース計算に渡す騎手由来の補正まとめ"""
    stamina_mult: float = 1.0
    allow_condition_change: bool = True
    effective_condition: Optional[Condition] = None
    score_mult: float = 1.0
    force_poor_run: bool = False
    triggered_skills: List[str] = field(default_factory=list)


def create_npc_jockeys() -> List[Jockey]:
    """固有スキル7種を割り当てたNPC騎手7名を生成（名前は適宜書き換え）"""
    return [
        Jockey(
            id="npc_stakes",
            name="尾牧太志",
            nige=82.0, senkou=95.0, sashi=94.0, oikomi=80.0,
            skills=["stakes_boost"],
            skill_desc="重賞レースに騎乗すると能力アップ",
        ),
        Jockey(
            id="npc_all_in",
            name="越村友洋",
            nige=74.0, senkou=83.0, sashi=95.0, oikomi=92.0,
            skills=["stamina_175_cond_up"],
            skill_desc="消費体力1.75倍になるが、調子を一段階上げて出走",
        ),
        Jockey(
            id="npc_busy_week",
            name="平瀬亘",
            nige=78.0, senkou=80.0, sashi=78.0, oikomi=76.0,
            skills=["weekly_rides_boost"],
            skill_desc="その週（1週10R）に騎乗するレースが多いほど能力アップ",
        ),
        Jockey(
            id="npc_check_only",
            name="小滝龍平",
            nige=74.0, senkou=78.0, sashi=72.0, oikomi=68.0,
            skills=["good_or_poor_zero_stam"],
            skill_desc="好調以下なら凡走するが、消費体力0＆調子は通常通り変動",
        ),
        Jockey(
            id="npc_inner_gate",
            name="篠原修",
            nige=90.0, senkou=90.0, sashi=72.0, oikomi=74.0,
            skills=["inner_gate_boost"],
            skill_desc="内枠（1〜4枠）のレースで能力アップ",
        ),
        Jockey(
            id="npc_longshot_15",
            name="小滝桔平",
            nige=76.0, senkou=70.0, sashi=70.0, oikomi=70.0,
            skills=["odds_15_boost"],
            skill_desc="単勝オッズ15倍以上で能力アップ",
        ),
        Jockey(
            id="npc_true_nige",
            name="田尾豊一",
            nige=92.0, senkou=88.0, sashi=65.0, oikomi=52.0,
            skills=["true_nige_boost"],
            skill_desc="大逃げ・逃げが得意脚質の馬で逃げ系を選択すると能力アップ",
        ),
    ]


def evaluate_jockey_for_race(
    jockey: Jockey,
    horse_style: str,
    horse_best_style: str,
    horse_condition: Condition,
    odds: float,
    gate_no: int,
    is_stakes: bool = False,
    weekly_rides: int = 1,
) -> RaceEffect:
    eff = RaceEffect(effective_condition=horse_condition)

    prof = jockey.get_proficiency(horse_style)
    eff.score_mult *= 1.0 + (prof - 70.0) * 0.0018

    skills = set(jockey.skills)

    if "stakes_boost" in skills and is_stakes:
        eff.score_mult *= 1.07
        eff.triggered_skills.append("重賞騎乗で能力アップ")

    if "stamina_175_cond_up" in skills:
        eff.stamina_mult *= 1.75
        eff.effective_condition = horse_condition.shifted(1)
        eff.triggered_skills.append("体力消費1.75倍・調子+1段階")

    if "weekly_rides_boost" in skills:
        rides_bonus = min(0.15, max(0, weekly_rides - 1) * 0.015)
        if rides_bonus > 0:
            eff.score_mult *= 1.0 + rides_bonus
            eff.triggered_skills.append(f"週{weekly_rides}鞍騎乗で能力アップ(+{rides_bonus*100:.1f}%)")

    if "inner_gate_boost" in skills and 1 <= gate_no <= 4:
        eff.score_mult *= 1.06
        eff.triggered_skills.append(f"内枠({gate_no}枠)で能力アップ")

        eval_odds = final_odds if final_odds is not None else odds
    if "odds_15_boost" in skills and eval_odds >= 15.0:
        eff.score_mult *= 1.08
        eff.triggered_skills.append(f"オッズ{eval_odds:.1f}倍(15倍以上)で能力アップ")


    if "true_nige_boost" in skills:
        if horse_best_style in ("大逃げ", "逃げ") and horse_style in ("大逃げ", "逃げ"):
            eff.score_mult *= 1.08
            eff.triggered_skills.append("逃げ適性馬×逃げ系選択で能力アップ")

    if "good_or_poor_zero_stam" in skills:
        if horse_condition.level < Condition.GOOD.level:
            eff.force_poor_run = True
            eff.stamina_mult = 0.0
            eff.allow_condition_change = True
            eff.score_mult *= 0.75
            eff.triggered_skills.append("好調未満のため凡走（消費体力0・調子変動あり）")
        else:
            eff.triggered_skills.append("好調以上のため通常出走")

    return eff
