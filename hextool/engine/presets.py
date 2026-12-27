"""Demo presets and bilingual hero/item label formatting helpers."""

from __future__ import annotations

from typing import Any

from ..data_store import DataStore
from ..item_tags import classify_item_tags

ITEM_TAG_ZH: dict[str, str] = {
    "grievous_wounds": "重伤",
    "anti_shield": "破盾",
    "armor_pen_pct": "百分比护穿",
    "magic_pen_pct": "百分比法穿",
    "anti_tank_hp": "打坦",
    "defense_armor": "护甲",
    "defense_mr": "魔抗",
    "anti_burst": "抗爆发",
    "hp_stack": "生命值",
    "sustain_shield": "续航/护盾",
    "enchanter": "辅助增益",
    "crit": "暴击",
    "on_hit": "特效",
    "ad_offense": "物理",
    "ap_offense": "法强",
    "lethality": "穿甲",
    "tank": "坦克",
}

ITEM_TAG_EN: dict[str, str] = {
    "grievous_wounds": "GW",
    "anti_shield": "Anti-Shield",
    "armor_pen_pct": "%ArmorPen",
    "magic_pen_pct": "%MagicPen",
    "anti_tank_hp": "Anti-Tank",
    "defense_armor": "Armor",
    "defense_mr": "MR",
    "anti_burst": "Anti-Burst",
    "hp_stack": "HP",
    "sustain_shield": "Sustain/Shield",
    "enchanter": "Enchanter",
    "crit": "Crit",
    "on_hit": "On-Hit",
    "ad_offense": "AD",
    "ap_offense": "AP",
    "lethality": "Lethality",
    "tank": "Tank",
}

ITEM_TAG_PRIORITY: tuple[str, ...] = (
    "anti_burst", "grievous_wounds", "anti_shield", "armor_pen_pct", "magic_pen_pct",
    "anti_tank_hp", "defense_mr", "defense_armor", "sustain_shield", "crit", "on_hit",
    "lethality", "tank", "hp_stack", "enchanter", "ad_offense", "ap_offense",
)


def format_hero_profile(hero: dict[str, Any], is_en: bool) -> str:
    tags = set(hero.get("tags") or [])
    dmg_raw = str(hero.get("damage_type") or "Mixed")
    is_melee = bool(hero.get("is_melee"))
    if is_en:
        range_lbl = "Melee" if is_melee else "Ranged"
        dmg_lbl = {"AD": "Physical(AD)", "AP": "Magic(AP)", "Mixed": "Mixed"}.get(dmg_raw, dmg_raw)
        role_order = (
            ("tank", "Tank"),
            ("bruiser", "Bruiser"),
            ("marksman", "Marksman"),
            ("assassin", "Assassin"),
            ("mage", "Mage"),
            ("enchanter", "Enchanter"),
        )
        roles = [lbl for k, lbl in role_order if k in tags]
        if not roles and "squishy" in tags:
            roles.append("Squishy")
        return f"{range_lbl} · {dmg_lbl}" + (f" · {'/'.join(roles[:2])}" if roles else "")
    range_lbl = "近战" if is_melee else "远程"
    dmg_lbl = {"AD": "物理(AD)", "AP": "魔法(AP)", "Mixed": "混合"}.get(dmg_raw, dmg_raw)
    role_order = (
        ("tank", "坦克"),
        ("bruiser", "战士"),
        ("marksman", "射手"),
        ("assassin", "刺客"),
        ("mage", "法师"),
        ("enchanter", "软辅"),
    )
    roles = [lbl for k, lbl in role_order if k in tags]
    if "frontline" in tags and len(roles) < 2:
        roles.append("前排")
    elif "squishy" in tags and len(roles) < 2:
        roles.append("脆皮")
    return f"{range_lbl} · {dmg_lbl}" + (f" · {'/'.join(roles[:2])}" if roles else "")


