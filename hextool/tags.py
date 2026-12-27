"""Automatic & curated tactical tagging for Champions and Augments.

Used by the recommendation engine to compute team-composition modifiers and
picked-augment synergies without slowing down real-time decisions.
"""

from __future__ import annotations

from typing import Any

# Curated overrides for champions whose primary damage type in ARAM differs from
# older Data Dragon `info.attack` / `info.magic` ratios, or who are mixed.
DAMAGE_TYPE_OVERRIDES: dict[str, str] = {
    "Corki": "AD",
    "Ezreal": "Mixed",
    "Kaisa": "Mixed",
    "Kayle": "Mixed",
    "KogMaw": "Mixed",
    "Varus": "Mixed",
    "Twitch": "AD",
    "Katarina": "Mixed",
    "Akali": "AP",
    "Shyvana": "AP",
    "TwistedFate": "AP",
    "Volibear": "Mixed",
    "Jax": "Mixed",
    "Udyr": "Mixed",
    "Yone": "Mixed",
    "Gwen": "AP",
    "Mordekaiser": "AP",
    "Lillia": "AP",
    "Diana": "AP",
    "Rumble": "AP",
    "Singed": "AP",
    "Sylas": "AP",
    "Gragas": "AP",
    "Ekko": "AP",
    "Fizz": "AP",
    "Evelynn": "AP",
    "Kassadin": "AP",
    "swain": "AP",
    "Swain": "AP",
    "Vladimir": "AP",
    "Galio": "AP",
    "Amumu": "AP",
    "Maokai": "AP",
    "Zac": "AP",
    "Malphite": "AP",
    "Nunu": "AP",
    "Blitzcrank": "AP",
    "Nautilus": "AP",
    "Leona": "AP",
    "Thresh": "AP",
    "Alistar": "AP",
    "TahmKench": "AP",
    "Chogath": "AP",
    "Ornn": "Mixed",
    "Sion": "AD",
    "DrMundo": "Mixed",
    "Shen": "Mixed",
    "Poppy": "AD",
    "Ksante": "AD",
    "Smolder": "AD",
    "Zeri": "AD",
    "Senna": "AD",
    "Pyke": "AD",
}

HARD_CC_ALIASES: set[str] = {
    "Alistar", "Amumu", "Annie", "Ashe", "AurelionSol", "Bard", "Blitzcrank",
    "Braum", "Camille", "Chogath", "Diana", "Fiddlesticks", "Galio", "Gnar",
    "Gragas", "Hecarim", "Hwei", "Ivern", "JarvanIV", "Janna", "Kennen",
    "Ksante", "Leona", "Lissandra", "Lulu", "Lux", "Malphite", "Malzahar",
    "Maokai", "Morgana", "Nami", "Nautilus", "Neeko", "Nunu", "Orianna",
    "Ornn", "Pantheon", "Poppy", "Pyke", "Qiyana", "Rakan", "Rammus", "Rell",
    "Renata", "Renekton", "Riven", "Sejuani", "Seraphine", "Sett", "Shen",
    "Sion", "Skarner", "Sona", "Swain", "Sylas", "TahmKench", "Taliyah",
    "Taric", "Thresh", "TwistedFate", "Varus", "Veigar", "Vi", "Vex",
    "Volibear", "Warwick", "MonkeyKing", "XinZhao", "Yasuo", "Yone", "Zac",
    "Zyra",
}

POKE_ALIASES: set[str] = {
    "Xerath", "Ziggs", "Lux", "Velkoz", "Jayce", "Varus", "Ezreal", "Zoe",
    "Nidalee", "Corki", "Kaisa", "KogMaw", "Hwei", "Viktor", "Syndra",
    "Orianna", "Taliyah", "karma", "Karma", "Seraphine", "Sivir", "Caitlyn",
    "Ashe", "Jhin", "MissFortune", "Maokai", "Shyvana", "Heimerdinger",
    "Zyra", "Brand", "Morgana", "Malzahar", "Anivia", "Azir", "Zilean",
    "TwistedFate", "Gangplank", "Smolder", "Mel",
}

HEAL_SHIELD_ALIASES: set[str] = {
    # Enchanters / team healers & shielders
    "Sona", "Soraka", "Seraphine", "Karma", "Lulu", "Janna", "Nami", "Milio",
    "Yuumi", "Senna", "Taric", "Ivern", "Renata", "Bard", "Orianna", "Lux",
    "Morgana", "LeeSin", "Annie", "Shen", "TahmKench",
    # Heavy self-healers / drain tanks / shield stackers in ARAM
    "Aatrox", "DrMundo", "Swain", "Vladimir", "Warwick", "Briar", "Sylas",
    "Zac", "Maokai", "Illaoi", "Darius", "Renekton", "Nasus", "Volibear",
    "Mordekaiser", "Sett", "Fiora", "RedKayn", "Kayn", "Olaf", "Trundle",
    "Viego", "Gwen", "Yone", "Samira", "Nilah", "Udyr", "Skarner", "Ksante",
}

