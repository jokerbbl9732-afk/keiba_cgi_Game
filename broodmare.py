from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import random
from typing import Dict, List, Optional, Tuple


INITIAL_FUNDS = 100_000_000
MAX_STARTER_BROODMARE_PRICE = 50_000_000

ALL_STYLES_LIST = [
    "大逃げ", "逃げ",
    "逃先行", "先行", "好位",
    "中団", "差し",
    "まくり", "直勝負",
]


class GeneRank(str, Enum):
    """遺伝ランク（A〜E）"""
    A = "A"
    B = "B"
    C = "C"
    D = "D"
    E = "E"


class GrowthType(str, Enum):
    """成長型（ピークの前年まで成長する）"""
    EARLY = "早熟"       # 3歳ピーク -> 2歳まで成長
    NORMAL = "普通"      # 4歳ピーク -> 3歳まで成長
    LATE = "遅め"        # 5歳ピーク -> 4歳まで成長
    LATE_BLOOM = "晩成"  # 6歳ピーク -> 5歳まで成長

    @property
    def peak_age(self) -> int:
        return {
            GrowthType.EARLY: 3,
            GrowthType.NORMAL: 4,
            GrowthType.LATE: 5,
            GrowthType.LATE_BLOOM: 6,
        }[self]

    @property
    def birth_stat_bonus(self) -> float:
        return {
            GrowthType.EARLY: 6.0,
            GrowthType.NORMAL: 2.0,
            GrowthType.LATE: 0.0,
            GrowthType.LATE_BLOOM: -2.0,
        }[self]


class DistanceCategory(str, Enum):
    """親馬の得意距離（5区分）"""
    SHORT = "短"
    SHORT_MID = "短中"
    MID = "中"
    MID_LONG = "中長"
    LONG = "長"

    @property
    def center_distance(self) -> int:
        return {
            DistanceCategory.SHORT: 1000,
            DistanceCategory.SHORT_MID: 1400,
            DistanceCategory.MID: 1800,
            DistanceCategory.MID_LONG: 2000,
            DistanceCategory.LONG: 2200,
        }[self]


@dataclass
class Broodmare:
    """繁殖牝馬データ"""
    id: str
    name: str
    price: int = 20_000_000
    owner_id: Optional[int] = None
    is_starter_pool: bool = False
    is_homebred: bool = False
    stakes_wins: int = 0
    total_wins: int = 0
    base_speed: float = 60.0
    base_sustain: float = 60.0
    base_burst: float = 60.0
    best_style: str = "先行"
    distance_cat: DistanceCategory = DistanceCategory.MID
    bloodline: str = "A系"

    def stakes_bonus_factor(self) -> float:
        return 1.0 + min(0.15, max(0, self.stakes_wins) * 0.025)


@dataclass
class FoalSpec:
    """生産された仔馬の初期スペック"""
    name: str
    sex: str
    age: int = 2
    gene_rank: GeneRank = GeneRank.C
    growth_type: GrowthType = GrowthType.NORMAL
    distance_apt: int = 1800
    speed: float = 60.0
    sustain: float = 60.0
    burst: float = 60.0
    best_style: str = "先行"
    bloodline: str = "A系"
    dam_id: str = ""
    sire_id: str = ""


def create_starter_broodmares() -> List[Broodmare]:
    """初期登録時に選べる繁殖牝馬リスト（5,000万円以内）"""
    return [
        Broodmare(
            id="starter_bm_1",
            name="スタータークイーン",
            price=45_000_000,
            is_starter_pool=True,
            stakes_wins=1,
            total_wins=3,
            base_speed=72.0,
            base_sustain=68.0,
            base_burst=66.0,
            best_style="先行",
            distance_cat=DistanceCategory.MID,
            bloodline="A系",
        ),
        Broodmare(
            id="starter_bm_2",
            name="メイプルランナー",
            price=30_000_000,
            is_starter_pool=True,
            stakes_wins=0,
            total_wins=2,
            base_speed=68.0,
            base_sustain=64.0,
            base_burst=68.0,
            best_style="差し",
            distance_cat=DistanceCategory.SHORT_MID,
            bloodline="B系",
        ),
        Broodmare(
            id="starter_bm_3",
            name="サンライズベル",
            price=18_000_000,
            is_starter_pool=True,
            stakes_wins=0,
            total_wins=2,
            base_speed=64.0,
            base_sustain=66.0,
            base_burst=60.0,
            best_style="逃げ",
            distance_cat=DistanceCategory.LONG,
            bloodline="C系",
        ),
    ]


def select_initial_setup(
    chosen_broodmare: Optional[Broodmare] = None,
) -> Tuple[int, Optional[Broodmare]]:
    if chosen_broodmare is None:
        return INITIAL_FUNDS, None

    if chosen_broodmare.price > MAX_STARTER_BROODMARE_PRICE:
        raise ValueError(
            f"初期選択できる繁殖牝馬は{MAX_STARTER_BROODMARE_PRICE:,}円以内です"
        )

    remaining_funds = INITIAL_FUNDS - chosen_broodmare.price
    chosen_broodmare.is_starter_pool = False
    return remaining_funds, chosen_broodmare


