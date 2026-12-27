"""Team-Comp-Aware Augment Recommender & Optimal Per-Slot Reroll Engine.

Core design tailored to ARAM: Mayhem rules:
1. Empirical Base Score: Bayesian shrinkage of `aramhex-data` (hero x augment)
   win rate toward the hero's baseline win rate (`K = 400` games).
2. Team Composition & Synergy Modifiers: Deterministic, interpretable modifiers
   derived from all 10 champions in the match plus already-picked augments.
3. Exact Per-Slot Reroll Optimal Control:
   In ARAM: Mayhem, each of the 3 card slots has its OWN independent reroll
   button every round, and unused rerolls DO NOT carry over to future rounds!
   - Non-best slots with an unused reroll can be rolled RISK-FREE while keeping
     the current best card untouched as a safety floor.
   - Once non-best slots are rolled, rolling the best slot itself is evaluated
     via exact stochastic expectation against the second-best card on screen:
       E[max(X, S_second_best)] - S_best
     so it even spots "free gamble" spots when two cards are nearly tied!
"""

from __future__ import annotations

from typing import Any

from .data_store import DataStore

PRIOR_GAMES_K = 400.0
MIN_ELIGIBLE_POOL_GAMES = 400
MAX_TOTAL_MODIFIER = 0.035

SLOT_LABELS = ("左卡 LEFT", "中卡 MID", "右卡 RIGHT", "右二 EXTRA")
SLOT_VOICE_NAMES = ("左卡", "中卡", "右卡", "第四张")


def get_core_action_phrases() -> list[str]:
    """Enumerate canonical 3-slot ARAM tactical action callouts for offline voice packs."""
    slots3 = ("左卡", "中卡", "右卡")
    phrases: list[str] = [
        "全自动语音播报已激活",
        "语音播报已开启",
    ]
    for s in slots3:
        phrases.append(f"选{s}")
        phrases.append(f"直接选{s}")
        phrases.append(f"全部偏弱，把{s}也刷了搏一搏")
    for keep in slots3:
        others = [x for x in slots3 if x != keep]
        for o in others:
            phrases.append(f"留{keep}保底，先刷{o}")
            phrases.append(f"{o}已够兜底，把{keep}也刷了冲神卡")
        phrases.append(f"留{keep}保底，先刷{others[0]}和{others[1]}")
    # Deduplicate while preserving order
    return list(dict.fromkeys(phrases))

