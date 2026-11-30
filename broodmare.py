from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import random
from typing import Dict, List, Optional, Tuple


class DistanceCategory(str, Enum):
    """生産・繁殖用の距離カテゴリ区分（800〜2400m対応）"""
    SHORT = "短距離(〜1200m)"
    SHORT_MID = "短中距離(1200〜1550m)"
    MID = "中距離(1550〜1900m)"
    MID_LONG = "中長距離(1900〜2150m)"
    LONG = "長距離(2150m〜)"

    @property
    def center_distance(self) -> int:
        mapping = {
            DistanceCategory.SHORT: 1000,
            DistanceCategory.SHORT_MID: 1400,
            DistanceCategory.MID: 1700,
            DistanceCategory.MID_LONG: 2000,
            DistanceCategory.LONG: 2300,
        }
        return mapping[self]

    @property
    def default_range(self) -> Tuple[int, int]:
        mapping = {
            DistanceCategory.SHORT: (800, 1250),
            DistanceCategory.SHORT_MID: (1150, 1600),
            DistanceCategory.MID: (1400, 1900),
            DistanceCategory.MID_LONG: (1700, 2200),
            DistanceCategory.LONG: (1900, 2400),
        }
        return mapping[self]


class GeneRank(str, Enum):
    """遺伝ランク（SS / S / A / B / C / D / E）"""
    SS = "SS"
    S = "S"
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"

    @property
    def variance_scale(self) -> float:
        """能力の振れ幅係数"""
        scale_map = {
            GeneRank.SS: 1.45,
            GeneRank.S: 1.30,
            GeneRank.A: 1.15,
            GeneRank.B: 1.00,
            GeneRank.C: 0.90,
            GeneRank.D: 0.80,
            GeneRank.E: 0.70,
        }
        return scale_map[self]

    @property
    def bonus_offset(self) -> float:
        """基礎能力への補正値"""
        offset_map = {
            GeneRank.SS: 4.5,
            GeneRank.S: 2.5,
            GeneRank.A: 1.0,
            GeneRank.B: 0.0,
            GeneRank.C: -1.0,
            GeneRank.D: -2.5,
            GeneRank.E: -4.5,
        }
        return offset_map[self]


class GrowthType(str, Enum):
    """成長型（早熟・普通・晩成・超晩成）"""
    EARLY = "早熟"
    NORMAL = "普通"
    LATE = "晩成"
    SUPER_LATE = "超晩成"

    @property
    def peak_age(self) -> int:
        return {
            GrowthType.EARLY: 3,
            GrowthType.NORMAL: 4,
            GrowthType.LATE: 6,
            GrowthType.SUPER_LATE: 7,
        }[self]


@dataclass
class Broodmare:
    """繁殖牝馬データ"""
    id: str
    name: str
    bloodline: str
    distance_cat: DistanceCategory
    base_speed: float
    base_sustain: float
    base_burst: float
    best_style: str = "先行"
    gene_rank: GeneRank = GeneRank.B
    owner_id: Optional[int] = None
    wins: int = 0
    stakes_wins: int = 0
    price: int = 30_000_000


@dataclass
class Foal:
    """生産された仔馬データ"""
    name: str
    sex: str
    age: int
    sire_id: str
    sire_name: str
    dam_id: str
    dam_name: str
    bloodline: str
    gene_rank: GeneRank
    growth_type: GrowthType
    best_style: str
    distance_apt: int
    distance_min: int
    distance_max: int
    speed: float
    sustain: float
    burst: float
    max_stamina_hp: float


def can_enter_broodmare(total_wins: int) -> bool:
    """牝馬の繁殖牝馬入り条件：通算1勝以上"""
    return total_wins >= 1