TRUE_TANK_ALIASES: set[str] = {
    "Alistar", "Amumu", "Blitzcrank", "Braum", "Chogath", "DrMundo", "Galio",
    "Ksante", "Leona", "Malphite", "Maokai", "Nautilus", "Nunu", "Ornn",
    "Poppy", "Rammus", "Rell", "Sejuani", "Shen", "Singed", "Sion", "Skarner",
    "TahmKench", "Taric", "Thresh", "Zac",
}


def classify_hero(alias: str, roles: list[str], dd_info: dict[str, Any] | None = None,
                  dd_stats: dict[str, Any] | None = None) -> dict[str, Any]:
    """Derive tactical combat profile for a champion."""
    roles_lower = [r.lower() for r in (roles or [])]
    info = dd_info or {}
    stats = dd_stats or {}
    atk = float(info.get("attack", 5))
    mag = float(info.get("magic", 5))
    dfn = float(info.get("defense", 5))
    rng = float(stats.get("attackrange", 500 if ("mage" in roles_lower or "marksman" in roles_lower) else 175))

    if alias in DAMAGE_TYPE_OVERRIDES:
        dmg_type = DAMAGE_TYPE_OVERRIDES[alias]
    elif atk - mag >= 3:
        dmg_type = "AD"
    elif mag - atk >= 3:
        dmg_type = "AP"
    elif "marksman" in roles_lower:
        dmg_type = "AD"
    elif "mage" in roles_lower or "support" in roles_lower:
        dmg_type = "AP"
    else:
        dmg_type = "Mixed" if abs(atk - mag) <= 1 else ("AD" if atk > mag else "AP")

    is_tank = (alias in TRUE_TANK_ALIASES) or ("tank" in roles_lower and "assassin" not in roles_lower and dfn >= 6)
    is_bruiser = ("fighter" in roles_lower and not is_tank and "marksman" not in roles_lower)
    is_assassin = ("assassin" in roles_lower and not is_tank)
    is_marksman = ("marksman" in roles_lower)
    is_mage = ("mage" in roles_lower)
    is_enchanter = ("support" in roles_lower and not is_tank and alias in HEAL_SHIELD_ALIASES)
    is_squishy = (not is_tank and not is_bruiser and dfn <= 5) or is_marksman or (is_mage and dfn <= 6)
    is_melee = rng < 350

    tags: list[str] = []
    if is_tank:
        tags.append("tank")
    if is_bruiser:
        tags.append("bruiser")
    if is_tank or is_bruiser:
        tags.append("frontline")
    if is_squishy:
        tags.append("squishy")
    if is_assassin:
        tags.append("assassin")
    if is_marksman:
        tags.append("marksman")
    if is_mage:
        tags.append("mage")
    if is_enchanter:
        tags.append("enchanter")
    if is_melee:
        tags.append("melee")
    else:
        tags.append("ranged")
    if alias in HARD_CC_ALIASES:
        tags.append("hard_cc")
    if alias in POKE_ALIASES or (rng >= 575 and (is_mage or is_marksman)):
        tags.append("poke")
    if alias in HEAL_SHIELD_ALIASES:
        tags.append("sustain_shield")

    return {
        "damage_type": dmg_type,
        "attack_range": rng,
        "is_melee": is_melee,
        "is_tank": is_tank,
        "is_bruiser": is_bruiser,
        "is_squishy": is_squishy,
        "tags": tags,
    }