SYNERGY_FAMILIES: tuple[tuple[str, float, str], ...] = (
    ("on_hit_as", 0.009, "普攻/攻速特效联动"),
    ("heal_shield_power", 0.009, "治疗/护盾增益叠加"),
    ("cc_synergy", 0.009, "控制触发联动"),
    ("ability_haste_cast", 0.007, "高频施法联动"),
    ("poke_range", 0.007, "远程消耗体系联动"),
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _short_names(heroes: list[dict[str, Any]], limit: int = 3) -> str:
    names = [h["name_cn"] for h in heroes[:limit]]
    return "/".join(names) + ("等" if len(heroes) > limit else "")


def analyze_team_comp(
    store: DataStore,
    my_hero_id: str | None,
    ally_ids: list[str] | None = None,
    enemy_ids: list[str] | None = None,
    picked_augment_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Analyze 5v5 team composition and return UI diagnostics + tag modifiers."""
    my_hero = store.heroes.get(str(my_hero_id)) if my_hero_id else None
    allies = [store.heroes[str(x)] for x in (ally_ids or []) if str(x) in store.heroes and str(x) != str(my_hero_id)]
    enemies = [store.heroes[str(x)] for x in (enemy_ids or []) if str(x) in store.heroes]
    picked = [store.augments[str(a)] for a in (picked_augment_ids or []) if str(a) in store.augments]

    my_team = ([my_hero] if my_hero else []) + allies

    diagnostics: list[dict[str, str]] = []
    tag_bonuses: dict[str, tuple[float, str]] = {}

    def _add_bonus(tag: str, delta: float, reason: str) -> None:
        prev = tag_bonuses.get(tag)
        if prev is None or abs(delta) > abs(prev[0]):
            tag_bonuses[tag] = (delta, reason)

    # --- Enemy analysis ---
    enemy_tanks = [h for h in enemies if h["is_tank"]]
    enemy_frontline = [h for h in enemies if "frontline" in h["tags"]]
    enemy_squishies = [h for h in enemies if h["is_squishy"]]
    enemy_cc = [h for h in enemies if "hard_cc" in h["tags"]]
    enemy_assassins = [h for h in enemies if "assassin" in h["tags"]]
    enemy_poke = [h for h in enemies if "poke" in h["tags"]]
    enemy_sustain = [h for h in enemies if "sustain_shield" in h["tags"]]

    if len(enemy_tanks) >= 2 or len(enemy_frontline) >= 3:
        tank_ref = enemy_tanks if len(enemy_tanks) >= 2 else enemy_frontline
        boost = _clamp(0.012 + 0.004 * (len(tank_ref) - 2), 0.012, 0.020)
        names = _short_names(tank_ref)
        diagnostics.append({
            "kind": "enemy_tank",
            "tone": "warn",
            "title": f"敌方多前排 ({len(tank_ref)}人)",
            "detail": f"{names} 坦度高，百分比伤害/穿透/持续输出收益提升",
        })
        _add_bonus("anti_tank", boost, f"克制敌方前排 ({names})")
        if len(enemy_tanks) >= 3:
            _add_bonus("burst_execute", -0.006, "敌方3坦阵容，纯秒脆皮收益下降")
    elif len(enemies) >= 4 and len(enemy_frontline) == 0 and len(enemy_squishies) >= 4:
        diagnostics.append({
            "kind": "enemy_squishy",
            "tone": "good",
            "title": "敌方全脆皮无前排",
            "detail": "爆发斩杀、远程消耗与强开突进海克斯优先级提高",
        })
        _add_bonus("burst_execute", 0.013, "敌方全脆皮无前排")
        _add_bonus("poke_range", 0.008, "敌方脆皮无前排挡技能")
        _add_bonus("anti_tank", -0.006, "敌方无坦克，打坦属性收益略降")

    if len(enemy_sustain) >= 2:
        names = _short_names(enemy_sustain)
        boost = _clamp(0.013 + 0.003 * (len(enemy_sustain) - 2), 0.013, 0.019)
        diagnostics.append({
            "kind": "enemy_sustain",
            "tone": "warn",
            "title": f"敌方高回复/护盾 ({len(enemy_sustain)}人)",
            "detail": f"{names} 续航强，重伤/破盾与打坦持续输出更关键",
        })
        _add_bonus("anti_heal_shield", boost, f"针对敌方回复/护盾 ({names})")

    if len(enemy_cc) >= 3:
        names = _short_names(enemy_cc)
        boost = _clamp(0.014 + 0.003 * (len(enemy_cc) - 3), 0.014, 0.020)
        diagnostics.append({
            "kind": "enemy_cc",
            "tone": "danger",
            "title": f"敌方强控链 ({len(enemy_cc)}硬控)",
            "detail": f"{names} 控制密集，韧性/免控/保命海克斯大幅加分",
        })
        _add_bonus("tenacity_cleanse", boost, f"反制敌方{len(enemy_cc)}硬控 ({names})")
        _add_bonus("survive_anti_burst", 0.007, "敌方控制多，提高容错")

    if len(enemy_assassins) >= 2:
        names = _short_names(enemy_assassins)
        diagnostics.append({
            "kind": "enemy_dive",
            "tone": "danger",
            "title": f"敌方多刺客爆发 ({len(enemy_assassins)}人)",
            "detail": f"{names} 切后排能力强，护盾/金身/减伤防秒杀优先",
        })
        if my_hero and my_hero["is_squishy"]:
            _add_bonus("survive_anti_burst", 0.016, f"脆皮防敌方刺客切入 ({names})")
        else:
            _add_bonus("survive_anti_burst", 0.008, f"应对敌方高爆发 ({names})")

    if len(enemy_poke) >= 3:
        names = _short_names(enemy_poke)
        diagnostics.append({
            "kind": "enemy_poke",
            "tone": "warn",
            "title": f"敌方长手Poke阵容 ({len(enemy_poke)}人)",
            "detail": f"{names} 远程消耗强，需要突进开团或回复护盾抗消耗",
        })
        if my_hero and my_hero["is_melee"]:
            _add_bonus("mobility_engage", 0.013, f"近战突进反制敌方长手 ({names})")
            _add_bonus("survive_anti_burst", 0.009, "抗敌方远程Poke消耗")
        else:
            _add_bonus("heal_shield_power", 0.009, "续航抵消敌方长手消耗")
            _add_bonus("poke_range", 0.008, "补射程与敌方对轰消耗")

    # --- Ally team analysis ---
    ally_frontline = [h for h in my_team if "frontline" in h["tags"]]
    if len(my_team) >= 3 and len(ally_frontline) == 0:
        diagnostics.append({
            "kind": "ally_no_tank",
            "tone": "warn",
            "title": "己方无前排阵容",
            "detail": "全员偏脆，自保/护盾/吸血/移速拉扯价值上升",
        })
        _add_bonus("survive_anti_burst", 0.011, "己方无前排，补生存容错")

    ad_weight = 0.0
    ap_weight = 0.0
    for h in my_team:
        dt = h.get("damage_type", "Mixed")
        if dt == "AD":
            ad_weight += 1.0
        elif dt == "AP":
            ap_weight += 1.0
        else:
            ad_weight += 0.5
            ap_weight += 0.5
    total_dmg_w = ad_weight + ap_weight
    ad_share = (ad_weight / total_dmg_w) if total_dmg_w > 0 else 0.5
    ap_share = (ap_weight / total_dmg_w) if total_dmg_w > 0 else 0.5

    if len(my_team) >= 4 and (ad_share >= 0.80 or ap_share >= 0.80):
        skew = "全AD物理" if ad_share >= 0.80 else "全AP魔法"
        pct = max(ad_share, ap_share)
        diagnostics.append({
            "kind": "ally_dmg_skew",
            "tone": "warn",
            "title": f"己方伤害单一 ({skew} {pct:.0%})",
            "detail": "敌方极易针对堆单抗，穿透/真实伤害/百分比打坦优先级上升",
        })
        if "anti_tank" not in tag_bonuses or tag_bonuses["anti_tank"][0] < 0.012:
            _add_bonus("anti_tank", 0.011, f"己方{skew}，穿透/真伤防堆抗")

    return {
        "my_hero": my_hero,
        "allies": allies,
        "enemies": enemies,
        "picked_augments": picked,
        "team_damage": {
            "ad_share": round(ad_share, 3),
            "ap_share": round(ap_share, 3),
            "frontline_count": len(ally_frontline),
            "enemy_frontline_count": len(enemy_frontline),
        },
        "diagnostics": diagnostics,
        "tag_bonuses": tag_bonuses,
    }


def _localized_aug_names(aug: dict[str, Any], locale: str) -> tuple[str, str]:
    """Return (primary_screen_name, secondary_reference_names) matching client locale."""
    loc = (locale or "zh_MY").strip()
    n_my = aug.get("name_my") or aug["name_cn"]
    n_tw = aug.get("name_tw") or n_my
    n_cn = aug["name_cn"]
    n_en = aug["name_en"]

    if loc == "zh_TW":
        primary = n_tw
    elif loc == "zh_CN":
        primary = n_cn
    elif loc == "en_US":
        primary = n_en
    else:
        # Default to Riot overseas Simplified Chinese (zh_MY)
        primary = n_my

    extras: list[str] = []
    if n_cn and n_cn != primary:
        extras.append(f"国服: {n_cn}")
    if n_tw and n_tw != primary and loc not in ("zh_MY", "zh_CN", "en_US"):
        extras.append(n_tw)
    if n_en and n_en != primary:
        extras.append(n_en)
    return primary, " · ".join(extras)


def _score_single_augment(
    aug: dict[str, Any],
    stat_row: dict[str, Any] | None,
    hero_wr: float,
    comp_ctx: dict[str, Any],
    client_locale: str = "zh_MY",
) -> dict[str, Any]:
    games = int((stat_row or {}).get("games", 0))
    wins = int((stat_row or {}).get("wins", 0))
    raw_wr = float((stat_row or {}).get("win_rate", hero_wr))
    low_sample = bool((stat_row or {}).get("low_sample", games < 3000))

    if games > 0:
        base_score = (wins + PRIOR_GAMES_K * hero_wr) / (games + PRIOR_GAMES_K)
    else:
        base_score = hero_wr - 0.015

    reasons: list[dict[str, Any]] = []
    comp_delta = 0.0
    tag_bonuses: dict[str, tuple[float, str]] = comp_ctx["tag_bonuses"]
    for t in aug["tags"]:
        if t in tag_bonuses:
            d, r = tag_bonuses[t]
            comp_delta += d
            reasons.append({"delta": round(d, 4), "text": r, "source": "comp"})

    synergy_delta = 0.0
    picked_augs: list[dict[str, Any]] = comp_ctx["picked_augments"]
    if picked_augs:
        picked_has_seal = any("seals_ultimate" in p["tags"] for p in picked_augs)
        picked_has_ult = any("ultimate_focus" in p["tags"] for p in picked_augs)
        if picked_has_seal and "ultimate_focus" in aug["tags"]:
            synergy_delta -= 0.045
            reasons.append({"delta": -0.045, "text": "冲突：已选封印大招，大招海克斯无效", "source": "conflict"})
        elif picked_has_ult and "seals_ultimate" in aug["tags"]:
            synergy_delta -= 0.045
            reasons.append({"delta": -0.045, "text": "冲突：封印大招会废掉已选大招强化", "source": "conflict"})

        my_hero = comp_ctx.get("my_hero")
        for fam_tag, bonus, label in SYNERGY_FAMILIES:
            if fam_tag in aug["tags"]:
                matched = [p for p in picked_augs if fam_tag in p["tags"] and p["id"] != aug["id"]]
                if matched:
                    synergy_delta += bonus
                    reasons.append({
                        "delta": round(bonus, 4),
                        "text": f"协同【{matched[0]['name_cn']}】({label})",
                        "source": "synergy",
                    })
        if (
            my_hero
            and "frontline" in my_hero["tags"]
            and "survive_anti_burst" in aug["tags"]
            and any("survive_anti_burst" in p["tags"] and p["id"] != aug["id"] for p in picked_augs)
        ):
            synergy_delta += 0.007
            reasons.append({"delta": 0.007, "text": "前排坦度海克斯叠加", "source": "synergy"})

    total_mod = _clamp(comp_delta + synergy_delta, -0.050 if synergy_delta < -0.03 else -MAX_TOTAL_MODIFIER, MAX_TOTAL_MODIFIER)
    final_score = _clamp(base_score + total_mod, 0.20, 0.85)
    sorted_reasons = sorted(reasons, key=lambda x: abs(x["delta"]), reverse=True)[:4]
    if games == 0:
        sorted_reasons.insert(
            0,
            {"delta": 0.0, "text": "新版本新卡 · 暂按英雄基线+阵容机制评估", "source": "patch_bridge"},
        )
        sorted_reasons = sorted_reasons[:4]

    display_name, sub_name = _localized_aug_names(aug, client_locale)
    return {
        "id": aug["id"],
        "display_name": display_name,
        "sub_name": sub_name,
        "name_en": aug["name_en"],
        "name_cn": aug["name_cn"],
        "name_my": aug.get("name_my", aug["name_cn"]),
        "name_tw": aug.get("name_tw", aug["name_cn"]),
        "rarity": aug["rarity"],
        "icon": aug["icon"],
        "fallback_icon": aug["fallback_icon"],
        "desc_cn": aug["desc_cn"],
        "desc_en": aug["desc_en"],
        "tag_labels": aug["tag_labels"],
        "games": games,
        "raw_win_rate": round(raw_wr, 4),
        "base_score": round(base_score, 4),
        "modifier": round(total_mod, 4),
        "final_score": round(final_score, 4),
        "vs_hero_base": round(final_score - hero_wr, 4),
        "low_sample": low_sample,
        "unseen": games == 0,
        "reasons": sorted_reasons,
    }


def _tier_for(percentile: float, vs_hero_base: float) -> str:
    if percentile >= 88 and vs_hero_base >= 0.015:
        return "S+"
    if percentile >= 74:
        return "S"
    if percentile >= 50:
        return "A"
    if percentile >= 26:
        return "B"
    return "C"


def evaluate_choices(
    store: DataStore,
    my_hero_id: str,
    choice_augment_ids: list[str],
    ally_ids: list[str] | None = None,
    enemy_ids: list[str] | None = None,
    picked_augment_ids: list[str] | None = None,
    rerolls_left: int = 3,
    slot_rerolled: list[bool] | None = None,
    seen_augment_ids: list[str] | None = None,
    band: str = "all",
    client_locale: str = "zh_MY",
) -> dict[str, Any]:
    """Evaluate 1..4 offered augment cards with comp adjustments and exact per-slot reroll EV."""
    resolved_hero = store.resolve_hero_id(my_hero_id)
    if not resolved_hero or resolved_hero not in store.heroes:
        raise ValueError(f"Unknown hero: {my_hero_id}")

    hero_obj = store.heroes[resolved_hero]
    h_sum, ha_map, used_band = store.get_hero_band_stats(resolved_hero, band=band)
    all_h_sum, all_ha_map, _ = store.get_hero_band_stats(resolved_hero, band="all")
    hero_wr = float(h_sum.get("win_rate") or all_h_sum.get("win_rate") or 0.50)

    comp_ctx = analyze_team_comp(
        store=store,
        my_hero_id=resolved_hero,
        ally_ids=ally_ids,
        enemy_ids=enemy_ids,
        picked_augment_ids=picked_augment_ids,
    )

    clean_choices = [str(a) for a in choice_augment_ids if str(a) in store.augments]
    picked_set = {str(a) for a in (picked_augment_ids or [])}
    seen_set = {str(a) for a in (seen_augment_ids or [])} | set(clean_choices)

    # Determine per-slot reroll availability (ARAM: Mayhem gives 1 independent reroll per slot each round)
    n_cards = len(clean_choices)
    if slot_rerolled is not None:
        slot_used = [bool(slot_rerolled[i]) if i < len(slot_rerolled) else False for i in range(n_cards)]
    elif rerolls_left <= 0:
        slot_used = [True] * n_cards
    else:
        slot_used = [False] * n_cards

    # Pre-score all eligible augments per rarity for this hero
    pools_by_rarity: dict[str, list[dict[str, Any]]] = {"silver": [], "gold": [], "prismatic": []}
    for aid, aug in store.augments.items():
        if not aug["in_current_stats"]:
            continue
        row = ha_map.get(aid) or all_ha_map.get(aid)
        all_games = int((all_ha_map.get(aid) or {}).get("games", 0))
        if all_games < MIN_ELIGIBLE_POOL_GAMES and aid not in clean_choices:
            continue
        scored = _score_single_augment(aug, row, hero_wr, comp_ctx, client_locale=client_locale)
        pools_by_rarity[aug["rarity"]].append(scored)

    for r_list in pools_by_rarity.values():
        r_list.sort(key=lambda x: x["final_score"], reverse=True)

    # Build card objects & remaining pools
    cards: list[dict[str, Any]] = []
    rem_pools_by_slot: list[list[dict[str, Any]]] = []
    for slot_idx, aid in enumerate(clean_choices):
        aug = store.augments[aid]
        row = ha_map.get(aid) or all_ha_map.get(aid)
        card = _score_single_augment(aug, row, hero_wr, comp_ctx, client_locale=client_locale)
        rarity = aug["rarity"]

        full_pool = pools_by_rarity.get(rarity) or [card]
        pool_n = len(full_pool)
        higher_in_full = sum(1 for x in full_pool if x["final_score"] > card["final_score"])
        rank_in_rarity = higher_in_full + 1
        le_count = sum(1 for x in full_pool if x["final_score"] <= card["final_score"])
        percentile = round(100.0 * le_count / max(1, pool_n), 1)

        rem_pool = [x for x in full_pool if x["id"] not in seen_set and x["id"] not in picked_set]
        if not rem_pool:
            rem_pool = [x for x in full_pool if x["id"] not in clean_choices] or full_pool
        rem_pools_by_slot.append(rem_pool)

        pool_mean = sum(x["final_score"] for x in rem_pool) / len(rem_pool)
        better_on_roll = sum(1 for x in rem_pool if x["final_score"] > card["final_score"])
        prob_upgrade = better_on_roll / len(rem_pool)
        reroll_ev_delta = pool_mean - card["final_score"]

        card.update({
            "slot_index": slot_idx,
            "slot_number": slot_idx + 1,
            "slot_label": SLOT_LABELS[slot_idx] if slot_idx < len(SLOT_LABELS) else f"卡 #{slot_idx + 1}",
            "slot_voice": SLOT_VOICE_NAMES[slot_idx] if slot_idx < len(SLOT_VOICE_NAMES) else f"第{slot_idx + 1}张",
            "slot_rerolled": slot_used[slot_idx],
            "can_reroll_slot": (not slot_used[slot_idx]) and (rerolls_left > 0),
            "rank_in_rarity": rank_in_rarity,
            "pool_size": pool_n,
            "percentile": percentile,
            "top_percent": max(1, round(100.0 - percentile + (100.0 / max(1, pool_n)))),
            "tier": _tier_for(percentile, card["vs_hero_base"]),
            "pool_mean": round(pool_mean, 4),
            "reroll_ev_delta": round(reroll_ev_delta, 4),
            "prob_upgrade": round(prob_upgrade, 3),
        })
        cards.append(card)

    ranked_cards = sorted(cards, key=lambda c: c["final_score"], reverse=True)
    for pick_order, c in enumerate(ranked_cards, start=1):
        c["choice_rank"] = pick_order

    tactical_summary = "等待游戏弹出海克斯三选一画面..."
    voice_cue = ""
    voice_parts: dict[str, str | None] = {
        "action_text": "",
        "augment_id": None,
        "augment_name": None,
    }

    if cards:
        best = ranked_cards[0]
        second_best_score = ranked_cards[1]["final_score"] if len(ranked_cards) >= 2 else 0.0

        # Compute each slot's probability of rolling strictly better than current `best`
        for c in cards:
            rpool = rem_pools_by_slot[c["slot_index"]]
            beat_best = sum(1 for x in rpool if x["final_score"] > best["final_score"] + 0.0015)
            c["prob_beat_best"] = round(beat_best / max(1, len(rpool)), 3)

        # Available budget of rerolls (supports both per-slot auto mode and manual rerolls_left stepper)
        max_rolls_budget = max(0, int(rerolls_left))

        # Non-best slots that still have their independent reroll button unused
        other_rollable = sorted(
            [
                c for c in cards
                if c["slot_index"] != best["slot_index"]
                and c["can_reroll_slot"]
                and c["prob_beat_best"] >= 0.05
            ],
            key=lambda x: x["final_score"],
        )[:max_rolls_budget]

        if max_rolls_budget == 0 or not any(c["can_reroll_slot"] for c in cards):
            # All slot rerolls exhausted -> Lock the winner!
            for c in cards:
                if c["slot_index"] == best["slot_index"]:
                    c["action"] = "PICK"
                    c["action_label"] = "最终推荐 · 直接选"
                else:
                    c["action"] = "SKIP"
                    c["action_label"] = "不选"
            action_txt = f"选{best['slot_voice']}"
            voice_cue = f"{action_txt}，{best['display_name']}"
            voice_parts = {
                "action_text": action_txt,
                "augment_id": best["id"],
                "augment_name": best["display_name"],
            }
            tactical_summary = (
                f"直接选 #{best['slot_number']} 【{best['display_name']}】！"
                f"综合胜率 {best['final_score']:.1%}（同阶第 {best['rank_in_rarity']}/{best['pool_size']} 名）。"
            )

        elif best["rank_in_rarity"] <= 3 or best["percentile"] >= 94:
            # Top-3 ceiling god-tier card -> Pick immediately!
            for c in cards:
                if c["slot_index"] == best["slot_index"]:
                    c["action"] = "PICK"
                    c["action_label"] = "天花板神卡 · 直接锁"
                else:
                    c["action"] = "HOLD"
                    c["action_label"] = "无需再刷"
            action_txt = f"直接选{best['slot_voice']}"
            voice_cue = f"{action_txt}，{best['display_name']}"
            voice_parts = {
                "action_text": action_txt,
                "augment_id": best["id"],
                "augment_name": best["display_name"],
            }
            tactical_summary = (
                f"直接锁 #{best['slot_number']} 【{best['display_name']}】！"
                f"已是本英雄同阶第 {best['rank_in_rarity']}/{best['pool_size']} 天花板（S+），不用再刷其它卡槽。"
            )

        elif other_rollable:
            # Independent non-best slots still have unused free rerolls (which expire after this round!).
            # Optimal move: keep `best` untouched as floor, roll the non-best slots!
            roll_indices = {c["slot_index"] for c in other_rollable}
            prob_none_beats = 1.0
            for c in other_rollable:
                prob_none_beats *= (1.0 - c["prob_beat_best"])
            combined_beat_prob = 1.0 - prob_none_beats

            for c in cards:
                if c["slot_index"] == best["slot_index"]:
                    c["action"] = "BACKUP"
                    c["action_label"] = "保底锁住 · 先别刷"
                elif c["slot_index"] in roll_indices:
                    c["action"] = "REROLL"
                    c["action_label"] = "免费刷这张冲上限"
                else:
                    c["action"] = "SKIP"
                    c["action_label"] = "已刷过 · 放弃"

            roll_ordered = sorted(other_rollable, key=lambda c: c["slot_index"])
            roll_voice = "和".join(c["slot_voice"] for c in roll_ordered)
            roll_labels = "、".join(f"#{c['slot_number']} 【{c['display_name']}】" for c in roll_ordered)
            voice_cue = f"留{best['slot_voice']}保底，先刷{roll_voice}"
            voice_parts = {
                "action_text": voice_cue,
                "augment_id": None,
                "augment_name": None,
            }
            tactical_summary = (
                f"先留住 #{best['slot_number']} 【{best['display_name']}】当保底别动！"
                f"本模式每槽刷新不跨轮保留，先免费刷 {roll_labels}（有 {combined_beat_prob:.0%} 概率刷出比保底更强的卡；没出再选 #{best['slot_number']}）。"
            )

        else:
            # Non-best slots are already rolled (or unavailable), and `best` itself still has its reroll!
            # Exact stochastic EV check with `second_best_score` as safety floor:
            best_pool = rem_pools_by_slot[best["slot_index"]]
            expected_after_roll_best = (
                sum(max(x["final_score"], second_best_score) for x in best_pool) / len(best_pool)
            )
            net_ev_roll_best = expected_after_roll_best - best["final_score"]
            best["roll_self_net_ev"] = round(net_ev_roll_best, 4)

            if best["can_reroll_slot"] and net_ev_roll_best > 0.0035:
                for c in cards:
                    if c["slot_index"] == best["slot_index"]:
                        c["action"] = "REROLL"
                        c["action_label"] = "搏最后一刷 (+EV)"
                    elif len(ranked_cards) >= 2 and c["slot_index"] == ranked_cards[1]["slot_index"]:
                        c["action"] = "BACKUP"
                        c["action_label"] = "次选兜底"
                    else:
                        c["action"] = "SKIP"
                        c["action_label"] = "不选"

                if second_best_score >= best["final_score"] - 0.008 and len(ranked_cards) >= 2:
                    sec = ranked_cards[1]
                    voice_cue = f"{sec['slot_voice']}已够兜底，把{best['slot_voice']}也刷了冲神卡"
                    voice_parts = {
                        "action_text": voice_cue,
                        "augment_id": None,
                        "augment_name": None,
                    }
                    tactical_summary = (
                        f"#{sec['slot_number']} 【{sec['display_name']}】（{sec['final_score']:.1%}）与 #{best['slot_number']} 几乎同分兜底！"
                        f"可以零风险把 #{best['slot_number']} 【{best['display_name']}】也刷掉搏 S+（期望净赚 {net_ev_roll_best:+.1%}）。"
                    )
                else:
                    voice_cue = f"全部偏弱，把{best['slot_voice']}也刷了搏一搏"
                    voice_parts = {
                        "action_text": voice_cue,
                        "augment_id": None,
                        "augment_name": None,
                    }
                    tactical_summary = (
                        f"当前卡均低于同阶期望！建议把 #{best['slot_number']} 【{best['display_name']}】也刷掉最后一搏"
                        f"（期望提升 {net_ev_roll_best:+.1%}，有 {best['prob_upgrade']:.0%} 概率变好）。"
                    )
            else:
                for c in cards:
                    if c["slot_index"] == best["slot_index"]:
                        c["action"] = "PICK"
                        c["action_label"] = "别刷保底 · 直接选"
                    else:
                        c["action"] = "SKIP"
                        c["action_label"] = "不选"
                action_txt = f"直接选{best['slot_voice']}"
                voice_cue = f"{action_txt}，{best['display_name']}"
                voice_parts = {
                    "action_text": action_txt,
                    "augment_id": best["id"],
                    "augment_name": best["display_name"],
                }
                tactical_summary = (
                    f"直接选 #{best['slot_number']} 【{best['display_name']}】！"
                    f"综合胜率 {best['final_score']:.1%}（同阶前 {best['top_percent']}%），刷保底得不偿失。"
                )

    builds_out: list[dict[str, Any]] = []
    for b in (store.core_builds.get(resolved_hero) or [])[:3]:
        items_resolved = [
            store.items.get(str(iid)) or {"id": str(iid), "name_cn": str(iid), "icon": ""}
            for iid in (b.get("items") or [])
        ]
        builds_out.append({
            "items": items_resolved,
            "win_rate": round(float(b.get("win", 0.0)), 4),
            "pick_rate": round(float(b.get("pick", 0.0)), 4),
            "games": int(b.get("games", 0)),
        })

    top_by_rarity: dict[str, list[dict[str, Any]]] = {}
    for r_key, r_pool in pools_by_rarity.items():
        top_by_rarity[r_key] = [
            {
                "id": x["id"],
                "display_name": x["display_name"],
                "sub_name": x["sub_name"],
                "name_en": x["name_en"],
                "name_cn": x["name_cn"],
                "final_score": x["final_score"],
                "modifier": x["modifier"],
                "games": x["games"],
            }
            for x in r_pool[:5]
        ]

    return {
        "hero": {
            **hero_obj,
            "band_used": used_band,
            "band_win_rate": round(hero_wr, 4),
            "band_games": int(h_sum.get("games", hero_obj.get("games", 0))),
            "band_rank": h_sum.get("rank", hero_obj.get("rank")),
        },
        "rerolls_left": max(0, int(rerolls_left)),
        "slot_rerolled": slot_used,
        "tactical_summary": tactical_summary,
        "voice_cue": voice_cue,
        "voice_parts": voice_parts,
        "cards": cards,
        "comp": {
            "diagnostics": comp_ctx["diagnostics"],
            "team_damage": comp_ctx["team_damage"],
            "allies": comp_ctx["allies"],
            "enemies": comp_ctx["enemies"],
            "picked_augments": comp_ctx["picked_augments"],
        },
        "core_builds": builds_out,
        "top_augments_by_rarity": top_by_rarity,
    }


def rank_bench_heroes(
    store: DataStore,
    candidate_hero_ids: list[str],
    locked_ally_ids: list[str] | None = None,
    band: str = "all",
) -> list[dict[str, Any]]:
    """Rank ARAM Champ Select bench + current heroes considering win rate & team balance."""
    allies = [store.heroes[str(x)] for x in (locked_ally_ids or []) if str(x) in store.heroes]
    has_tank = any(h["is_tank"] for h in allies)
    ad_count = sum(1.0 if h["damage_type"] == "AD" else (0.5 if h["damage_type"] == "Mixed" else 0.0) for h in allies)
    ap_count = sum(1.0 if h["damage_type"] == "AP" else (0.5 if h["damage_type"] == "Mixed" else 0.0) for h in allies)

    results: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw_id in candidate_hero_ids:
        hid = store.resolve_hero_id(raw_id)
        if not hid or hid in seen or hid not in store.heroes:
            continue
        seen.add(hid)
        h = store.heroes[hid]
        h_sum, _, _ = store.get_hero_band_stats(hid, band=band)
        wr = float(h_sum.get("win_rate") or h["win_rate"] or 0.50)

        fit_bonus = 0.0
        fit_notes: list[str] = []
        if not has_tank and h["is_tank"] and len(allies) >= 2:
            fit_bonus += 0.015
            fit_notes.append("补己方前排坦克")
        if len(allies) >= 2:
            if ap_count >= 2.5 and ad_count <= 0.5 and h["damage_type"] == "AD":
                fit_bonus += 0.012
                fit_notes.append("补己方AD物理伤害")
            elif ad_count >= 2.5 and ap_count <= 0.5 and h["damage_type"] == "AP":
                fit_bonus += 0.012
                fit_notes.append("补己方AP魔法伤害")

        results.append({
            "id": hid,
            "alias": h["alias"],
            "name_en": h["name_en"],
            "name_cn": h["name_cn"],
            "icon": h["icon"],
            "damage_type": h["damage_type"],
            "is_tank": h["is_tank"],
            "win_rate": round(wr, 4),
            "rank": h_sum.get("rank", h["rank"]),
            "fit_score": round(wr + fit_bonus, 4),
            "fit_notes": fit_notes,
        })

    results.sort(key=lambda x: x["fit_score"], reverse=True)
    return results