def retire_mare_to_broodmare(
    horse_id: str,
    horse_name: str,
    horse_sex: str,
    total_wins: int,
    stakes_wins: int,
    speed: float,
    sustain: float,
    burst: float,
    best_style: str,
    distance_apt: int,
    bloodline: str = "A系",
    owner_id: Optional[int] = None,
    gene_rank: GeneRank = GeneRank.B,
) -> Optional[Broodmare]:
    """引退した牝馬が通算1勝以上なら繁殖牝馬へ転身させる"""
    if horse_sex != "牝" or not can_enter_broodmare(total_wins):
        return None

    if distance_apt <= 1200:
        dist_cat = DistanceCategory.SHORT
    elif distance_apt <= 1550:
        dist_cat = DistanceCategory.SHORT_MID
    elif distance_apt <= 1900:
        dist_cat = DistanceCategory.MID
    elif distance_apt <= 2150:
        dist_cat = DistanceCategory.MID_LONG
    else:
        dist_cat = DistanceCategory.LONG

    return Broodmare(
        id=f"bm_{horse_id}",
        name=horse_name,
        bloodline=bloodline,
        distance_cat=dist_cat,
        base_speed=round(speed, 1),
        base_sustain=round(sustain, 1),
        base_burst=round(burst, 1),
        best_style=best_style,
        gene_rank=gene_rank,
        owner_id=owner_id,
        wins=total_wins,
        stakes_wins=stakes_wins,
        price=0,
    )


def create_starter_broodmares() -> List[Broodmare]:
    """初期資金1億円から3,000万円で購入できるスターター繁殖牝馬一覧"""
    return [
        Broodmare(
            id="bm_starter_1",
            name="サニーブロッサム",
            bloodline="A系",
            distance_cat=DistanceCategory.MID,
            base_speed=72.0,
            base_sustain=70.0,
            base_burst=69.0,
            best_style="先行",
            gene_rank=GeneRank.B,
            price=30_000_000,
        ),
        Broodmare(
            id="bm_starter_2",
            name="メイプルランナー",
            bloodline="B系",
            distance_cat=DistanceCategory.SHORT_MID,
            base_speed=74.0,
            base_sustain=68.0,
            base_burst=71.0,
            best_style="差し",
            gene_rank=GeneRank.B,
            price=30_000_000,
        ),
        Broodmare(
            id="bm_starter_3",
            name="ノームステイヤー",
            bloodline="C系",
            distance_cat=DistanceCategory.MID_LONG,
            base_speed=69.0,
            base_sustain=75.0,
            base_burst=70.0,
            best_style="好位",
            gene_rank=GeneRank.B,
            price=30_000_000,
        ),
    ]


def select_initial_setup(
    chosen_broodmare: Optional[Broodmare],
    initial_funds: int = 100_000_000,
) -> Tuple[int, Optional[Broodmare]]:
    """初期資金1億円から繁殖牝馬（3,000万円）を購入した場合の残高と繁殖牝馬を返す"""
    if chosen_broodmare is None:
        return initial_funds, None

    cost = chosen_broodmare.price
    if initial_funds < cost:
        raise ValueError("初期資金が不足しています。")

    owned = Broodmare(
        id=chosen_broodmare.id,
        name=chosen_broodmare.name,
        bloodline=chosen_broodmare.bloodline,
        distance_cat=chosen_broodmare.distance_cat,
        base_speed=chosen_broodmare.base_speed,
        base_sustain=chosen_broodmare.base_sustain,
        base_burst=chosen_broodmare.base_burst,
        best_style=chosen_broodmare.best_style,
        gene_rank=chosen_broodmare.gene_rank,
        owner_id=1,
        wins=chosen_broodmare.wins,
        stakes_wins=chosen_broodmare.stakes_wins,
        price=cost,
    )
    return initial_funds - cost, owned


def change_gene_rank(
    current_funds: int,
    cost: int = 5_000_000,
    target_rank: Optional[GeneRank] = None,
) -> Tuple[int, GeneRank]:
    """資金を消費して遺伝ランクを変更する（指定なしならランダム）"""
    if current_funds < cost:
        raise ValueError("遺伝ランク変更に必要な資金が不足しています。")

    if target_rank is not None:
        new_rank = target_rank
    else:
        pool = list(GeneRank)
        weights = [4, 8, 16, 28, 22, 14, 8]
        new_rank = random.choices(pool, weights=weights, k=1)[0]

    return current_funds - cost, new_rank


def _blend_stat(
    dam_val: float,
    sire_val: float,
    gene_rank: GeneRank,
    sire_stakes_wins: int = 0,
) -> float:
    """父母の能力・遺伝ランク・種牡馬の重賞実績を反映して仔馬の能力を算出"""
    avg = (dam_val + sire_val) / 2.0
    stakes_bonus = min(4.0, sire_stakes_wins * 0.4)
    spread = 6.5 * gene_rank.variance_scale
    raw = avg + gene_rank.bonus_offset + stakes_bonus + random.uniform(-spread, spread)
    return round(max(45.0, min(99.0, raw)), 1)