# Keyword rules applied over combined (Chinese desc + Chinese name + English name + English desc)
AUGMENT_TAG_RULES: list[tuple[str, tuple[str, ...]]] = [
    (
        "anti_tank",
        (
            "最大生命值", "目标生命值", "护甲穿透", "法术穿透", "双穿", "穿甲",
            "削减护甲", "削减魔抗", "真实伤害", "巨人杀手", "灼烧", "流血",
            "max health", "maximum health", "armor penetration", "magic penetration",
            "true damage", "giant slayer", "shred", "burn", "botrk", "liandry",
        ),
    ),
    (
        "anti_heal_shield",
        (
            "重伤", "治疗效果降低", "削减护盾", "摧毁护盾", "破盾",
            "grievous wounds", "serpent", "shield reaver", "reduce healing",
        ),
    ),
    (
        "tenacity_cleanse",
        (
            "韧性", "解除控制", "免疫控制", "不可阻挡", "控制效果", "净化",
            "tenacity", "unstoppable", "cleanse", "crowd control immune", "cc immune",
        ),
    ),
    (
        "survive_anti_burst",
        (
            "获得护盾", "提供护盾", "护盾", "伤害减免", "受到的伤害降低", "承受伤害降低", "伤害削减",
            "免疫死亡", "免疫伤害", "凝滞", "金身", "复活", "无敌", "不可被选取",
            "护甲和魔法抗性", "双抗", "全能吸血", "最大生命值提升", "额外生命值", "获得生命值", "心之钢",
            "gain a shield", "damage reduction", "invulnerable", "revive", "stasis",
            "armor and magic resist", "omnivamp", "untargetable", "titan's resolve", "heartsteel",
        ),
    ),
    (
        "mobility_engage",
        (
            "移动速度", "移速", "冲刺", "位移", "闪现", "标记", "雪球", "突进", "隐身",
            "move speed", "movement speed", "dash", "flash", "mark", "snowball", "stealth",
        ),
    ),
    (
        "poke_range",
        (
            "攻击距离", "射程", "施法距离", "远程", "弹体", "法力回复", "消耗",
            "attack range", "cast range", "scoped", "sniper", "artillery", "poke",
        ),
    ),
    (
        "on_hit_as",
        (
            "攻击速度", "攻速", "普攻", "普通攻击", "每次攻击", "第4次攻击", "攻击会对",
            "攻击特效", "暴击", "额外攻击",
            "attack speed", "on-hit", "basic attack", "critical strike", "crit", "dual wield",
        ),
    ),
    (
        "burst_execute",
        (
            "处决", "背刺", "黑暗收割", "先攻", "穿甲", "收集者",
            "execute", "lethality", "collector", "dark harvest", "backstab",
        ),
    ),
    (
        "gamble",
        (
            "随机", "质变：", "混沌",
            "transmute", "random augment",
        ),
    ),
    (
        "ability_haste_cast",
        (
            "技能急速", "冷却缩减", "冷却时间", "施放技能", "技能命中",
            "ability haste", "cooldown", "casting abilities", "ability hit", "eureka",
        ),
    ),
    (
        "ultimate_focus",
        (
            "终极技能", "大招",
            "ultimate",
        ),
    ),
    (
        "seals_ultimate",
        (
            "终极技能已被封印", "无法使用终极技能",
            "ultimate is sealed", "back to basics",
        ),
    ),
    (
        "heal_shield_power",
        (
            "治疗和护盾", "治疗效果", "回复生命", "为一名友军", "友军治疗", "友军提供护盾",
            "heal and shield", "healing and shielding", "heal an ally", "restore health",
        ),
    ),
    (
        "cc_synergy",
        (
            "定身", "眩晕", "击飞", "硬控", "移动受损", "对敌人施加控制", "定身或接地",
            "immobiliz", "stun", "knockup", "knock up", "ground", "crowd control", "cruelty",
        ),
    ),
]

AUGMENT_TAG_LABELS_CN: dict[str, str] = {
    "anti_tank": "打坦/百分比",
    "anti_heal_shield": "重伤/破盾",
    "tenacity_cleanse": "韧性/解控",
    "survive_anti_burst": "保命/坦度",
    "mobility_engage": "机动/开团",
    "poke_range": "射程/消耗",
    "on_hit_as": "攻速/普攻特效",
    "burst_execute": "斩杀/爆发",
    "gamble": "随机质变",
    "ability_haste_cast": "技能急速",
    "ultimate_focus": "大招强化",
    "seals_ultimate": "封印大招",
    "heal_shield_power": "治疗/护盾",
    "cc_synergy": "控制联动",
}

AUGMENT_TAG_LABELS_EN: dict[str, str] = {
    "anti_tank": "Anti-Tank / %DMG",
    "anti_heal_shield": "Anti-Heal / Shield",
    "tenacity_cleanse": "Tenacity / Cleanse",
    "survive_anti_burst": "Survival / Tank",
    "mobility_engage": "Mobility / Engage",
    "poke_range": "Range / Poke",
    "on_hit_as": "AS / On-Hit",
    "burst_execute": "Burst / Execute",
    "gamble": "Random / Gamble",
    "ability_haste_cast": "Ability Haste",
    "ultimate_focus": "Ult Synergy",
    "seals_ultimate": "Seals Ultimate",
    "heal_shield_power": "Heal / Shield",
    "cc_synergy": "CC Synergy",
}


def classify_augment(aid: str, name_cn: str, name_en: str, desc_cn: str, desc_en: str = "") -> list[str]:
    """Extract tactical tags for an augment from its bilingual name and tooltip."""
    blob = f"{name_cn} {name_en} {desc_cn} {desc_en}".lower()
    found: list[str] = []
    for tag, keywords in AUGMENT_TAG_RULES:
        if any(kw.lower() in blob for kw in keywords):
            found.append(tag)
    # If `seals_ultimate` (e.g. 1004 Back To Basics) matched, remove `ultimate_focus`!
    if "seals_ultimate" in found and "ultimate_focus" in found:
        found.remove("ultimate_focus")
    return found
