"""Plan A: Three-layer real-time dynamic item build advisor.

Combines:
1. Core Build Route Locking (`core_builds.json`) + Destiny Augment Synergy (`hero_augment_items.json`)
2. Static 5v5 composition + Live `127.0.0.1:2999` signals (enemy real AD/AP threat weighted by
   items/KDA/level, off-meta AP tank detection, armor/MR/HP stacking, ally Grievous Wounds dedup)
3. Hero suitability guardrail (`hero_items.json` Bayesian smoothing), unique-passive exclusivity
   filtering, dynamic boots selection, and gold/component combine hints.
"""

from __future__ import annotations

from typing import Any

from .data_store import DataStore
from .item_tags import (
    ALL_BOOTS_IDS,
    BASE_BOOT_ID,
    CONSUMABLE_OR_TRINKET_IDS,
    DEFENSE_ARMOR_IDS,
    DEFENSE_MR_IDS,
    GW_ALL,
    GW_COMPLETED,
    HP_STACK_IDS,
    STANDARD_BOOTS,
    classify_item_tags,
    conflicts_with_owned,
    estimate_item_profile,
    infer_build_style_label,
    normalize_item_id,
)
from .recommender import analyze_team_comp

DESTINY_PRIOR_K = 200.0
DESTINY_MIN_GAMES = 400
DESTINY_MIN_LIFT = 0.015

HERO_ITEM_PRIOR_K = 250.0
HERO_ITEM_MIN_GAMES = 150
HERO_ITEM_MAX_DROP = 0.045

CURATED_COUNTER_POOL: tuple[str, ...] = (
    # Armor / Magic % pen & Anti-tank
    "3033", "3036", "6694", "3071", "3135", "3137", "8010", "3302",
    "3153", "6653", "2503", "4633",
    # Anti-heal / Anti-shield
    "3165", "3075", "6609", "6695",
    # Defense / Anti-burst
    "3157", "3102", "3814", "6673", "3053", "3156", "6333", "3091",
    "3139", "3110", "3143", "2504", "4401", "3065", "6665",
)


def _clamp(val: float, lo: float, hi: float) -> float:
    return lo if val < lo else (hi if val > hi else val)


def _format_item_ref(store: DataStore, item_id: str | int, locale: str = "zh_MY") -> dict[str, Any]:
    it = store.resolve_item(item_id)
    primary, sub = store.get_localized_item_name(item_id, locale=locale)
    return {
        "id": it["id"],
        "display_name": primary,
        "sub_name": sub,
        "name_cn": it.get("name_cn") or it["id"],
        "name_en": it.get("name_en") or it["id"],
        "price_total": int(it.get("price_total") or 0),
        "icon": it.get("icon") or "",
        "fallback_icon": it.get("fallback_icon") or "",
        "is_boot": bool(it.get("is_boot")),
        "is_completed": bool(it.get("is_completed")),
    }


def _compute_gold_plan(
    store: DataStore,
    target_item_id: str,
    owned_component_ids: list[str],
    current_gold: int | None,
    locale: str = "zh_MY",
    ui_lang: str = "zh",
) -> dict[str, Any]:
    """Compute remaining gold after crediting owned sub-components and suggest affordable buys."""
    is_en = ui_lang == "en"
    eff_loc = "en_US" if is_en else locale
    target = store.resolve_item(target_item_id)
    total_cost = int(target.get("price_total") or 0)
    if total_cost <= 0:
        return {
            "total_cost": 0,
            "owned_value": 0,
            "remaining_gold": 0,
            "affordable_now": False,
            "affordable_components": [],
            "gold_hint": "",
        }

    pool = [normalize_item_id(x) for x in owned_component_ids if x]
    matched_value = 0
    missing_direct: list[dict[str, Any]] = []

    def _consume(cid: str, depth: int = 0) -> int:
        nonlocal matched_value
        norm_c = normalize_item_id(cid)
        if norm_c in pool:
            pool.remove(norm_c)
            cost = int(store.resolve_item(cid).get("price_total") or 0)
            matched_value += cost
            return cost
        if depth >= 2:
            return 0
        c_item = store.resolve_item(cid)
        sub_from = c_item.get("from_ids") or []
        sub_sum = 0
        for sf in sub_from:
            sub_sum += _consume(sf, depth + 1)
        return sub_sum

    for fid in target.get("from_ids") or []:
        c_item = store.resolve_item(fid)
        c_cost = int(c_item.get("price_total") or 0)
        credited = _consume(fid, depth=0)
        need = max(0, c_cost - credited)
        if need > 0 and c_cost > 0:
            missing_direct.append({
                "id": c_item["id"],
                "display_name": store.get_localized_item_name(c_item["id"], eff_loc)[0],
                "price": need,
                "full_price": c_cost,
                "icon": c_item.get("icon") or "",
            })

    remaining = max(0, total_cost - matched_value)
    if current_gold is None:
        if is_en:
            hint = f"Total {total_cost}g" if matched_value == 0 else f"Owned {matched_value}g · {remaining}g left"
        else:
            hint = f"总价 {total_cost}g" if matched_value == 0 else f"已凑 {matched_value}g · 还差 {remaining}g"
        return {
            "total_cost": total_cost,
            "owned_value": matched_value,
            "remaining_gold": remaining,
            "affordable_now": False,
            "affordable_components": [],
            "gold_hint": hint,
        }

    if current_gold >= remaining:
        return {
            "total_cost": total_cost,
            "owned_value": matched_value,
            "remaining_gold": remaining,
            "affordable_now": True,
            "affordable_components": [],
            "gold_hint": (
                f"💰 Ready to buy ({current_gold}g / {remaining}g)!"
                if is_en
                else f"💰 金币足够（当前 {current_gold}g / 需 {remaining}g），回城可直接合成！"
            ),
        }

    missing_direct.sort(key=lambda x: x["price"], reverse=True)
    affordable_comps = [c for c in missing_direct if c["price"] <= current_gold][:2]
    shortfall = remaining - current_gold
    if affordable_comps:
        best_c = affordable_comps[0]
        hint = (
            f"Buy {best_c['display_name']} ({best_c['price']}g) · {shortfall}g left"
            if is_en
            else f"可先买【{best_c['display_name']}】({best_c['price']}g)，合大件还差 {shortfall}g"
        )
    else:
        hint = (
            f"{shortfall}g away ({current_gold}g)"
            if is_en
            else f"距合成还差 {shortfall}g（当前 {current_gold}g）"
        )

    return {
        "total_cost": total_cost,
        "owned_value": matched_value,
        "remaining_gold": remaining,
        "affordable_now": False,
        "affordable_components": affordable_comps,
        "gold_hint": hint,
    }