def format_item_tags(item_meta: dict[str, Any], is_en: bool) -> list[str]:
    raw_tags = classify_item_tags(item_meta)
    labels = ITEM_TAG_EN if is_en else ITEM_TAG_ZH
    out: list[str] = []
    for k in ITEM_TAG_PRIORITY:
        if k in raw_tags and k in labels:
            out.append(labels[k])
            if len(out) >= 4:
                break
    return out


def pick_demo_choices(store: DataStore, hero_id: str) -> list[str]:
    _, ha, _ = store.get_hero_band_stats(hero_id, "all")
    golds = sorted(
        [
            (aid, row["win_rate"])
            for aid, row in ha.items()
            if aid in store.augments
            and store.augments[aid]["rarity"] == "gold"
            and row.get("games", 0) > 4000
        ],
        key=lambda x: x[1],
        reverse=True,
    )
    if len(golds) >= 20:
        return [golds[15][0], golds[len(golds) // 2][0], golds[-3][0]]
    return [a for a in list(store.augments.keys())[:3]]


def resolve_preset(store: DataStore, preset_key: str) -> dict[str, Any]:
    """Build deterministic demo preset state for the given preset key."""
    h = store.resolve_hero_id
    if preset_key == "jinx_vs_tanks":
        hero = h("Jinx") or "222"
        choices = pick_demo_choices(store, hero)
        return {
            "my_hero_id": hero,
            "ally_ids": [x for x in (h("Zed"), h("Jayce"), h("Talon"), h("Pyke")) if x],
            "enemy_ids": [x for x in (h("Sion"), h("Ornn"), h("Leona"), h("DrMundo"), h("Swain")) if x],
            "picked_augment_ids": [],
            "choice_augment_ids": choices,
            "slot_rerolled": [False] * len(choices),
            "rerolls_left": len(choices),
        }
    if preset_key == "katarina_vs_cc":
        hero = h("Katarina") or "55"
        _, ha, _ = store.get_hero_band_stats(hero, "all")
        pris = sorted(
            [
                (aid, r["win_rate"])
                for aid, r in ha.items()
                if aid in store.augments
                and store.augments[aid]["rarity"] == "prismatic"
                and r.get("games", 0) > 2500
            ],
            key=lambda x: x[1],
            reverse=True,
        )
        choices = (
            [pris[8][0], pris[len(pris) // 2][0], pris[-4][0]]
            if len(pris) >= 15
            else pick_demo_choices(store, hero)
        )
        return {
            "my_hero_id": hero,
            "ally_ids": [x for x in (h("Lux"), h("Xerath"), h("Ezreal"), h("Janna")) if x],
            "enemy_ids": [x for x in (h("Leona"), h("Nautilus"), h("Lissandra"), h("Malzahar"), h("Vi")) if x],
            "picked_augment_ids": [],
            "choice_augment_ids": choices,
            "slot_rerolled": [False] * len(choices),
            "rerolls_left": len(choices),
        }
    if preset_key == "bad_roll_salvage":
        hero = h("Ezreal") or "81"
        _, ha, _ = store.get_hero_band_stats(hero, "all")
        silvers = sorted(
            [
                (aid, r["win_rate"])
                for aid, r in ha.items()
                if aid in store.augments
                and store.augments[aid]["rarity"] == "silver"
                and r.get("games", 0) > 3000
            ],
            key=lambda x: x[1],
            reverse=True,
        )
        choices = (
            [silvers[-12][0], silvers[-6][0], silvers[-2][0]]
            if len(silvers) >= 15
            else pick_demo_choices(store, hero)
        )
        return {
            "my_hero_id": hero,
            "ally_ids": [x for x in (h("Nautilus"), h("Viktor"), h("Ashe"), h("Karma")) if x],
            "enemy_ids": [x for x in (h("Zed"), h("KhaZix"), h("Fizz"), h("Jhin"), h("Pyke")) if x],
            "picked_augment_ids": [],
            "choice_augment_ids": choices,
            "slot_rerolled": [False, True, True],
            "rerolls_left": 1,
        }
    raise ValueError(f"Unknown preset: {preset_key}")
