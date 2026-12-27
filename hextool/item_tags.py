"""Curated item functional tags, exclusive passive groups, and live stat profiles.

Used by `hextool/item_recommender.py` to:
1. Enforce Riot unique-passive exclusivity (e.g. % armor pen, Lifeline, Tear, Hydra, Boots)
2. Detect live enemy damage skew (including off-meta AP tanks), armor/MR/HP stacking
3. Deduplicate ally Grievous Wounds items (including 800g components)
4. Classify build archetypes when locking onto a core route
"""

from __future__ import annotations

from typing import Any

BASE_BOOT_ID = "1001"
STANDARD_BOOTS: tuple[str, ...] = ("3006", "3009", "3020", "3047", "3111", "3158")
ALL_BOOTS_IDS: frozenset[str] = frozenset({
    "1001", "3005", "3006", "3008", "3009", "3010", "3020", "3047", "3111", "3117", "3158",
})
CONSUMABLE_OR_TRINKET_IDS: frozenset[str] = frozenset({
    "2003", "2031", "2052", "2055", "2138", "2139", "2140", "3340", "3363", "3364",
})

GW_COMPLETED: frozenset[str] = frozenset({"3033", "3165", "3075", "6609"})
GW_COMPONENTS: frozenset[str] = frozenset({"3123", "3916", "3076"})
GW_ALL: frozenset[str] = GW_COMPLETED | GW_COMPONENTS

ANTI_SHIELD_IDS: frozenset[str] = frozenset({"6695"})
ARMOR_PEN_PCT_IDS: frozenset[str] = frozenset({"3033", "3036", "6694", "3071", "3302"})
MAGIC_PEN_PCT_IDS: frozenset[str] = frozenset({"3135", "3137", "8010", "3302"})
ANTI_TANK_HP_IDS: frozenset[str] = frozenset({
    "3153", "6653", "2503", "3036", "3033", "3071", "3124", "6672", "4633", "3302",
})
DEFENSE_ARMOR_IDS: frozenset[str] = frozenset({
    "3157", "6333", "3075", "3110", "3143", "3068", "3742", "6662", "2502", "6665",
    "3190", "3050", "3109",
})
DEFENSE_MR_IDS: frozenset[str] = frozenset({
    "3156", "3091", "3102", "3139", "2504", "4401", "3065", "6664", "8020", "6665", "3190",
})
ANTI_BURST_IDS: frozenset[str] = frozenset({
    "3157", "3102", "3814", "6673", "3053", "3156", "6333", "6665", "3072",
})
HP_STACK_IDS: frozenset[str] = frozenset({"3084", "3083", "2501", "3119", "6657", "3748"})
SUSTAIN_SHIELD_ITEM_IDS: frozenset[str] = frozenset({
    "3072", "3153", "3074", "6610", "4633", "2517", "3065", "3083", "6617", "3107",
    "6620", "6621", "3504", "6616", "3053", "6673", "3156", "3003", "3119", "6692",
})

ENCHANTER_IDS: frozenset[str] = frozenset({
    "6617", "3107", "6620", "6621", "3504", "6616", "3222", "4005", "2065",
})

EXCLUSIVE_GROUPS: dict[str, frozenset[str]] = {
    "pct_armor_pen": frozenset({"3033", "3036", "6694", "3071", "3302"}),
    "pct_magic_pen": frozenset({"3135", "3137", "8010", "3302"}),
    "lifeline": frozenset({"3053", "3156", "6673", "3003"}),
    "tear": frozenset({"3003", "3004", "3119"}),
    "hydra": frozenset({"3074", "3748", "6698", "6631"}),
    "immolate": frozenset({"3068", "6664"}),
    "spellblade": frozenset({"3078", "3100", "6662"}),
    "boots": ALL_BOOTS_IDS,
}


def normalize_item_id(item_id: str | int) -> str:
    """Strip known 6-digit ARAM/mode prefixes (12/22/32xxxx) when checking rule sets."""
    sid = str(item_id).strip()
    if len(sid) == 6 and sid.isdigit() and sid[:2] in ("12", "22", "32"):
        return sid[2:]
    return sid