def _extract_destiny_items(
    store: DataStore,
    hero_id: str,
    picked_augment_ids: list[str],
    locale: str,
) -> dict[str, dict[str, Any]]:
    """Query `hero_augment_items.json` for strong augment->item net win-rate lifts."""
    hero_map = store.destiny_items.get(hero_id)
    if not isinstance(hero_map, dict) or not picked_augment_ids:
        return {}

    best_by_item: dict[str, dict[str, Any]] = {}
    for aid in picked_augment_ids:
        aug_entry = hero_map.get(str(aid))
        if not isinstance(aug_entry, dict):
            continue
        aug_obj = store.augments.get(str(aid)) or {}
        if locale == "zh_TW":
            aug_name = aug_obj.get("name_tw") or aug_obj.get("name_my") or aug_obj.get("name_cn") or str(aid)
        elif locale == "zh_CN":
            aug_name = aug_obj.get("name_cn") or str(aid)
        elif locale == "en_US":
            aug_name = aug_obj.get("name_en") or aug_obj.get("name_cn") or str(aid)
        else:
            aug_name = aug_obj.get("name_my") or aug_obj.get("name_cn") or str(aid)

        for row in aug_entry.get("items") or []:
            if not isinstance(row, dict) or not row.get("item"):
                continue
            iid = str(row["item"])
            games = int(row.get("games") or 0)
            wins = int(row.get("wins") or 0)
            if games < DESTINY_MIN_GAMES:
                continue
            ctrl = row.get("control") or {}
            c_games = int(ctrl.get("games") or 0)
            c_wins = int(ctrl.get("wins") or 0)
            if c_games <= 0:
                continue
            ctrl_wr = c_wins / c_games
            item_wr = (wins + DESTINY_PRIOR_K * ctrl_wr) / (games + DESTINY_PRIOR_K)
            lift = item_wr - ctrl_wr
            if lift < DESTINY_MIN_LIFT:
                continue

            prev = best_by_item.get(iid)
            if prev is None or lift > prev["lift"]:
                best_by_item[iid] = {
                    "item_id": iid,
                    "augment_id": str(aid),
                    "augment_name": aug_name,
                    "lift": lift,
                    "item_wr": item_wr,
                    "games": games,
                }
    return best_by_item