def can_enter_broodmare(total_wins: int) -> bool:
    return total_wins >= 2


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
    bloodline: str,
    owner_id: int,
    market_value: int = 25_000_000,
) -> Optional[Broodmare]:
    if horse_sex != "牝" or not can_enter_broodmare(total_wins):
        return None

    stakes_bonus = min(0.15, max(0, stakes_wins) * 0.025)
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
        price=int(market_value * (1.0 + stakes_bonus)),
        owner_id=owner_id,
        is_starter_pool=False,
        is_homebred=True,
        stakes_wins=stakes_wins,
        total_wins=total_wins,
        base_speed=round(min(95.0, speed * (1.0 + stakes_bonus * 0.5)), 1),
        base_sustain=round(min(95.0, sustain * (1.0 + stakes_bonus * 0.5)), 1),
        base_burst=round(min(95.0, burst * (1.0 + stakes_bonus * 0.5)), 1),
        best_style=best_style,
        distance_cat=dist_cat,
        bloodline=bloodline,
    )


def roll_random_gene_rank() -> GeneRank:
    return random.choice(list(GeneRank))


def roll_growth_type() -> GrowthType:
    return random.choice(list(GrowthType))


def change_gene_rank(
    current_funds: int,
    cost: int,
    target_rank: Optional[GeneRank] = None,
) -> Tuple[int, GeneRank]:
    if current_funds < cost:
        raise ValueError("資金が不足しています")
    new_rank = target_rank if target_rank is not None else random.choice(list(GeneRank))
    return current_funds - cost, new_rank


def inherit_distance_aptitude(
    dam_dist: DistanceCategory,
    sire_dist: DistanceCategory,
    gene_rank: GeneRank,
) -> int:
    base_dist = (dam_dist.center_distance + sire_dist.center_distance) / 2.0
    spread_map: Dict[GeneRank, float] = {
        GeneRank.A: 120.0,
        GeneRank.B: 180.0,
        GeneRank.C: 240.0,
        GeneRank.D: 300.0,
        GeneRank.E: 360.0,
    }
    spread = spread_map.get(gene_rank, 240.0)
    raw_dist = base_dist + random.uniform(-spread, spread)
    return max(800, min(2400, int(round(raw_dist / 50.0) * 50)))


def _apply_gene_rank_to_stat(base_val: float, gene_rank: GeneRank) -> float:
    if gene_rank == GeneRank.A:
        val = base_val + random.uniform(-3.0, 4.0)
    elif gene_rank == GeneRank.B:
        val = base_val + random.uniform(-6.0, 7.0)
    elif gene_rank == GeneRank.C:
        val = base_val + random.uniform(-10.0, 11.0)
    elif gene_rank == GeneRank.D:
        if random.random() < 0.40:
            val = base_val + random.uniform(10.0, 18.0)
        else:
            val = base_val + random.uniform(-12.0, 5.0)
    else:
        if random.random() < 0.20:
            val = base_val + random.uniform(18.0, 28.0)
        else:
            val = base_val + random.uniform(-18.0, 4.0)

    return round(max(20.0, min(100.0, val)), 1)


def breed_foal(
    dam: Broodmare,
    sire_id: str,
    sire_name: str,
    sire_bloodline: str,
    sire_speed: float,
    sire_sustain: float,
    sire_burst: float,
    sire_distance_cat: DistanceCategory = DistanceCategory.MID,
    sire_stakes_wins: int = 0,
    compatibility_mult: float = 1.0,
    foal_name: str = "未定馬",
    gene_rank: Optional[GeneRank] = None,
) -> FoalSpec:
    sex = random.choice(["牡", "牝"])
    chosen_gene = gene_rank if gene_rank is not None else roll_random_gene_rank()
    growth_type = roll_growth_type()
    growth_bonus = growth_type.birth_stat_bonus

    dam_mult = dam.stakes_bonus_factor()
    sire_mult = 1.0 + min(0.15, max(0, sire_stakes_wins) * 0.025)
    combined_mult = ((dam_mult + sire_mult) / 2.0) * compatibility_mult

    avg_speed = ((dam.base_speed + sire_speed) / 2.0) * combined_mult + growth_bonus
    avg_sustain = ((dam.base_sustain + sire_sustain) / 2.0) * combined_mult + growth_bonus
    avg_burst = ((dam.base_burst + sire_burst) / 2.0) * combined_mult + growth_bonus

    best_style = dam.best_style if random.random() < 0.65 else random.choice(ALL_STYLES_LIST)
    bloodline = dam.bloodline if random.random() < 0.5 else sire_bloodline
    distance_apt = inherit_distance_aptitude(dam.distance_cat, sire_distance_cat, chosen_gene)

    return FoalSpec(
        name=foal_name,
        sex=sex,
        age=2,
        gene_rank=chosen_gene,
        growth_type=growth_type,
        distance_apt=distance_apt,
        speed=_apply_gene_rank_to_stat(avg_speed, chosen_gene),
        sustain=_apply_gene_rank_to_stat(avg_sustain, chosen_gene),
        burst=_apply_gene_rank_to_stat(avg_burst, chosen_gene),
        best_style=best_style,
        bloodline=bloodline,
        dam_id=dam.id,
        sire_id=sire_id,
    )