def _choose_growth_type(dam_bloodline: str, sire_bloodline: str) -> GrowthType:
    """血統の組み合わせに応じて成長型を決定"""
    pair = {dam_bloodline, sire_bloodline}
    if "C系" in pair and random.random() < 0.45:
        return random.choice([GrowthType.LATE, GrowthType.SUPER_LATE])
    if "B系" in pair and random.random() < 0.40:
        return random.choice([GrowthType.EARLY, GrowthType.NORMAL])
    return random.choices(
        [GrowthType.EARLY, GrowthType.NORMAL, GrowthType.LATE, GrowthType.SUPER_LATE],
        weights=[22, 38, 26, 14],
        k=1,
    )[0]


def breed_foal(
    dam: Broodmare,
    sire_id: str,
    sire_name: str,
    sire_bloodline: str,
    sire_speed: float,
    sire_sustain: float,
    sire_burst: float,
    sire_distance_cat: DistanceCategory,
    sire_stakes_wins: int = 0,
    foal_name: str = "名無しの仔馬",
    gene_rank: Optional[GeneRank] = None,
) -> Foal:
    """繁殖牝馬と種牡馬から仔馬（距離適性レンジ・個体別最大体力・血統情報付き）を生産"""
    rank = gene_rank if gene_rank is not None else dam.gene_rank
    sex = random.choice(["牡", "牝"])
    age = 2
    growth_type = _choose_growth_type(dam.bloodline, sire_bloodline)

    speed = _blend_stat(dam.base_speed, sire_speed, rank, sire_stakes_wins)
    sustain = _blend_stat(dam.base_sustain, sire_sustain, rank, sire_stakes_wins)
    burst = _blend_stat(dam.base_burst, sire_burst, rank, sire_stakes_wins)

    # 中心距離と適性幅（distance_min 〜 distance_max）を算出
    dam_center = dam.distance_cat.center_distance
    sire_center = sire_distance_cat.center_distance
    center_dist = int(round((dam_center + sire_center) / 2.0 / 100.0) * 100)
    center_dist = max(900, min(2300, center_dist))

    half_span = random.choice([200, 250, 300])
    distance_min = max(800, center_dist - half_span)
    distance_max = min(2400, center_dist + half_span)
    distance_apt = int(round((distance_min + distance_max) / 2.0 / 10.0) * 10)

    # 個体ごとにバラつく最大体力（父母の持続力＋遺伝ランク＋個体差で 85.0〜135.0）
    base_hp = 92.0 + (sustain - 65.0) * 0.65 + random.uniform(-10.0, 14.0)
    if rank in (GeneRank.SS, GeneRank.S):
        base_hp += random.uniform(3.0, 7.0)
    max_stamina_hp = round(max(85.0, min(135.0, base_hp)), 1)

    style_pool: Dict[str, List[str]] = {
        "短距離(〜1200m)": ["大逃げ", "逃げ", "逃先行", "先行"],
        "短中距離(1200〜1550m)": ["逃先行", "先行", "好位", "差し", "まくり"],
        "中距離(1550〜1900m)": ["先行", "好位", "中団", "差し", "まくり"],
        "中長距離(1900〜2150m)": ["好位", "中団", "差し", "直勝負"],
        "長距離(2150m〜)": ["中団", "差し", "直勝負"],
    }
    candidates = style_pool.get(dam.distance_cat.value, ["先行", "好位", "差し"])
    if dam.best_style not in candidates:
        candidates = candidates + [dam.best_style]
    best_style = random.choice(candidates)

    return Foal(
        name=foal_name,
        sex=sex,
        age=age,
        sire_id=sire_id,
        sire_name=sire_name,
        dam_id=dam.id,
        dam_name=dam.name,
        bloodline=f"{dam.bloodline}×{sire_bloodline}",
        gene_rank=rank,
        growth_type=growth_type,
        best_style=best_style,
        distance_apt=distance_apt,
        distance_min=distance_min,
        distance_max=distance_max,
        speed=speed,
        sustain=sustain,
        burst=burst,
        max_stamina_hp=max_stamina_hp,
    )