def _recommend_boots(
    store: DataStore,
    hero: dict[str, Any],
    owned_boots_ids: list[str],
    enemy_hard_cc_count: int,
    enemy_ad_share: float,
    enemy_ap_share: float,
    style_hint: str,
    locale: str,
    ui_lang: str = "zh",
) -> dict[str, Any]:
    is_en = ui_lang == "en"
    eff_loc = "en_US" if is_en else locale
    completed_owned = [b for b in owned_boots_ids if normalize_item_id(b) != BASE_BOOT_ID]
    if completed_owned:
        bid = completed_owned[0]
        return {
            "owned": True,
            "item": _format_item_ref(store, bid, eff_loc),
            "reason": "Completed boots owned" if is_en else "已购入成鞋",
        }

    is_ap = hero.get("damage_type") == "AP" or "AP" in style_hint
    is_tank = bool(hero.get("is_tank")) or ("Tank" in style_hint) or ("坦克" in style_hint)
    is_adc = "marksman" in (hero.get("tags") or []) or style_hint in ("暴击输出", "特效攻速", "Crit", "On-Hit")
    is_enchanter = "enchanter" in (hero.get("tags") or []) or style_hint in ("辅助增益", "Enchanter")

    if enemy_hard_cc_count >= 3 and (not is_enchanter):
        pick_id = "3111"
        reason = (
            f"Enemy has {enemy_hard_cc_count} hard CC — Tenacity essential"
            if is_en
            else f"敌方 {enemy_hard_cc_count} 名硬控，水银鞋补韧性防秒"
        )
    elif enemy_ad_share >= 0.68 and (is_tank or "bruiser" in (hero.get("tags") or []) or not is_adc):
        pick_id = "3047"
        reason = (
            f"Enemy AD threat at {enemy_ad_share:.0%} — best armor value"
            if is_en
            else f"敌方物理威胁达 {enemy_ad_share:.0%}，铁板靴减伤性价比最高"
        )
    elif enemy_ap_share >= 0.68 and enemy_hard_cc_count >= 2:
        pick_id = "3111"
        reason = (
            f"Enemy AP threat at {enemy_ap_share:.0%} with CC"
            if is_en
            else f"敌方魔法威胁达 {enemy_ap_share:.0%} 且带硬控，水银鞋优先"
        )
    elif is_enchanter:
        pick_id = "3158"
        reason = "Haste boots speed up shields & heals" if is_en else "辅助优先冷却鞋加快技能与保护循环"
    elif is_ap:
        pick_id = "3020"
        reason = "Magic pen boots boost early spell burst" if is_en else "法师常规法穿鞋提升前期技能爆发"
    elif is_adc:
        pick_id = "3006"
        reason = "Attack speed boots for smooth DPS & kiting" if is_en else "射手攻速鞋平滑输出与拉扯手感"
    elif is_tank:
        if enemy_ap_share >= 0.45:
            pick_id = "3111"
            reason = "Standard Tenacity boots for tank engage" if is_en else "坦克常规水银鞋抗控进场"
        else:
            pick_id = "3047"
            reason = "Standard armor boots vs physical threat" if is_en else "坦克常规铁板靴扛物理伤害"
    else:
        pick_id = "3158"
        reason = "High-value haste boots for caster kits" if is_en else "技能型英雄冷却鞋通用收益高"

    if pick_id not in STANDARD_BOOTS:
        pick_id = "3158"

    return {
        "owned": False,
        "item": _format_item_ref(store, pick_id, eff_loc),
        "reason": reason,
    }


def _hero_item_stat(
    store: DataStore,
    hero_id: str,
    item_id: str,
    hero_wr: float,
) -> tuple[float | None, int, bool]:
    """Return (smoothed_wr_or_None, games, passes_guardrail)."""
    hmap = store.hero_items.get(hero_id)
    if not isinstance(hmap, dict) or not hmap:
        return None, 0, True
    row = hmap.get(str(item_id)) or hmap.get(normalize_item_id(item_id))
    if not isinstance(row, dict):
        return None, 0, False
    games = int(row.get("games") or 0)
    wins = int(row.get("wins") or 0)
    if games <= 0:
        return None, 0, False
    smoothed = (wins + HERO_ITEM_PRIOR_K * hero_wr) / (games + HERO_ITEM_PRIOR_K)
    passes = (games >= HERO_ITEM_MIN_GAMES) and (smoothed >= hero_wr - HERO_ITEM_MAX_DROP)
    return smoothed, games, passes


