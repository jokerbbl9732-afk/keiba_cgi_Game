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
        name="重賞ハンター",
        desc="重賞レースに騎乗すると能力アップ",
        is_plus=True,
    ),
    "weekly_rides_boost": SkillSpec(
        code="weekly_rides_boost",
        name="スーパータフネス",
        desc="その週（1週10R）に騎乗するレースが多いほど能力アップ",
        is_plus=True,
    ),
    "inner_gate_boost": SkillSpec(
        code="inner_gate_boost",
        name="インの魔術師",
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
        name="天才的ペースメイク",
        desc="大逃げ・逃げが得意脚質の馬で逃げ系を選択すると能力アップ",
        is_plus=True,
    ),
    "stamina_175_cond_up": SkillSpec(
        code="stamina_175_cond_up",
        name="兵庫の王",
        desc="消費体力1.75倍になるが、調子を一段階上げて出走",
        is_plus=False,
    ),
    "good_or_poor_zero_stam": SkillSpec(
        code="good_or_poor_zero_stam",
        name="馬は頑張ってるよ",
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
def _ensure_npc_skill_catalog() -> None:
    extra_specs = {
        "stamina_175_cond_up": ("体力消費1.75倍・調子+1段階", "体力消費1.75倍で調子一段階上昇", True),
        "inner_gate_boost": ("内枠好走", "内枠(1〜4枠)で能力アップ", True),
        "stakes_boost": ("重賞巧者", "重賞で能力アップ", True),
        "weekly_rides_boost": ("連闘・多鞍手腕", "その週の騎乗が多いほど能力アップ", True),
        "pop_top3_boost": ("人気に応える", "単勝オッズが3番人気以上の時能力アップ", True),
        "nige_oikomi_odds10_big_boost": ("穴の逃げ追込", "逃げ馬か追込馬に騎乗した時、その馬のオッズが10倍以上なら能力大アップ", True),
        "true_nige_boost": ("逃げの真髄", "逃げ馬に騎乗で能力アップ(得意脚質逃げ系のみ・決め打ちの逃げはNG)", True),
        "senko_sashi_odds10_big_boost": ("穴の先行差し", "先行馬か差し馬に騎乗した時、その馬のオッズが10倍以上なら能力大アップ", True),
        "dist_1600_plus_boost": ("マイル〜中長距離巧者", "1600m以上のレースの時、能力アップ", True),
        "true_oikomi_boost": ("追込の真髄", "追込馬に騎乗で能力アップ(得意脚質が追込のみ・決め打ちNG)", True),
        "pop_4th_or_lower_boost": ("伏兵の嗅覚", "単勝オッズが4番人気以下の時能力アップ", True),
        "odds_30_big_boost": ("嵐を呼ぶ男", "オッズが30倍以上の時、能力大アップ", True),
        "long_horse_short_debuff_cut": ("短縮カバー", "距離下限が1700〜の馬に騎乗時、適正-100m以下のレースでのデバフ軽減", True),
        "consecutive_rides_boost": ("継続騎乗の呼吸", "継続騎乗で能力アップ(MAX5回分)", True),
        "front_style_boost": ("前受け巧者", "逃げ、先行馬に騎乗時、能力アップ", True),
        "speed_85_boost": ("スピード馬御し", "騎乗馬のスピードが85以上で能力アップ", True),
        "good_or_poor_zero_stam": ("省エネ凡走", "好調以下で凡走するが、体力消耗が0になり、調子変動はそのまま行われる", False),
        "odds_15_boost": ("中穴一撃", "単勝オッズ15倍以上で能力アップ", True),
        "jockey_change_boost": ("乗り替わり勝負", "前走と違う騎手の時(乗り替わり)に能力アップ", True),
        "short_horse_long_debuff_cut": ("延長カバー", "距離上限が〜1500の馬に騎乗時、適正+100m以上のレースでのデバフ軽減", True),
        "lone_nige_boost": ("単騎一発", "逃げ馬が一頭のみの時、能力大アップ", True),
        "gate_1_2_boost": ("最内・2枠巧者", "1枠・2枠の時に能力アップ", True),
        "age_2_boost": ("2歳戦巧者", "2歳戦に騎乗で能力アップ", True),
        "dist_800_1500_boost": ("短距離巧者", "800〜1500までのレースに騎乗時、能力アップ", True),
        "back_style_boost": ("差し追込巧者", "差し、追込馬に騎乗の際、能力アップ", True),
        "shift_forward_chance": ("前目位置取り", "指示した脚質の一列前に位置取ることがある", True),
    }
    for code, (name, desc, is_plus) in extra_specs.items():
        if code not in SKILL_CATALOG:
            if "SkillSpec" in globals():
                try:
                    SKILL_CATALOG[code] = SkillSpec(code=code, name=name, desc=desc, is_plus=is_plus)
                except TypeError:
                    SKILL_CATALOG[code] = {"name": name, "desc": desc, "is_plus": is_plus}
            else:
                SKILL_CATALOG[code] = {"name": name, "desc": desc, "is_plus": is_plus}
import random
from typing import Any, List, Optional, Tuple

SIGNATURE_GACHA_COST = 100_000_000  # 1回1億円：固有スキルガチャ
TRAIT_GACHA_COST = 30_000_000      # 1回3,000万円：特殊能力ガチャ（自騎手限定）

# 3,000万円ガチャ・騎手作成時初期付与・消去対象の特殊能力定義
SPECIAL_TRAIT_SPECS: dict[str, tuple[str, str, bool]] = {
    "mare_plus": ("牝馬◯", "牝馬騎乗で能力アップ", True),
    "mare_minus": ("牝馬×", "牝馬騎乗で能力ダウン", False),
    "power_arm": ("剛腕", "逃げ、先行脚質で能力アップ", True),
    "windmill_whip": ("風車ムチ", "差し、追込脚質で能力アップ", True),
    "rating_plus": ("折り合い◯", "折り合いが上手く、最後の伸びが良くなりやすい", True),
    "rating_minus": ("折り合い×", "折り合いが苦手で、最後の伸びを欠くことがある", False),
    "low_power": ("パワー不足", "逃げ、先行脚質の時、能力ダウン", False),
    "missed_surge": ("差し損ね", "差し、追込脚質の時、能力ダウン", False),
    "open_race_plus": ("平場◯", "重賞以外で能力アップ", True),
    "sonoda_plus": ("園田◯", "園田が得意で能力アップ", True),
    "sonoda_minus": ("園田×", "園田が苦手で能力大ダウン", False),
    "himeji_plus": ("姫路◯", "姫路が得意で能力アップ", True),
    "himeji_minus": ("姫路×", "姫路が苦手で能力大ダウン", False),
    "age3_plus": ("3歳戦◯", "3歳戦で能力アップ", True),
    "age3_minus": ("3歳戦×", "3歳戦で能力ダウン", False),
    "older_plus": ("古馬戦◯", "4歳以上のレースで能力アップ", True),
    "older_minus": ("古馬戦×", "4歳以上のレースで能力ダウン", False),
    "gate_plus": ("ゲート◯", "好スタートを切りやすい", True),
    "gate_minus": ("ゲート×", "出遅れやすい", False),
    "outer_gate_plus": ("外枠◯", "5〜8枠の時に能力アップ", True),
    "outer_gate_minus": ("外枠×", "5〜8枠の時に能力ダウン", False),
}

OPPOSITE_TRAITS: dict[str, str] = {
    "mare_plus": "mare_minus",
    "mare_minus": "mare_plus",
    "rating_plus": "rating_minus",
    "rating_minus": "rating_plus",
    "sonoda_plus": "sonoda_minus",
    "sonoda_minus": "sonoda_plus",
    "himeji_plus": "himeji_minus",
    "himeji_minus": "himeji_plus",
    "age3_plus": "age3_minus",
    "age3_minus": "age3_plus",
    "older_plus": "older_minus",
    "older_minus": "older_plus",
    "gate_plus": "gate_minus",
    "gate_minus": "gate_plus",
    "outer_gate_plus": "outer_gate_minus",
    "outer_gate_minus": "outer_gate_plus",
}
def _sanitize_opposite_traits(skills: List[str]) -> List[str]:
    """反対特性（◯ と ×）が重複しないように整理する"""
    result: List[str] = []
    for code in skills:
        if code in result:
            continue
        opp = OPPOSITE_TRAITS.get(code)
        if opp and opp in result:
            # すでに反対側が入っている場合はスキップ（先に抽選された方を優先）
            continue
        result.append(code)
    return result


def _spec_fields(spec: Any) -> tuple[str, str, bool]:
    """SkillSpec または dict のどちらでも (name, desc, is_plus) を取り出す"""
    if isinstance(spec, dict):
        return str(spec.get("name", "")), str(spec.get("desc", "")), bool(spec.get("is_plus", True))
    return (
        str(getattr(spec, "name", "")),
        str(getattr(spec, "desc", "")),
        bool(getattr(spec, "is_plus", True)),
    )


def _ensure_special_trait_catalog() -> None:
    """特殊能力を SKILL_CATALOG に登録する"""
    if "SKILL_CATALOG" not in globals() or not isinstance(SKILL_CATALOG, dict):
        return
    for code, (name, desc, is_plus) in SPECIAL_TRAIT_SPECS.items():
        if code not in SKILL_CATALOG:
            if "SkillSpec" in globals():
                try:
                    SKILL_CATALOG[code] = SkillSpec(code=code, name=name, desc=desc, is_plus=is_plus)
                    continue
                except TypeError:
                    pass
            SKILL_CATALOG[code] = {"name": name, "desc": desc, "is_plus": is_plus}


def is_owned_jockey(owner: Any, jockey: Any) -> bool:
    """3,000万円特殊能力ガチャの対象となる「自分の騎手」かどうかを判定"""
    if not owner or not jockey:
        return False
    if getattr(jockey, "is_npc", False):
        return False
    custom_j = getattr(owner, "custom_jockey", None)
    if custom_j is jockey or getattr(custom_j, "id", None) == getattr(jockey, "id", None):
        return True
    j_owner_id = getattr(jockey, "owner_id", None)
    o_id = getattr(owner, "owner_id", None)
    return j_owner_id is not None and o_id is not None and j_owner_id == o_id


def roll_initial_special_traits(count: int = 2) -> List[str]:
    """騎手作成時に初期特殊能力（良性・マイナス）を付与する"""
    _ensure_special_trait_catalog()
    all_codes = list(SPECIAL_TRAIT_SPECS.keys())
    neg_codes = [c for c, (_, _, is_plus) in SPECIAL_TRAIT_SPECS.items() if not is_plus]
    pos_codes = [c for c, (_, _, is_plus) in SPECIAL_TRAIT_SPECS.items() if is_plus]

    picked: List[str] = []
    if count >= 2 and neg_codes and random.random() < 0.75:
        picked.append(random.choice(neg_codes))

    pool = [c for c in (pos_codes + neg_codes) if c not in picked]
    random.shuffle(pool)
    while len(picked) < count and pool:
        code = pool.pop()
        opp = OPPOSITE_TRAITS.get(code)
        if opp and opp in picked:
            continue
        picked.append(code)
    return picked[:count] if all_codes else []


def roll_signature_skill_gacha(jockey: Any) -> Tuple[Optional[str], str]:
    """1回1億円：NPC騎手由来の固有スキルガチャ"""
    if "_ensure_npc_skill_catalog" in globals() and callable(_ensure_npc_skill_catalog):
        _ensure_npc_skill_catalog()

    catalog = globals().get("SKILL_CATALOG", {})
    npc_codes = list(globals().get("extra_specs", {}).keys())
    if not npc_codes and isinstance(catalog, dict):
        npc_codes = [
            code for code, spec in catalog.items()
            if code not in SPECIAL_TRAIT_SPECS and _spec_fields(spec)[2]
        ]

    current_skills = list(getattr(jockey, "skills", []) or [])
    candidates = [c for c in npc_codes if c in catalog and c not in current_skills]
    if not candidates:
        return None, f"{jockey.name} は獲得可能な固有スキルをすでにすべて習得済みです。"

    picked_code = random.choice(candidates)
    current_skills.append(picked_code)
    jockey.skills = current_skills
    setattr(jockey, "signature_skill", picked_code)

    if "refresh_jockey_skill_desc" in globals() and callable(refresh_jockey_skill_desc):
        refresh_jockey_skill_desc(jockey)

    name, desc, _ = _spec_fields(catalog[picked_code])
    return picked_code, f"【固有スキルガチャ（1億円）】{jockey.name} が「{name}」を習得！（{desc}）"


def roll_special_trait_gacha(jockey: Any) -> Tuple[Optional[str], str]:
    """1回3,000万円（自騎手限定）：特殊能力の付与・反対能力の克服・マイナス消去"""
    _ensure_special_trait_catalog()
    catalog = globals().get("SKILL_CATALOG", {})
    current_skills = list(getattr(jockey, "skills", []) or [])

    # マイナス能力を持っている場合、一定確率で消去（＋良性能力へ入れ替え）
    held_neg = [
        c for c in current_skills
        if c in SPECIAL_TRAIT_SPECS and not SPECIAL_TRAIT_SPECS[c][2]
    ]
    if held_neg and random.random() < 0.55:
        removed_code = random.choice(held_neg)
        current_skills.remove(removed_code)
        rem_name, _, _ = _spec_fields(catalog.get(removed_code, SPECIAL_TRAIT_SPECS[removed_code]))

        pos_candidates = [
            c for c, (_, _, is_plus) in SPECIAL_TRAIT_SPECS.items()
            if is_plus and c not in current_skills
        ]
        if pos_candidates and random.random() < 0.65:
            added_code = random.choice(pos_candidates)
            current_skills.append(added_code)
            jockey.skills = current_skills
            if "refresh_jockey_skill_desc" in globals() and callable(refresh_jockey_skill_desc):
                refresh_jockey_skill_desc(jockey)
            add_name, add_desc, _ = _spec_fields(catalog.get(added_code, SPECIAL_TRAIT_SPECS[added_code]))
            return (
                added_code,
                f"【特殊能力ガチャ（3,000万円）】{jockey.name} の「{rem_name}」を消去し、「{add_name}」を習得！（{add_desc}）",
            )

        jockey.skills = current_skills
        if "refresh_jockey_skill_desc" in globals() and callable(refresh_jockey_skill_desc):
            refresh_jockey_skill_desc(jockey)
        return removed_code, f"【特殊能力ガチャ（3,000万円）】{jockey.name} のマイナス能力「{rem_name}」を消去しました！"

    # 通常抽選
    candidates = [c for c in SPECIAL_TRAIT_SPECS.keys() if c not in current_skills]
    if not candidates:
        return None, f"{jockey.name} は獲得可能な特殊能力をすでにすべて習得済みです。"

    picked_code = random.choice(candidates)
    opp_code = OPPOSITE_TRAITS.get(picked_code)
    if opp_code and opp_code in current_skills:
        current_skills.remove(opp_code)
        current_skills.append(picked_code)
        jockey.skills = current_skills
        if "refresh_jockey_skill_desc" in globals() and callable(refresh_jockey_skill_desc):
            refresh_jockey_skill_desc(jockey)
        old_name, _, _ = _spec_fields(catalog.get(opp_code, SPECIAL_TRAIT_SPECS[opp_code]))
        new_name, new_desc, _ = _spec_fields(catalog.get(picked_code, SPECIAL_TRAIT_SPECS[picked_code]))
        return (
            picked_code,
            f"【特殊能力ガチャ（3,000万円）】{jockey.name} の「{old_name}」が「{new_name}」に変化！（{new_desc}）",
        )

    current_skills.append(picked_code)
    jockey.skills = current_skills
    if "refresh_jockey_skill_desc" in globals() and callable(refresh_jockey_skill_desc):
        refresh_jockey_skill_desc(jockey)
    name, desc, is_plus = _spec_fields(catalog.get(picked_code, SPECIAL_TRAIT_SPECS[picked_code]))
    kind = "特殊能力" if is_plus else "マイナス能力"
    return picked_code, f"【特殊能力ガチャ（3,000万円）】{jockey.name} に{kind}「{name}」が付きました！（{desc}）"


def clear_negative_trait_in_training(jockey: Any, chance: float = 0.5) -> Optional[str]:
    """訓練時にマイナス特殊能力を消去する処理"""
    if not jockey:
        return None
    _ensure_special_trait_catalog()
    catalog = globals().get("SKILL_CATALOG", {})
    current_skills = list(getattr(jockey, "skills", []) or [])
    held_neg = [
        c for c in current_skills
        if c in SPECIAL_TRAIT_SPECS and not SPECIAL_TRAIT_SPECS[c][2]
    ]
    if not held_neg:
        return None
    if random.random() < chance:
        removed_code = random.choice(held_neg)
        current_skills.remove(removed_code)
        jockey.skills = current_skills
        if "refresh_jockey_skill_desc" in globals() and callable(refresh_jockey_skill_desc):
            refresh_jockey_skill_desc(jockey)
        rem_name, _, _ = _spec_fields(catalog.get(removed_code, SPECIAL_TRAIT_SPECS[removed_code]))
        return f"訓練の成果で {jockey.name} のマイナス能力「{rem_name}」が消えました！"
    return None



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
    score_mult: float = 1.0
    stamina_mult: float = 1.0
    effective_condition: Optional[Condition] = None
    force_poor_run: bool = False
    allow_condition_change: bool = False
    dist_debuff_mult: float = 1.0
    effective_style: Optional[str] = None
    triggered_skills: List[str] = field(default_factory=list)

from typing import Any, Dict, Optional


def _get_attr_or_key(obj: Any, *names: str, default: Any = None) -> Any:
    if obj is None:
        return default
    for name in names:
        if isinstance(obj, dict) and name in obj and obj[name] is not None:
            return obj[name]
        val = getattr(obj, name, None)
        if val is not None:
            return val
    return default


def _is_mare(horse: Any) -> bool:
    sex = str(_get_attr_or_key(horse, "sex", "gender", default="")).strip().lower()
    return any(k in sex for k in ("牝", "メス", "めす", "mare", "fill", "female", "f"))


def _style_group(style_text: str) -> str:
    """脚質・作戦文字列を 'front'（逃げ・先行）か 'back'（差し・追込）に分類"""
    s = (style_text or "").strip()
    if any(k in s for k in ("追込", "追")):
        return "back"
    if any(k in s for k in ("差し", "差", "まく", "まくり")):
        return "back"
    if any(k in s for k in ("逃げ", "逃", "大逃")):
        return "front"
    if any(k in s for k in ("先行", "先", "好位", "前")):
        return "front"
    return "other"


def _is_flat_race(race: Any) -> bool:
    """平場（重賞以外）かどうかを判定"""
    is_stakes = _get_attr_or_key(race, "is_stakes", "is_graded", "is_重賞", default=None)
    if is_stakes is not None:
        return not bool(is_stakes)
    grade = str(_get_attr_or_key(race, "grade", "race_grade", "category", "race_type", default="")).upper()
    if any(g in grade for g in ("G1", "G2", "G3", "Jpn1", "Jpn2", "Jpn3", "重賞", "S1", "S2", "S3")):
        return False
    title = str(_get_attr_or_key(race, "name", "title", "race_name", default=""))
    return not any(w in title for w in ("重賞", "記念", "大賞", "杯", "ステークス", "S"))


def apply_special_traits_to_race_effect(
    effect: Any,
    jockey: Any,
    horse: Any,
    race: Any = None,
    chosen_style: str = "",
    gate_no: Optional[int] = None,
) -> Any:
    """騎手の特殊能力を RaceEffect（または辞書）に反映する"""
    skills = list(_get_attr_or_key(jockey, "skills", default=[]) or [])
    if not skills:
        return effect

    style_str = (
        chosen_style
        or _get_attr_or_key(horse, "chosen_style", "running_style", "style", default="")
    )
    style_grp = _style_group(style_str)

    is_mare = _is_mare(horse)
    age = _get_attr_or_key(horse, "age", default=None)
    try:
        age_int = int(age) if age is not None else None
    except (TypeError, ValueError):
        age_int = None

    course_str = str(
        _get_attr_or_key(race, "course", "venue", "track", "course_name", "name", default="")
        or _get_attr_or_key(horse, "course", "venue", default="")
    )
    gate_val = gate_no if gate_no is not None else _get_attr_or_key(horse, "gate", "post", "frame", "wakuban", default=None)
    try:
        gate_int = int(gate_val) if gate_val is not None else None
    except (TypeError, ValueError):
        gate_int = None

    def _add_score(mult: float, label: str) -> None:
        if isinstance(effect, dict):
            effect["score_mult"] = float(effect.get("score_mult", 1.0)) * mult
            effect.setdefault("triggered_skills", []).append(label)
        else:
            effect.score_mult = float(getattr(effect, "score_mult", 1.0)) * mult
            if hasattr(effect, "triggered_skills") and isinstance(effect.triggered_skills, list):
                effect.triggered_skills.append(label)

    def _add_stamina(mult: float, label: str) -> None:
        if isinstance(effect, dict):
            effect["stamina_mult"] = float(effect.get("stamina_mult", 1.0)) * mult
            effect.setdefault("triggered_skills", []).append(label)
        else:
            effect.stamina_mult = float(getattr(effect, "stamina_mult", 1.0)) * mult
            if hasattr(effect, "triggered_skills") and isinstance(effect.triggered_skills, list):
                effect.triggered_skills.append(label)

    def _set_poor_run(label: str) -> None:
        if isinstance(effect, dict):
            effect["force_poor_run"] = True
            effect.setdefault("triggered_skills", []).append(label)
        else:
            setattr(effect, "force_poor_run", True)
            if hasattr(effect, "triggered_skills") and isinstance(effect.triggered_skills, list):
                effect.triggered_skills.append(label)

    # 1. 牝馬◯ / ×
    if "mare_plus" in skills and is_mare:
        _add_score(1.08, "牝馬◯")
    if "mare_minus" in skills and is_mare:
        _add_score(0.92, "牝馬×")

    # 2. 剛腕（逃げ・先行でアップ）/ パワー不足（逃げ・先行でダウン）
    if "power_arm" in skills and style_grp == "front":
        _add_score(1.07, "剛腕")
    if "low_power" in skills and style_grp == "front":
        _add_score(0.90, "パワー不足")

    # 3. 風車ムチ（差し・追込でアップ）/ 差し損ね（差し・追込でダウン）
    if "windmill_whip" in skills and style_grp == "back":
        _add_score(1.07, "風車ムチ")
    if "missed_surge" in skills and style_grp == "back":
        _add_score(0.90, "差し損ね")

    # 4. 折り合い◯ / ×
    if "rating_plus" in skills:
        _add_score(1.05, "折り合い◯")
        _add_stamina(0.93, "折り合い◯(省エネ)")
    if "rating_minus" in skills:
        _add_score(0.96, "折り合い×")
        _add_stamina(1.15, "折り合い×(力み)")

    # 5. 平場◯
    if "open_race_plus" in skills and race is not None and _is_flat_race(race):
        _add_score(1.03, "平場◯")

    # 6. 園田◯ / ×、姫路◯ / ×
    if "sonoda_plus" in skills and "園田" in course_str:
        _add_score(1.05, "園田◯")
    if "sonoda_minus" in skills and "園田" in course_str:
        _add_score(0.85, "園田×")
    if "himeji_plus" in skills and "姫路" in course_str:
        _add_score(1.05, "姫路◯")
    if "himeji_minus" in skills and "姫路" in course_str:
        _add_score(0.85, "姫路×")

    # 7. 3歳戦◯ / ×、古馬戦◯ / ×（4歳以上）
    if age_int is not None:
        if "age3_plus" in skills and age_int == 3:
            _add_score(1.04, "3歳戦◯")
        if "age3_minus" in skills and age_int == 3:
            _add_score(0.96, "3歳戦×")
        if "older_plus" in skills and age_int >= 4:
            _add_score(1.04, "古馬戦◯")
        if "older_minus" in skills and age_int >= 4:
            _add_score(0.96, "古馬戦×")

    # 8. ゲート◯ / ×
    if "gate_plus" in skills:
        _add_score(1.02, "ゲート◯")
    if "gate_minus" in skills:
        _add_score(0.97, "ゲート×")
        if gate_int is not None and gate_int >= 6 and age_int == 3:
            _set_poor_run("ゲート×(出遅れ)")

    # 9. 外枠◯ / ×（5〜8枠）
    if gate_int is not None and 5 <= gate_int <= 8:
        if "outer_gate_plus" in skills:
            _add_score(1.04, "外枠◯")
        if "outer_gate_minus" in skills:
            _add_score(0.96, "外枠×")

    return effect


def _shift_style_forward(style: str) -> str:
    order = ["追込", "差し", "先行", "逃げ"]
    mapping = {
        "直勝負": "追込",
        "追込": "差し",
        "まくり": "差し",
        "差し": "先行",
        "中団": "先行",
        "好位": "先行",
        "先行": "逃げ",
        "逃先行": "逃げ",
    }
    if style in mapping:
        return mapping[style]
    if style in order:
        idx = order.index(style)
        return order[min(len(order) - 1, idx + 1)]
    return style


def create_npc_jockeys() -> List[Jockey]:
    jockeys=[
        Jockey(
            id="npc_koshimura",
            name="越村友洋",
            nige=74.0, senkou=83.0, sashi=94.0, oikomi=93.0,
            skills=["stamina_175_cond_up"],
            
        ),
        Jockey(
            id="npc_shinohara",
            name="篠原修",
            nige=90.0, senkou=90.0, sashi=75.0, oikomi=72.0,
            skills=["inner_gate_boost"],
            
        ),
        Jockey(
            id="npc_omaki",
            name="尾牧太志",
            nige=82.0, senkou=95.0, sashi=94.0, oikomi=79.0,
            skills=["stakes_boost"],
            
        ),
        Jockey(
            id="npc_hirase",
            name="平瀬亘",
            nige=78.0, senkou=82.0, sashi=80.0, oikomi=81.0,
            skills=["weekly_rides_boost"],
            
        ),
        Jockey(
            id="npc_sakano",
            name="坂野久",
            nige=73.0, senkou=64.0, sashi=61.0, oikomi=62.0,
            skills=["pop_top3_boost"],
            
        ),
        Jockey(
            id="npc_toyama",
            name="遠山信吾",
            nige=82.0, senkou=67.0, sashi=71.0, oikomi=83.0,
            skills=["nige_oikomi_odds10_big_boost"],
            
        ),
        Jockey(
            id="npc_tao",
            name="田尾豊一",
            nige=92.0, senkou=88.0, sashi=65.0, oikomi=60.0,
            skills=["true_nige_boost"],
            
        ),
        Jockey(
            id="npc_takai",
            name="高井永教",
            nige=77.0, senkou=80.0, sashi=80.0, oikomi=78.0,
            skills=["senko_sashi_odds10_big_boost"],
            
        ),
        Jockey(
            id="npc_matsumoto",
            name="松本大紀",
            nige=76.0, senkou=73.0, sashi=72.0, oikomi=71.0,
            skills=["dist_1600_plus_boost"],
            
        ),
        Jockey(
            id="npc_yamaki",
            name="山木沙毅人",
            nige=64.0, senkou=68.0, sashi=82.0, oikomi=91.0,
            skills=["true_oikomi_boost"],
            
        ),
        Jockey(
            id="npc_kinjo",
            name="金城大誠",
            nige=68.0, senkou=79.0, sashi=78.0, oikomi=80.0,
            skills=["pop_4th_or_lower_boost"],
            
        ),
        Jockey(
            id="npc_sakahata",
            name="坂畑正一",
            nige=65.0, senkou=70.0, sashi=71.0, oikomi=70.0,
            skills=["odds_30_big_boost"],
            
        ),
        Jockey(
            id="npc_sakamura",
            name="酒村達矢",
            nige=73.0, senkou=72.0, sashi=67.0, oikomi=69.0,
            skills=["long_horse_short_debuff_cut"],
            
        ),
        Jockey(
            id="npc_takada",
            name="高田智宏",
            nige=76.0, senkou=81.0, sashi=80.0, oikomi=74.0,
            skills=["consecutive_rides_boost"],
            
        ),
        Jockey(
            id="npc_shinogami",
            name="篠上貫汰",
            nige=76.0, senkou=70.0, sashi=69.0, oikomi=68.0,
            skills=["front_style_boost"],
            
        ),
        Jockey(
            id="npc_sawahara",
            name="沢原陽一",
            nige=71.0, senkou=70.0, sashi=60.0, oikomi=60.0,
            skills=["speed_85_boost"],
            
        ),
        Jockey(
            id="npc_kotaki_r",
            name="小滝龍平",
            nige=75.0, senkou=78.0, sashi=73.0, oikomi=79.0,
            skills=["good_or_poor_zero_stam"],
            
        ),
        Jockey(
            id="npc_kotaki_k",
            name="小滝桔平",
            nige=76.0, senkou=75.0, sashi=70.0, oikomi=68.0,
            skills=["odds_15_boost"],
            
        ),
        Jockey(
            id="npc_sasai",
            name="佐々井佳麗",
            nige=81.0, senkou=80.0, sashi=68.0, oikomi=67.0,
            skills=["jockey_change_boost"],
            
        ),
        Jockey(
            id="npc_kugiura",
            name="釘浦蓮太",
            nige=79.0, senkou=75.0, sashi=76.0, oikomi=71.0,
            skills=["short_horse_long_debuff_cut"],
            
        ),
        Jockey(
            id="npc_shikatsu",
            name="四方津美奈",
            nige=90.0, senkou=65.0, sashi=60.0, oikomi=50.0,
            skills=["lone_nige_boost"],
            
        ),
        Jockey(
            id="npc_nagato",
            name="長門侑久",
            nige=74.0, senkou=77.0, sashi=72.0, oikomi=61.0,
            skills=["gate_1_2_boost"],
            
        ),
        Jockey(
            id="npc_sasase",
            name="笹瀬克之",
            nige=70.0, senkou=71.0, sashi=66.0, oikomi=61.0,
            skills=["age_2_boost"],
            
        ),
        Jockey(
            id="npc_nishikata",
            name="西方翔太",
            nige=72.0, senkou=68.0, sashi=62.0, oikomi=61.0,
            skills=["dist_800_1500_boost"],
            
        ),
        Jockey(
            id="npc_yamakitani",
            name="山木谷大三",
            nige=71.0, senkou=70.0, sashi=72.0, oikomi=74.0,
            skills=["back_style_boost"],
            
        ),
        Jockey(
            id="npc_sakahashi",
            name="坂橋亮佑",
            nige=65.0, senkou=55.0, sashi=52.0, oikomi=51.0,
            skills=["shift_forward_chance"],
            
        ),
        Jockey(
            id="npc_kambe",
            name="神部風磨",
            nige=57.0, senkou=65.0, sashi=51.0, oikomi=50.0,
            skills=["shift_forward_chance"],
            
        ),
    ]
    _ensure_npc_skill_catalog()
    for j in jockeys:
        refresh_jockey_skill_desc(j)
    return jockeys



def evaluate_jockey_for_race(
    jockey: Jockey,
    horse_style: str,
    horse_best_style: str,
    horse_condition: Condition,
    odds: float = 0.0,
    gate_no: int = 1,
    is_stakes: bool = False,
    weekly_rides: int = 1,
    distance: int = 1600,
    distance_min: int = 1200,
    distance_max: int = 2000,
    horse_speed: float = 0.0,
    is_age_2_race: bool = False,
    consecutive_rides: int = 0,
    is_jockey_change: bool = False,
    is_lone_nige: bool = False,
) -> RaceEffect:
    eff = RaceEffect(effective_condition=horse_condition, effective_style=horse_style)
    skills = set(jockey.skills)

    # 脚質一列前位置取り判定（先に確定させてから脚質適性・スキルを評価）
    active_style = horse_style
    if "shift_forward_chance" in skills and random.random() < 0.45:
        shifted = _shift_style_forward(horse_style)
        if shifted != horse_style:
            active_style = shifted
            eff.effective_style = shifted
            eff.triggered_skills.append(f"位置取り前進({horse_style}→{shifted})")

    prof = jockey.get_proficiency(active_style)
    eff.score_mult *= 1.0 + (prof - 70.0) * 0.0018

    nige_group = {"大逃げ", "逃げ"}
    senko_group = {"逃先行", "先行", "好位"}
    sashi_group = {"中団", "差し", "まくり"}
    oikomi_group = {"追込", "直勝負"}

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

    if "gate_1_2_boost" in skills and 1 <= gate_no <= 2:
        eff.score_mult *= 1.09
        eff.triggered_skills.append(f"好枠({gate_no}枠)で能力アップ")

    if "true_nige_boost" in skills:
        if horse_best_style in nige_group and active_style in nige_group:
            eff.score_mult *= 1.08
            eff.triggered_skills.append("逃げ適性馬×逃げ系選択で能力アップ")

    if "true_oikomi_boost" in skills:
        if horse_best_style in oikomi_group and active_style in oikomi_group:
            eff.score_mult *= 1.08
            eff.triggered_skills.append("追込適性馬×追込系選択で能力アップ")

    if "front_style_boost" in skills and active_style in (nige_group | senko_group):
        eff.score_mult *= 1.06
        eff.triggered_skills.append("逃げ・先行騎乗で能力アップ")

    if "back_style_boost" in skills and active_style in (sashi_group | oikomi_group):
        eff.score_mult *= 1.06
        eff.triggered_skills.append("差し・追込騎乗で能力アップ")

    if "lone_nige_boost" in skills and is_lone_nige and active_style in nige_group:
        eff.score_mult *= 1.13
        eff.triggered_skills.append("単騎逃げで能力大アップ")

    if "dist_1600_plus_boost" in skills and distance >= 1600:
        eff.score_mult *= 1.06
        eff.triggered_skills.append(f"{distance}m(1600m以上)で能力アップ")

    if "dist_800_1500_boost" in skills and 800 <= distance <= 1500:
        eff.score_mult *= 1.06
        eff.triggered_skills.append(f"{distance}m(800〜1500m)で能力アップ")

    if "long_horse_short_debuff_cut" in skills and distance_min >= 1700 and distance <= distance_min - 100:
        eff.dist_debuff_mult *= 0.5
        eff.triggered_skills.append("距離短縮デバフ軽減")

    if "short_horse_long_debuff_cut" in skills and distance_max <= 1500 and distance >= distance_max + 100:
        eff.dist_debuff_mult *= 0.5
        eff.triggered_skills.append("距離延長デバフ軽減")

    if "consecutive_rides_boost" in skills and consecutive_rides >= 1:
        capped = min(5, consecutive_rides)
        eff.score_mult *= 1.0 + capped * 0.025
        eff.triggered_skills.append(f"継続騎乗({capped}回目)で能力アップ")

    if "jockey_change_boost" in skills and is_jockey_change:
        eff.score_mult *= 1.07
        eff.triggered_skills.append("乗り替わりで能力アップ")

    if "speed_85_boost" in skills and horse_speed >= 85.0:
        eff.score_mult *= 1.06
        eff.triggered_skills.append("スピード85以上で能力アップ")

    if "age_2_boost" in skills and is_age_2_race:
        eff.score_mult *= 1.08
        eff.triggered_skills.append("2歳戦騎乗で能力アップ")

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

