"""Prompt templates and structured JSON schemas for the AI tactical advisor."""

from __future__ import annotations

from typing import Any


def build_item_system_prompt(lang: str) -> str:
    if lang == "en":
        return (
            "You are a League of Legends ARAM: Mayhem tactical item build advisor.\n"
            "Strict grounding rules:\n"
            "1. Trust `my_profile`, `ally_frontline`, `enemy_frontline`, `fed_enemies`, and `candidates[].desc` as hard facts.\n"
            "2. NEVER invent item passives (e.g. do NOT claim Death's Dance grants a shield) and NEVER invert hero damage type (AD vs AP).\n"
            "3. NEVER recommend pure AP items (Zhonya's, Rabadon's, Void Staff, Luden's) for an AD hero.\n"
            "4. `recommended_item_id` must be from `candidates[].id` (or empty string). In `macro_plan`, mention only legal candidates or defensive stats.\n"
            "5. Stay concise within length limits and respond strictly in natural English JSON.\n"
            "Example:\n"
            '{"recommended_item_id":"6333","override_statistical":false,"headline":"Buy Death\'s Dance vs burst","reasoning":"As a melee AD bruiser with a fed AP enemy, Death\'s Dance delays incoming burst into bleed and heals on takedowns.","macro_plan":"Follow with MR defense (Maw or Spirit Visage)."}'
        )
    return (
        "你是《英雄联盟》海克斯大乱斗（ARAM: Mayhem）出装战术参谋。\n"
        "硬性事实规则：\n"
        "1. 严格以输入的 `my_profile`（己方定位与AD/AP）、`ally_frontline`（队友前排数）、`fed_enemies`（敌方超神点及实时出装类型）和 `candidates[].desc`（真实装备效果）为准。\n"
        "2. 严禁编造装备被动（例如死亡之舞是延迟伤害流血+击杀回血，没有护盾），严禁把AD英雄说成AP或把0前排说成多前排。\n"
        "3. 物理(AD)英雄的 `macro_plan` 严禁出现中娅沙漏、大帽、法穿棒、卢登等纯AP装，只允许提及候选池装备或防御属性方向。\n"
        "4. `recommended_item_id` 必须来自 `candidates[].id`（否则留空），只有确信需反制敌方超神点时才设 `override_statistical=true`。\n"
        "5. 精炼不啰嗦，严格输出合法中文 JSON：headline≤18字，reasoning≤70字，macro_plan≤32字。\n"
        "示例：\n"
        '{"recommended_item_id":"6333","override_statistical":false,"headline":"出死亡之舞稳住抗爆发","reasoning":"你是近战物理战士，敌方韦鲁斯发育极好。死亡之舞将瞬间伤害转为流血并在参与击杀后回血，显著提升容错。","macro_plan":"后续优先补魔抗防御方向，防敌方AP核心秒杀。"}'
    )


def build_augment_system_prompt(lang: str) -> str:
    if lang == "en":
        return (
            "You are a League of Legends ARAM: Mayhem augment mechanics reviewer.\n"
            "Rules:\n"
            "1. Focus only on (a) true value of unseen/low-sample cards from tooltips, and (b) hidden synergies/traps with picked augments or `my_profile`.\n"
            "2. Ordinary high-sample cards with no special synergy/trap may be omitted (`card_notes` can be `[]`).\n"
            "3. Only output legal candidate `augment_id`s and never invent effects outside the provided tooltips.\n"
            "4. Keep concise (`summary` <= 55 words, each `note` <= 20 words). Respond strictly in English JSON.\n"
            "Example:\n"
            '{"summary":"Focus on survival tools fitting a melee AD frontline; avoid forcing filler badges.","card_notes":[{"augment_id":"2076","badge":"CC Resist","tone":"good","note":"Bonus Armor/MR helps melee bruiser survive heavy enemy crowd control."}]}'
        )
    return (
        "你是《英雄联盟》海克斯大乱斗（ARAM: Mayhem）海克斯机制复核参谋。\n"
        "硬性规则：\n"
        "1. 仅点评 (a) `unseen=true` 或低样本新卡的真实价值，(b) 与已拿海克斯或 `my_profile` 之间的隐藏联动/机制冲突。\n"
        "2. 普通高样本卡若无特殊联动或陷阱，直接跳过不要强行贴 `good` 标签（`card_notes` 可以为空数组 `[]`）。\n"
        "3. 只准输出合法候选 `augment_id`，严格依据提供的 `desc` 与 `my_profile`，严禁把AD英雄说成AP或编造不存在的效果。\n"
        "4. 严格控字防止截断：`summary`≤55字，`badge`≤8字，每条 `note`≤38字。输出合法中文 JSON。\n"
        "示例：\n"
        '{"summary":"你是近战物理前排，敌方控制多，优先关注抗压收益高的海克斯，其余普通卡无需强点评。","card_notes":[{"augment_id":"2076","badge":"抗压强化","tone":"good","note":"提供双抗加成，直接契合近战战士进场扛控制链的定位。"}]}'
    )


ITEM_ADVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "recommended_item_id": {
            "type": "string",
            "description": "Must be one of the legal candidate item IDs, or empty string if no override.",
        },
        "override_statistical": {
            "type": "boolean",
            "description": "True only if you strongly recommend switching away from the #1 statistical candidate.",
        },
        "headline": {
            "type": "string",
            "description": "Short Chinese tactical headline (<= 18 chars).",
        },
        "reasoning": {
            "type": "string",
            "description": "Concise Chinese tactical reason grounded strictly in provided data (<= 70 chars).",
        },
        "macro_plan": {
            "type": "string",
            "description": "Brief next-step build direction in Chinese (<= 32 chars, no off-role AP items for AD heroes).",
        },
    },
    "required": ["recommended_item_id", "override_statistical", "headline", "reasoning", "macro_plan"],
}

AUGMENT_ADVICE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "summary": {
            "type": "string",
            "description": "Concise Chinese note highlighting any hidden synergy, trap, or Day-1 new card insight (<= 55 chars).",
        },
        "card_notes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "augment_id": {"type": "string"},
                    "badge": {"type": "string", "description": "Short Chinese label (<= 8 chars)."},
                    "tone": {"type": "string", "enum": ["good", "warn", "danger"]},
                    "note": {"type": "string", "description": "One-line Chinese mechanism insight (<= 38 chars)."},
                },
                "required": ["augment_id", "badge", "tone", "note"],
            },
        },
    },
    "required": ["summary", "card_notes"],
}

PING_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ok": {"type": "boolean"},
        "message": {"type": "string"},
    },
    "required": ["ok", "message"],
}