def get_exclusive_groups(item_id: str | int) -> set[str]:
    """Return all unique-passive exclusivity groups this item belongs to."""
    raw = str(item_id).strip()
    norm = normalize_item_id(raw)
    groups: set[str] = set()
    for gname, members in EXCLUSIVE_GROUPS.items():
        if raw in members or norm in members:
            groups.add(gname)
    return groups


def conflicts_with_owned(candidate_id: str | int, owned_ids: set[str]) -> bool:
    """Return True if candidate is already owned or shares an exclusive group with owned items."""
    cand_raw = str(candidate_id).strip()
    cand_norm = normalize_item_id(cand_raw)
    owned_norms = {normalize_item_id(x) for x in owned_ids}
    if cand_raw in owned_ids or cand_norm in owned_norms:
        return True
    cand_groups = get_exclusive_groups(cand_raw)
    if not cand_groups:
        return False
    for oid in owned_ids:
        if cand_groups & get_exclusive_groups(oid):
            return True
    return False


def classify_item_tags(item: dict[str, Any]) -> set[str]:
    """Return functional tactical tags for an item metadata dictionary."""
    raw_id = str(item.get("id") or "")
    nid = normalize_item_id(raw_id)
    types = set(item.get("types") or [])
    tags: set[str] = set()

    if nid in GW_ALL or raw_id in GW_ALL:
        tags.add("grievous_wounds")
    if nid in ANTI_SHIELD_IDS or raw_id in ANTI_SHIELD_IDS:
        tags.add("anti_shield")
    if nid in ARMOR_PEN_PCT_IDS or raw_id in ARMOR_PEN_PCT_IDS:
        tags.add("armor_pen_pct")
    if nid in MAGIC_PEN_PCT_IDS or raw_id in MAGIC_PEN_PCT_IDS:
        tags.add("magic_pen_pct")
    if nid in ANTI_TANK_HP_IDS or raw_id in ANTI_TANK_HP_IDS:
        tags.add("anti_tank_hp")
    if nid in DEFENSE_ARMOR_IDS or raw_id in DEFENSE_ARMOR_IDS:
        tags.add("defense_armor")
    if nid in DEFENSE_MR_IDS or raw_id in DEFENSE_MR_IDS:
        tags.add("defense_mr")
    if nid in ANTI_BURST_IDS or raw_id in ANTI_BURST_IDS:
        tags.add("anti_burst")
    if nid in HP_STACK_IDS or raw_id in HP_STACK_IDS:
        tags.add("hp_stack")
    if nid in SUSTAIN_SHIELD_ITEM_IDS or raw_id in SUSTAIN_SHIELD_ITEM_IDS:
        tags.add("sustain_shield")
    if nid in ENCHANTER_IDS or raw_id in ENCHANTER_IDS:
        tags.add("enchanter")

    if "CriticalStrike" in types:
        tags.add("crit")
    if "OnHit" in types:
        tags.add("on_hit")
    if "Damage" in types:
        tags.add("ad_offense")
    if "SpellDamage" in types and "ManaRegen" not in types:
        tags.add("ap_offense")
    if "ArmorPenetration" in types and nid not in ARMOR_PEN_PCT_IDS:
        tags.add("lethality")
    if "Health" in types and ("Armor" in types or "SpellBlock" in types or "MagicResist" in types):
        tags.add("tank")
    if "Armor" in types and nid not in DEFENSE_ARMOR_IDS and int(item.get("price_total") or 0) >= 2000:
        tags.add("defense_armor")
    if ("SpellBlock" in types or "MagicResist" in types) and nid not in DEFENSE_MR_IDS and int(item.get("price_total") or 0) >= 2000:
        tags.add("defense_mr")

    return tags