def recommend_items(
    store: DataStore,
    my_hero_id: str | None,
    ally_ids: list[str] | None = None,
    enemy_ids: list[str] | None = None,
    picked_augment_ids: list[str] | None = None,
    live_match: dict[str, Any] | None = None,
    band: str = "all",
    client_locale: str = "zh_MY",
    ui_lang: str = "zh",
) -> dict[str, Any]:
    """Compute real-time dynamic item build recommendations (Plan A)."""
    is_en = ui_lang == "en"
    eff_locale = "en_US" if is_en else client_locale
    resolved_hero = store.resolve_hero_id(my_hero_id) or str(my_hero_id or "222")
    hero_obj = store.heroes.get(resolved_hero) or next(iter(store.heroes.values()))
    h_sum, _, _ = store.get_hero_band_stats(resolved_hero, band=band)
    hero_wr = float(h_sum.get("win_rate") or hero_obj.get("win_rate") or 0.50)

    picked_augs = [str(a) for a in (picked_augment_ids or []) if str(a) in store.augments]
    comp_ctx = analyze_team_comp(store, resolved_hero, ally_ids, enemy_ids, picked_augs, ui_lang=ui_lang)
    allies_static: list[dict[str, Any]] = comp_ctx["allies"]
    enemies_static: list[dict[str, Any]] = comp_ctx["enemies"]

    is_live = bool(live_match and live_match.get("in_game"))
    current_gold: int | None = None
    self_live: dict[str, Any] | None = None
    allies_live: list[dict[str, Any]] = []
    enemies_live: list[dict[str, Any]] = []

    if is_live and live_match is not None:
        current_gold = int(live_match.get("current_gold") or 0)
        self_live = live_match.get("self")
        allies_live = [p for p in (live_match.get("allies") or []) if isinstance(p, dict)]
        enemies_live = [p for p in (live_match.get("enemies") or []) if isinstance(p, dict)]

    # --- Layer 1: Inventory parsing & Route locking ---
    owned_completed_ids: list[str] = []
    owned_boot_ids: list[str] = []
    owned_component_ids: list[str] = []
    inventory_slots: list[dict[str, Any]] = []

    if self_live:
        for raw_it in self_live.get("items") or []:
            iid = str(raw_it.get("id") or "")
            if not iid or normalize_item_id(iid) in CONSUMABLE_OR_TRINKET_IDS:
                continue
            it_meta = store.resolve_item(iid)
            ref = _format_item_ref(store, iid, eff_locale)
            ref["slot"] = int(raw_it.get("slot") or 0)
            if it_meta.get("is_boot") or normalize_item_id(iid) in ALL_BOOTS_IDS:
                owned_boot_ids.append(iid)
                ref["kind"] = "boot"
            elif it_meta.get("is_completed") or int(it_meta.get("price_total") or 0) >= 2200:
                owned_completed_ids.append(iid)
                ref["kind"] = "completed"
            else:
                owned_component_ids.append(iid)
                ref["kind"] = "component"
            inventory_slots.append(ref)

    owned_completed_set = set(owned_completed_ids)
    owned_norm_set = {normalize_item_id(x) for x in owned_completed_ids}

    raw_routes = (store.core_builds.get(resolved_hero) or [])[:5]
    locked_route_idx = 0 if raw_routes else -1
    best_match_score = -1.0
    for idx, route in enumerate(raw_routes):
        r_items = [str(x) for x in (route.get("items") or [])]
        overlap = sum(1 for ri in r_items if ri in owned_completed_set or normalize_item_id(ri) in owned_norm_set)
        score = overlap * 10.0 + float(route.get("pick") or 0.0) * 2.0 + float(route.get("win") or 0.5)
        if owned_completed_ids:
            if overlap > 0 and score > best_match_score:
                best_match_score = score
                locked_route_idx = idx
        elif idx == 0:
            best_match_score = score
            locked_route_idx = 0

    locked_route = raw_routes[locked_route_idx] if 0 <= locked_route_idx < len(raw_routes) else None
    locked_route_items = [str(x) for x in ((locked_route or {}).get("items") or [])]
    style_seed_items = owned_completed_ids if owned_completed_ids else locked_route_items
    locked_style = infer_build_style_label(style_seed_items, store, ui_lang=ui_lang)

    destiny_map = _extract_destiny_items(store, resolved_hero, picked_augs, eff_locale)

    # --- Layer 2: Static + Live Dynamic Threat & Counter Diagnostics ---
    diagnostics: list[dict[str, str]] = []
    tag_adjustments: dict[str, tuple[float, str]] = {}

    def _boost_tag(tag: str, delta: float, reason: str) -> None:
        prev = tag_adjustments.get(tag)
        if prev is None or abs(delta) > abs(prev[0]):
            tag_adjustments[tag] = (delta, reason)

    enemy_hard_cc_count = sum(1 for h in enemies_static if "hard_cc" in (h.get("tags") or []))
    enemy_sustain_count = sum(1 for h in enemies_static if "sustain_shield" in (h.get("tags") or []))
    enemy_tank_count = sum(1 for h in enemies_static if h.get("is_tank"))
    enemy_frontline_count = sum(1 for h in enemies_static if "frontline" in (h.get("tags") or []))

    enemy_ad_weight = 0.0
    enemy_ap_weight = 0.0
    off_meta_notes: list[str] = []
    fed_carries: list[dict[str, Any]] = []
    enemy_armor_stackers: list[str] = []
    enemy_mr_stackers: list[str] = []
    enemy_hp_stackers: list[str] = []
    enemy_item_sustain_count = 0

    if is_live and enemies_live:
        for ep in enemies_live:
            ehid = ep.get("hero_id")
            e_hero = store.heroes.get(str(ehid)) or {}
            e_name = (e_hero.get("name_en") if is_en else e_hero.get("name_cn")) or str(ehid)
            e_static_dt = e_hero.get("damage_type", "Mixed")
            scores = ep.get("scores") or {}
            kills = int(scores.get("kills") or 0)
            deaths = int(scores.get("deaths") or 0)
            level = int(ep.get("level") or 3)
            threat_w = _clamp(1.0 + 0.14 * (kills - deaths) + 0.06 * kills + 0.03 * max(0, level - 3), 0.6, 3.2)

            ad_prof = 0.0
            ap_prof = 0.0
            ar_prof = 0.0
            mr_prof = 0.0
            hp_prof = 0.0
            has_sustain_it = False
            for raw_it in ep.get("items") or []:
                it_meta = store.resolve_item(raw_it.get("id") or "")
                prof = estimate_item_profile(it_meta)
                ad_prof += prof["ad"]
                ap_prof += prof["ap"]
                ar_prof += prof["armor"]
                mr_prof += prof["mr"]
                hp_prof += prof["hp"]
                if "sustain_shield" in classify_item_tags(it_meta):
                    has_sustain_it = True

            s_ad = 1.0 if e_static_dt == "AD" else (0.5 if e_static_dt == "Mixed" else 0.0)
            s_ap = 1.0 if e_static_dt == "AP" else (0.5 if e_static_dt == "Mixed" else 0.0)

            off_total = ad_prof + ap_prof
            if off_total >= 1.2:
                i_ad = ad_prof / off_total
                i_ap = ap_prof / off_total
                blended_ad = 0.80 * i_ad + 0.20 * s_ad
                blended_ap = 0.80 * i_ap + 0.20 * s_ap
                if e_hero.get("is_tank") and i_ap >= 0.72 and ap_prof >= 1.5:
                    off_meta_notes.append(f"{e_name} building full AP" if is_en else f"{e_name} 走纯 AP 输出")
                elif e_static_dt == "AD" and i_ap >= 0.72 and ap_prof >= 1.8:
                    off_meta_notes.append(f"{e_name} pivoted to AP" if is_en else f"{e_name} 转 AP 出装")
                elif e_static_dt == "AP" and i_ad >= 0.72 and ad_prof >= 1.8:
                    off_meta_notes.append(f"{e_name} pivoted to AD" if is_en else f"{e_name} 转 AD 出装")
            else:
                blended_ad, blended_ap = s_ad, s_ap

            enemy_ad_weight += threat_w * blended_ad
            enemy_ap_weight += threat_w * blended_ap

            if kills >= 6 and (kills - deaths) >= 4:
                dom_dmg = "AP" if blended_ap >= 0.6 else ("AD" if blended_ad >= 0.6 else "Mixed")
                fed_carries.append({"name": e_name, "kda": f"{kills}-{deaths}", "dmg": dom_dmg})

            if ar_prof >= 1.0:
                enemy_armor_stackers.append(e_name)
            if mr_prof >= 1.0:
                enemy_mr_stackers.append(e_name)
            if hp_prof >= 2.2:
                enemy_hp_stackers.append(e_name)
            if has_sustain_it:
                enemy_item_sustain_count += 1
    else:
        for eh in enemies_static:
            dt = eh.get("damage_type", "Mixed")
            if dt == "AD":
                enemy_ad_weight += 1.0
            elif dt == "AP":
                enemy_ap_weight += 1.0
            else:
                enemy_ad_weight += 0.5
                enemy_ap_weight += 0.5

    total_e_w = enemy_ad_weight + enemy_ap_weight
    enemy_ad_share = (enemy_ad_weight / total_e_w) if total_e_w > 0 else 0.5
    enemy_ap_share = (enemy_ap_weight / total_e_w) if total_e_w > 0 else 0.5

    for note in off_meta_notes[:2]:
        diagnostics.append({
            "kind": "off_meta",
            "tone": "danger",
            "title": "Off-Meta Build Detected" if is_en else "识破非传统出装",
            "detail": note,
        })

    if enemy_ap_share >= 0.68:
        diagnostics.append({
            "kind": "threat_ap",
            "tone": "warn",
            "title": f"Enemy AP Threat {enemy_ap_share:.0%}" if is_en else f"敌方 AP 威胁 {enemy_ap_share:.0%}",
            "detail": "MR items (Banshee/Maw) gain value" if is_en else "魔抗装/女妖/饮魔刀收益提升",
        })
        _boost_tag("defense_mr", 0.022, f"Enemy AP threat {enemy_ap_share:.0%}" if is_en else f"敌方 AP 威胁占比 {enemy_ap_share:.0%}")
    elif enemy_ad_share >= 0.68:
        diagnostics.append({
            "kind": "threat_ad",
            "tone": "warn",
            "title": f"Enemy AD Threat {enemy_ad_share:.0%}" if is_en else f"敌方 AD 威胁 {enemy_ad_share:.0%}",
            "detail": "Armor items (Zhonya/DD) gain value" if is_en else "护甲装/金身/死舞收益提升",
        })
        _boost_tag("defense_armor", 0.022, f"Enemy AD threat {enemy_ad_share:.0%}" if is_en else f"敌方 AD 威胁占比 {enemy_ad_share:.0%}")

    for fc in fed_carries[:2]:
        dmg_txt = ("magic" if fc["dmg"] == "AP" else ("physical" if fc["dmg"] == "AD" else "mixed")) if is_en else ("魔法" if fc["dmg"] == "AP" else ("物理" if fc["dmg"] == "AD" else "混合"))
        diagnostics.append({
            "kind": "fed_carry",
            "tone": "danger",
            "title": (f"Fed Carry: {fc['name']} ({fc['kda']})" if is_en else f"敌方核心超神：{fc['name']} ({fc['kda']})"),
            "detail": (f"High {dmg_txt} burst — prioritize safety" if is_en else f"{dmg_txt}爆发极高，保命/针对防装优先级上升"),
        })
        _boost_tag("anti_burst", 0.020, f"Vs fed {fc['name']} ({fc['kda']})" if is_en else f"防范超神 {fc['name']} ({fc['kda']})")
        if fc["dmg"] == "AP":
            _boost_tag("defense_mr", 0.024, f"Vs fed AP {fc['name']}" if is_en else f"防范超神 AP {fc['name']}")
        elif fc["dmg"] == "AD":
            _boost_tag("defense_armor", 0.024, f"Vs fed AD {fc['name']}" if is_en else f"防范超神 AD {fc['name']}")

    if len(enemy_armor_stackers) >= 2:
        names = "/".join(enemy_armor_stackers[:3])
        diagnostics.append({
            "kind": "armor_stack",
            "tone": "warn",
            "title": f"{len(enemy_armor_stackers)} Enemies Stacking Armor" if is_en else f"敌方 {len(enemy_armor_stackers)} 人堆护甲",
            "detail": f"{names} — build % armor pen early" if is_en else f"{names} 已出护甲装，建议提前百分比穿甲",
        })
        _boost_tag("armor_pen_pct", 0.028, f"Enemy armor ({names}) — early pen" if is_en else f"敌方堆甲 ({names})，提前穿甲")
    elif not is_live and (enemy_tank_count >= 2 or enemy_frontline_count >= 3):
        cnt = max(enemy_tank_count, enemy_frontline_count)
        _boost_tag("armor_pen_pct", 0.020, f"Heavy frontline ({cnt})" if is_en else f"敌方多前排 ({cnt}人)")

    if len(enemy_mr_stackers) >= 2:
        names = "/".join(enemy_mr_stackers[:3])
        diagnostics.append({
            "kind": "mr_stack",
            "tone": "warn",
            "title": f"{len(enemy_mr_stackers)} Enemies Stacking MR" if is_en else f"敌方 {len(enemy_mr_stackers)} 人堆魔抗",
            "detail": f"{names} — build % magic pen early" if is_en else f"{names} 已出魔抗装，建议提前法穿",
        })
        _boost_tag("magic_pen_pct", 0.028, f"Enemy MR ({names}) — early pen" if is_en else f"敌方堆魔抗 ({names})，提前法穿")
    elif not is_live and (enemy_tank_count >= 2 or enemy_frontline_count >= 3):
        cnt = max(enemy_tank_count, enemy_frontline_count)
        _boost_tag("magic_pen_pct", 0.020, f"Heavy frontline ({cnt})" if is_en else f"敌方多前排 ({cnt}人)")

    if len(enemy_hp_stackers) >= 2:
        names = "/".join(enemy_hp_stackers[:3])
        diagnostics.append({
            "kind": "hp_stack",
            "tone": "warn",
            "title": f"{len(enemy_hp_stackers)} Enemies Stacking HP" if is_en else f"敌方 {len(enemy_hp_stackers)} 人堆高血量",
            "detail": f"{names} — % HP / burn items excel" if is_en else f"{names} 血量极厚，百分比伤害/灼烧收益飙升",
        })
        _boost_tag("anti_tank_hp", 0.024, f"Counters HP stackers ({names})" if is_en else f"克制高血量 ({names})")
    elif not is_live and enemy_tank_count >= 2:
        _boost_tag("anti_tank_hp", 0.016, "Enemy tanks: % HP dmg high value" if is_en else "敌方多坦，打坦百分比装收益高")

    allies_with_gw: list[str] = []
    if is_live and allies_live:
        for ap in allies_live:
            ah_obj = store.heroes.get(str(ap.get("hero_id"))) or {}
            ah_name = (ah_obj.get("name_en") if is_en else ah_obj.get("name_cn")) or str(ap.get("hero_id"))
            if any(normalize_item_id(it.get("id") or "") in GW_ALL for it in (ap.get("items") or [])):
                allies_with_gw.append(ah_name)

    self_has_gw = any(normalize_item_id(x) in GW_ALL for x in (owned_completed_ids + owned_component_ids))
    effective_sustain = max(enemy_sustain_count, enemy_item_sustain_count)
    if effective_sustain >= 2:
        if allies_with_gw and effective_sustain < 4:
            gw_names = "/".join(allies_with_gw[:2])
            diagnostics.append({
                "kind": "ally_has_gw",
                "tone": "good",
                "title": "Ally Has Anti-Heal" if is_en else "队友已出重伤",
                "detail": f"{gw_names} holds Grievous Wounds — save a slot" if is_en else f"{gw_names} 已持有重伤，可省格子补输出",
            })
            _boost_tag("grievous_wounds", -0.030, f"Ally ({gw_names}) has GW — save slot" if is_en else f"队友({gw_names})已出重伤，省格补输出")
        elif not self_has_gw:
            diagnostics.append({
                "kind": "need_gw",
                "tone": "warn",
                "title": f"High Enemy Sustain ({effective_sustain})" if is_en else f"敌方高回复/护盾 ({effective_sustain}人)",
                "detail": "No ally GW yet — pick up anti-heal/shield" if is_en else "己方暂无重伤，建议补重伤小件/成装或破盾",
            })
            _boost_tag("grievous_wounds", 0.026, f"Vs enemy sustain ({effective_sustain})" if is_en else f"针对敌方高回复 ({effective_sustain}人)")
            _boost_tag("anti_shield", 0.014, "Counters enemy shields" if is_en else "克制敌方护盾续航")

    if len(destiny_map) > 0:
        diagnostics.append({
            "kind": "destiny_ready",
            "tone": "good",
            "title": f"{len(destiny_map)} Destiny Item(s) Active" if is_en else f"已触发 {len(destiny_map)} 件海克斯天命装",
            "detail": "Significant net WR lift with your augments" if is_en else "与已拿海克斯存在显著净胜率增益",
        })

    # --- Boots ---
    boots_rec = _recommend_boots(
        store=store,
        hero=hero_obj,
        owned_boots_ids=owned_boot_ids,
        enemy_hard_cc_count=enemy_hard_cc_count,
        enemy_ad_share=enemy_ad_share,
        enemy_ap_share=enemy_ap_share,
        style_hint=locked_style,
        locale=eff_locale,
        ui_lang=ui_lang,
    )

    # --- Layer 3: Candidate scoring, Hero suitability guardrail & Exclusivity ---
    candidates_raw: dict[str, dict[str, Any]] = {}

    def _ensure_cand(iid: str) -> dict[str, Any]:
        if iid not in candidates_raw:
            candidates_raw[iid] = {
                "id": iid,
                "score": 0.0,
                "is_core": False,
                "is_destiny": False,
                "destiny_lift": 0.0,
                "destiny_augment_name": "",
                "reasons": [],
            }
        return candidates_raw[iid]

    next_core_step = 0
    for step_idx, ri in enumerate(locked_route_items):
        if conflicts_with_owned(ri, owned_completed_set):
            continue
        c = _ensure_cand(ri)
        c["is_core"] = True
        order_bonus = max(0.0, 0.026 - next_core_step * 0.009)
        next_core_step += 1
        c["score"] += order_bonus
        c["reasons"].append(
            f"Locked {locked_style} core #{step_idx + 1}"
            if is_en
            else f"锁定【{locked_style}】核心第 {step_idx + 1} 件"
        )

    for route in raw_routes[:3]:
        pick_r = float(route.get("pick") or 0.0)
        for ri in route.get("items") or []:
            sri = str(ri)
            if conflicts_with_owned(sri, owned_completed_set):
                continue
            c = _ensure_cand(sri)
            if not c["is_core"]:
                c["is_core"] = True
                c["score"] += _clamp(0.010 + pick_r * 0.15, 0.010, 0.019)
                c["reasons"].append("Top meta core option" if is_en else "主流高胜率路线备选")

    for iid, d_info in destiny_map.items():
        if conflicts_with_owned(iid, owned_completed_set):
            continue
        c = _ensure_cand(iid)
        c["is_destiny"] = True
        c["destiny_lift"] = round(float(d_info["lift"]), 4)
        c["destiny_augment_name"] = d_info["augment_name"]
        c["score"] += _clamp(d_info["lift"] * 1.4, 0.018, 0.048)
        c["reasons"].append(
            f"Destiny with [{d_info['augment_name']}] +{d_info['lift']:.1%}"
            if is_en
            else f"与【{d_info['augment_name']}】天命联动 +{d_info['lift']:.1%}"
        )

    hero_dmg_type = hero_obj.get("damage_type", "Mixed")
    for cid in CURATED_COUNTER_POOL:
        if conflicts_with_owned(cid, owned_completed_set):
            continue
        c_meta = store.resolve_item(cid)
        c_tags = classify_item_tags(c_meta)
        if not store.hero_items.get(resolved_hero):
            if hero_dmg_type == "AP" and "ad_offense" in c_tags and "ap_offense" not in c_tags and "tank" not in c_tags:
                continue
            if hero_dmg_type == "AD" and "ap_offense" in c_tags and "ad_offense" not in c_tags and cid not in ("3157", "3102"):
                continue
        if any(t in tag_adjustments for t in c_tags) or cid in candidates_raw:
            _ensure_cand(cid)

    scored_candidates: list[dict[str, Any]] = []
    for iid, info in candidates_raw.items():
        if conflicts_with_owned(iid, owned_completed_set):
            continue
        it_meta = store.resolve_item(iid)
        if it_meta.get("is_boot") or normalize_item_id(iid) in ALL_BOOTS_IDS:
            continue

        smoothed_wr, games, passes_guardrail = _hero_item_stat(store, resolved_hero, iid, hero_wr)
        if (not info["is_core"]) and (not info["is_destiny"]) and (not passes_guardrail):
            continue

        tags = classify_item_tags(it_meta)
        total_score = info["score"]
        reasons = list(info["reasons"])

        if smoothed_wr is not None:
            wr_delta = _clamp(smoothed_wr - hero_wr, -0.04, 0.04)
            total_score += wr_delta * 0.65

        for t, (adj, adj_reason) in tag_adjustments.items():
            if t in tags:
                if t == "grievous_wounds" and adj < 0 and normalize_item_id(iid) not in GW_COMPLETED:
                    continue
                total_score += adj
                if adj_reason not in reasons:
                    reasons.append(adj_reason)

        gold_plan = _compute_gold_plan(store, iid, owned_component_ids, current_gold, eff_locale, ui_lang=ui_lang)
        ref = _format_item_ref(store, iid, eff_locale)
        scored_candidates.append({
            **ref,
            "score": round(total_score, 4),
            "win_rate": round(smoothed_wr, 4) if smoothed_wr is not None else None,
            "games": games,
            "is_core": info["is_core"],
            "is_destiny": info["is_destiny"],
            "destiny_lift": info["destiny_lift"],
            "destiny_augment_name": info["destiny_augment_name"],
            "tags": sorted(tags),
            "reasons": reasons[:3],
            "gold": gold_plan,
        })

    scored_candidates.sort(key=lambda x: (x["score"], x["is_destiny"], x["is_core"]), reverse=True)

    next_primary = scored_candidates[0] if scored_candidates else None
    situational: list[dict[str, Any]] = []
    if next_primary:
        primary_groups = set(next_primary.get("tags") or [])
        for cand in scored_candidates[1:]:
            if len(situational) >= 2:
                break
            is_distinct = (
                cand["is_destiny"]
                or any(t in tag_adjustments and tag_adjustments[t][0] > 0 for t in cand["tags"])
                or not primary_groups.issuperset(set(cand["tags"]))
            )
            if is_distinct:
                situational.append(cand)
        if not situational and len(scored_candidates) > 1:
            situational = scored_candidates[1:3]

    core_routes_out: list[dict[str, Any]] = []
    for idx, route in enumerate(raw_routes[:3]):
        items_resolved = [
            _format_item_ref(store, iid, eff_locale)
            for iid in (route.get("items") or [])
        ]
        core_routes_out.append({
            "items": items_resolved,
            "win_rate": round(float(route.get("win", 0.0)), 4),
            "pick_rate": round(float(route.get("pick", 0.0)), 4),
            "games": int(route.get("games", 0)),
            "is_locked": idx == locked_route_idx,
            "style_label": infer_build_style_label([str(x) for x in (route.get("items") or [])], store, ui_lang=ui_lang),
        })

    # Compact legal candidate pool for the Cloud AI advisor (prevents hallucinated items!)
    ai_candidates = [
        {
            "id": c["id"],
            "name": c["display_name"],
            "name_en": c["name_en"],
            "price": c["price_total"],
            "win_rate": c["win_rate"],
            "games": c["games"],
            "is_destiny": c["is_destiny"],
            "destiny_augment": c["destiny_augment_name"],
            "reasons": c["reasons"],
        }
        for c in scored_candidates[:8]
    ]

    return {
        "mode": "live" if is_live else "offline_sim",
        "locked_style": locked_style,
        "current_gold": current_gold,
        "self_status": {
            "is_dead": bool(self_live.get("is_dead")) if self_live else False,
            "respawn_timer": float(self_live.get("respawn_timer") or 0.0) if self_live else 0.0,
            "level": int(self_live.get("level") or 0) if self_live else 0,
            "scores": (self_live.get("scores") or {"kills": 0, "deaths": 0, "assists": 0}) if self_live else None,
        },
        "threat_profile": {
            "enemy_ad_share": round(enemy_ad_share, 3),
            "enemy_ap_share": round(enemy_ap_share, 3),
            "armor_stackers": len(enemy_armor_stackers),
            "mr_stackers": len(enemy_mr_stackers),
            "hp_stackers": len(enemy_hp_stackers),
            "ally_has_gw": bool(allies_with_gw),
        },
        "diagnostics": diagnostics,
        "inventory": inventory_slots,
        "boots": boots_rec,
        "next_primary": next_primary,
        "situational": situational,
        "core_routes": core_routes_out,
        "ai_candidates": ai_candidates,
    }