def estimate_item_profile(item: dict[str, Any]) -> dict[str, float]:
    """Estimate compact offensive/defensive stat weight of an item for live threat calculation."""
    raw_id = str(item.get("id") or "")
    nid = normalize_item_id(raw_id)
    types = set(item.get("types") or [])
    price = int(item.get("price_total") or 0)
    if nid in CONSUMABLE_OR_TRINKET_IDS or raw_id in CONSUMABLE_OR_TRINKET_IDS:
        return {"ad": 0.0, "ap": 0.0, "armor": 0.0, "mr": 0.0, "hp": 0.0}

    # Scale weight roughly by completed (1.0) vs component (0.35-0.65)
    scale = 1.0 if (item.get("is_completed") or price >= 2200) else (0.55 if price >= 1000 else 0.30)

    ad = 0.0
    ap = 0.0
    armor = 0.0
    mr = 0.0
    hp = 0.0

    if "Damage" in types or "CriticalStrike" in types or "ArmorPenetration" in types or "LifeSteal" in types:
        ad += 1.0 * scale
        if "CriticalStrike" in types or "ArmorPenetration" in types:
            ad += 0.35 * scale
    if "AttackSpeed" in types and "SpellDamage" not in types:
        ad += 0.45 * scale
    if "SpellDamage" in types and nid not in ENCHANTER_IDS:
        ap += 1.0 * scale
        if "MagicPenetration" in types:
            ap += 0.4 * scale
        # Pure AP capstone items (e.g. Rabadon's, Shadowflame, Stormsurge, Luden's, Liandry's)
        if nid in {"3089", "4645", "4646", "6655", "6653", "2503", "3118"}:
            ap += 0.4 * scale
    if "Armor" in types or nid in DEFENSE_ARMOR_IDS:
        armor += 1.0 * scale
    if "SpellBlock" in types or "MagicResist" in types or nid in DEFENSE_MR_IDS:
        mr += 1.0 * scale
    if "Health" in types or nid in HP_STACK_IDS:
        hp += 1.0 * scale
        if nid in HP_STACK_IDS:
            hp += 0.7 * scale

    return {"ad": ad, "ap": ap, "armor": armor, "mr": mr, "hp": hp}


def infer_build_style_label(item_ids: list[str], store: Any, ui_lang: str = "zh") -> str:
    """Return a concise archetype label describing a set of completed items."""
    is_en = ui_lang == "en"
    if not item_ids:
        return "Meta Core" if is_en else "主流推荐"

    counts = {
        "crit": 0,
        "lethality": 0,
        "on_hit": 0,
        "ap_burn": 0,
        "ap_burst": 0,
        "enchanter": 0,
        "tank": 0,
        "bruiser": 0,
    }
    for iid in item_ids:
        item = store.resolve_item(iid)
        nid = normalize_item_id(iid)
        tags = classify_item_tags(item)
        if nid in ENCHANTER_IDS:
            counts["enchanter"] += 2
        if "crit" in tags:
            counts["crit"] += 1
        if "lethality" in tags:
            counts["lethality"] += 1
        if "on_hit" in tags and "ap_offense" not in tags:
            counts["on_hit"] += 1
        if nid in {"6653", "2503", "3118", "3116", "4633", "8010"}:
            counts["ap_burn"] += 2
        elif "ap_offense" in tags:
            counts["ap_burst"] += 1
        if "tank" in tags or nid in HP_STACK_IDS:
            counts["tank"] += 1
        if "ad_offense" in tags and "Health" in (item.get("types") or []):
            counts["bruiser"] += 2

    labels = (
        {
            "enchanter": "Enchanter",
            "crit": "Crit",
            "lethality": "Lethality",
            "on_hit": "On-Hit",
            "ap_burn": "AP Burn",
            "ap_burst": "AP Burst",
            "tank": "Tank",
            "bruiser": "Bruiser",
        }
        if is_en
        else {
            "enchanter": "辅助增益",
            "crit": "暴击输出",
            "lethality": "穿甲爆发",
            "on_hit": "特效攻速",
            "ap_burn": "AP 持续/灼烧",
            "ap_burst": "AP 爆发",
            "tank": "前排坦克",
            "bruiser": "重装/战士",
        }
    )
    best_key, best_val = max(counts.items(), key=lambda kv: kv[1])
    if best_val > 0:
        return labels[best_key]
    return "Core Build" if is_en else "常规核心"
