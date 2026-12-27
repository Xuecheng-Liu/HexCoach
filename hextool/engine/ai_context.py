"""Pure helpers for building grounded AI prompts, cache keys, and snapshot enrichment."""

from __future__ import annotations

from typing import Any

from ..data_store import DataStore
from ..item_tags import estimate_item_profile
from .presets import format_hero_profile, format_item_tags


def completed_item_ids(
    store: DataStore,
    player: dict[str, Any] | None,
    include_boots: bool = False,
) -> tuple[str, ...]:
    """Return sorted IDs of completed items (and optionally boots) for a player."""
    if not player:
        return ()
    out: list[str] = []
    for it in player.get("items") or []:
        iid = str(it.get("id") or "").strip()
        if not iid:
            continue
        meta = store.resolve_item(iid)
        price = int(meta.get("price_total") or 0)
        is_comp = bool(meta.get("is_completed")) or price >= 2000
        is_major_boot = include_boots and bool(meta.get("is_boot")) and price >= 900
        if is_comp or is_major_boot:
            out.append(iid)
    out.sort()
    return tuple(out)


def infer_live_player_build(store: DataStore, player: dict[str, Any], hero: dict[str, Any]) -> str:
    ad = ap = armor = mr = hp = 0.0
    for raw in player.get("items") or []:
        iid = str(raw.get("id") or "")
        if not iid:
            continue
        prof = estimate_item_profile(store.resolve_item(iid))
        ad += prof["ad"]
        ap += prof["ap"]
        armor += prof["armor"]
        mr += prof["mr"]
        hp += prof["hp"]
    if ap >= ad + 0.8 and ap >= 1.2:
        return "AP"
    if ad >= ap + 0.8 and ad >= 1.2:
        return "AD"
    if (armor + mr + hp) >= 2.2 and max(ad, ap) < 1.2:
        return "Tank"
    return str(hero.get("damage_type") or "Mixed")


def count_frontline(store: DataStore, hero_ids: list[str]) -> int:
    count = 0
    for hid in hero_ids:
        h = store.heroes.get(str(hid)) or {}
        if "frontline" in (h.get("tags") or ()):
            count += 1
    return count


def build_ai_item_payload(
    *,
    store: DataStore,
    snap: dict[str, Any],
    live: dict[str, Any] | None,
    my_hero_id: str,
    ally_ids: list[str],
    enemy_ids: list[str],
    picked_ids: list[str],
    is_en: bool,
    eff_loc: str,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """Assemble compact grounded match context, legal IDs, and stable cache key for AI item review."""
    ev = snap.get("evaluation") or {}
    ia = snap.get("item_advice") or {}
    hero = ev.get("hero") or {}
    allies = (ev.get("comp") or {}).get("allies") or []
    enemies = (ev.get("comp") or {}).get("enemies") or []
    picked = (ev.get("comp") or {}).get("picked_augments") or []
    raw_candidates = ia.get("ai_candidates") or []

    def _fmt_major_items(p: dict[str, Any] | None) -> list[str]:
        if not p:
            return []
        return [
            store.get_localized_item_name(iid, eff_loc)[0]
            for iid in completed_item_ids(store, p, include_boots=True)
        ]

    candidates: list[dict[str, Any]] = []
    for c in raw_candidates[:5]:
        cid = c.get("id")
        if not cid:
            continue
        item_meta = store.resolve_item(str(cid))
        item_entry: dict[str, Any] = {
            "id": str(cid),
            "name": c.get("name") or "",
            "price": c.get("price") or 0,
            "wr": c.get("win_rate"),
        }
        item_tags = format_item_tags(item_meta, is_en)
        if item_tags:
            item_entry["tags"] = item_tags
        item_desc = (
            (item_meta.get("desc_en") or item_meta.get("desc_cn") or "")
            if is_en
            else (item_meta.get("desc_cn") or item_meta.get("desc_en") or "")
        )[:120]
        if item_desc:
            item_entry["desc"] = item_desc
        if c.get("is_destiny"):
            item_entry["destiny"] = c.get("destiny_augment") or True
        reasons = list(c.get("reasons") or [])[:2]
        if reasons:
            item_entry["reasons"] = reasons
        candidates.append(item_entry)

    live_allies_summary = []
    live_enemies_summary = []
    fed_candidates: list[tuple[float, dict[str, Any]]] = []
    my_completed: tuple[str, ...] = ()
    ally_key_items: list[tuple[str, list[str]]] = []
    enemy_key_items: list[tuple[str, list[str]]] = []
    if live and live.get("in_game"):
        my_completed = completed_item_ids(store, live.get("self"), include_boots=True)
        for p in live.get("allies") or []:
            h = store.heroes.get(str(p.get("hero_id"))) or {}
            sc = p.get("scores") or {}
            entry: dict[str, Any] = {
                "hero": (h.get("name_en") if is_en else h.get("name_cn")) or p.get("hero_id"),
                "items": _fmt_major_items(p),
            }
            if (sc.get("kills", 0) + sc.get("deaths", 0) + sc.get("assists", 0)) > 0:
                entry["kda"] = f"{sc.get('kills', 0)}-{sc.get('deaths', 0)}-{sc.get('assists', 0)}"
            live_allies_summary.append(entry)
            ally_key_items.append((str(p.get("hero_id") or ""), list(completed_item_ids(store, p, include_boots=False))))
        for p in live.get("enemies") or []:
            h = store.heroes.get(str(p.get("hero_id"))) or {}
            sc = p.get("scores") or {}
            kills = int(sc.get("kills") or 0)
            deaths = int(sc.get("deaths") or 0)
            assists = int(sc.get("assists") or 0)
            build_type = infer_live_player_build(store, p, h)
            items_fmt = _fmt_major_items(p)
            entry = {
                "hero": (h.get("name_en") if is_en else h.get("name_cn")) or p.get("hero_id"),
                "build": build_type,
                "items": items_fmt,
            }
            if (kills + deaths + assists) > 0:
                kda_str = f"{kills}-{deaths}-{assists}"
                entry["kda"] = kda_str
                if kills >= 6 or (kills - deaths) >= 4:
                    fed_candidates.append((
                        kills - 0.5 * deaths,
                        {
                            "hero": entry["hero"],
                            "kda": kda_str,
                            "build": build_type,
                            "items": items_fmt,
                        },
                    ))
            live_enemies_summary.append(entry)
            enemy_key_items.append((str(p.get("hero_id") or ""), list(completed_item_ids(store, p, include_boots=False))))

    fed_candidates.sort(key=lambda x: x[0], reverse=True)
    fed_enemies = [x[1] for x in fed_candidates[:2]]

    raw_gold = ia.get("current_gold")
    gold_bucket = (int(raw_gold) // 500) * 500 if raw_gold is not None else None
    my_inv_major = (
        _fmt_major_items(live.get("self"))
        if (live and live.get("in_game"))
        else [x.get("display_name") for x in (ia.get("inventory") or [])]
    )

    ctx: dict[str, Any] = {
        "mode": ia.get("mode", "offline_sim"),
        "my_hero": hero.get("name_en", "") if is_en else f"{hero.get('name_cn', '')} ({hero.get('name_en', '')})",
        "dmg": hero.get("damage_type", ""),
        "my_profile": format_hero_profile(hero, is_en),
        "ally_frontline": count_frontline(store, ally_ids),
        "enemy_frontline": count_frontline(store, enemy_ids),
        "style": ia.get("locked_style", ""),
        "gold": gold_bucket,
        "my_items": my_inv_major,
        "picked": [
            {
                "name": (a.get("name_en") if is_en else (a.get("name_my") or a.get("name_cn") or a.get("name_en"))),
                "desc": ((a.get("desc_en") or a.get("desc_cn") or "") if is_en else (a.get("desc_cn") or a.get("desc_en") or ""))[:90],
            }
            for a in picked
        ],
        "allies": live_allies_summary if live_allies_summary else [(a.get("name_en") if is_en else a.get("name_cn")) for a in allies],
        "enemies": live_enemies_summary if live_enemies_summary else [(e.get("name_en") if is_en else e.get("name_cn")) for e in enemies],
        "threats": ia.get("threat_profile") or {},
        "diagnostics": [d.get("title") for d in (ia.get("diagnostics") or [])],
        "stat_top": (ia.get("next_primary") or {}).get("id"),
        "candidates": candidates,
    }
    if fed_enemies:
        ctx["fed_enemies"] = fed_enemies
    if live and live.get("in_game"):
        game_time_sec = float(live.get("game_time_sec") or 0.0)
        if game_time_sec > 0:
            ctx["game_min"] = int(round(game_time_sec / 60.0))
        me_sc = (live.get("self") or {}).get("scores") or {}
        if (me_sc.get("kills", 0) + me_sc.get("deaths", 0) + me_sc.get("assists", 0)) > 0:
            ctx["self_kda"] = f"{me_sc.get('kills', 0)}-{me_sc.get('deaths', 0)}-{me_sc.get('assists', 0)}"
    cache_key = {
        "mode": ia.get("mode", "offline_sim"),
        "hero": my_hero_id,
        "style": ia.get("locked_style", ""),
        "picked": picked_ids,
        "my_items": list(my_completed),
        "allies": sorted(ally_key_items) if ally_key_items else sorted(str(a.get("id") or "") for a in allies),
        "enemies": sorted(enemy_key_items) if enemy_key_items else sorted(str(e.get("id") or "") for e in enemies),
        "threats": ia.get("threat_profile") or {},
        "stat_top": (ia.get("next_primary") or {}).get("id"),
    }
    legal_ids = [str(c["id"]) for c in candidates if c.get("id")]
    return ctx, legal_ids, cache_key


def build_ai_augment_payload(
    *,
    store: DataStore,
    snap: dict[str, Any],
    my_hero_id: str,
    ally_ids: list[str],
    enemy_ids: list[str],
    picked_ids: list[str],
    is_en: bool,
) -> tuple[dict[str, Any], list[str], dict[str, Any]]:
    """Assemble compact grounded augment context, legal IDs, and stable cache key."""
    ev = snap.get("evaluation") or {}
    hero = ev.get("hero") or {}
    picked = (ev.get("comp") or {}).get("picked_augments") or []
    cards = ev.get("cards") or []
    diags = (ev.get("comp") or {}).get("diagnostics") or []

    ctx = {
        "my_hero": hero.get("name_en", "") if is_en else f"{hero.get('name_cn', '')} ({hero.get('name_en', '')})",
        "dmg": hero.get("damage_type", ""),
        "my_profile": format_hero_profile(hero, is_en),
        "ally_frontline": count_frontline(store, ally_ids),
        "enemy_frontline": count_frontline(store, enemy_ids),
        "tags": hero.get("tags", []),
        "diags": [d.get("title") for d in diags],
        "picked": [
            {
                "id": a.get("id"),
                "name": (a.get("name_en") if is_en else (a.get("name_my") or a.get("name_cn") or a.get("name_en"))),
                "desc": ((a.get("desc_en") or a.get("desc_cn") or "") if is_en else (a.get("desc_cn") or a.get("desc_en") or ""))[:90],
            }
            for a in picked
        ],
        "candidates": [
            {
                "augment_id": c.get("id"),
                "name": c.get("display_name") or (c.get("name_en") if is_en else c.get("name_cn")),
                "rarity": c.get("rarity"),
                "wr": c.get("final_score"),
                "games": c.get("games"),
                "unseen": bool(c.get("unseen")),
                "desc": ((c.get("desc_en") or c.get("desc_cn") or "") if is_en else (c.get("desc_cn") or c.get("desc_en") or ""))[:110],
            }
            for c in cards
        ],
    }
    legal_ids = [str(c["id"]) for c in cards if c.get("id")]
    cache_key = {
        "hero": my_hero_id,
        "picked": picked_ids,
        "cards": sorted(legal_ids),
    }
    return ctx, legal_ids, cache_key


def enrich_ai_item_advice(
    *,
    ai_advice: dict[str, Any],
    item_advice: dict[str, Any],
    store: DataStore,
    eff_locale: str,
    ui_lang: str,
) -> dict[str, Any]:
    """Attach display name, icon, price, and gold affordability to AI item override without mutating cache."""
    ai_item_slot = ai_advice.get("item")
    if not (isinstance(ai_item_slot, dict) and isinstance(ai_item_slot.get("data"), dict)):
        return ai_advice
    rec_id = str(ai_item_slot["data"].get("recommended_item_id") or "").strip()
    if not rec_id:
        return ai_advice

    meta = store.resolve_item(rec_id)
    disp_name = store.get_localized_item_name(rec_id, eff_locale)[0]
    price_total = int(meta.get("price_total") or 0)
    gold_hint = ""
    affordable_now = False
    matched_entry = None
    np_entry = item_advice.get("next_primary")
    if isinstance(np_entry, dict) and str(np_entry.get("id") or "") == rec_id:
        matched_entry = np_entry
    else:
        for alt in item_advice.get("situational") or []:
            if isinstance(alt, dict) and str(alt.get("id") or "") == rec_id:
                matched_entry = alt
                break
    if matched_entry and isinstance(matched_entry.get("gold"), dict):
        gold_hint = str(matched_entry["gold"].get("gold_hint") or "")
        affordable_now = bool(matched_entry["gold"].get("affordable_now"))
    elif item_advice.get("mode") == "live" and item_advice.get("current_gold") is not None and price_total > 0:
        curr_g = int(item_advice["current_gold"])
        if curr_g >= price_total:
            affordable_now = True
            gold_hint = "Can buy now" if ui_lang == "en" else "可直买"
        else:
            diff = price_total - curr_g
            gold_hint = f"Need {diff}g" if ui_lang == "en" else f"差 {diff}g"

    item_copy = dict(ai_item_slot)
    data_copy = dict(ai_item_slot["data"])
    data_copy["recommended_item"] = {
        "id": rec_id,
        "display_name": disp_name,
        "icon": meta.get("icon", ""),
        "fallback_icon": meta.get("fallback_icon", ""),
        "price_total": price_total,
        "gold_hint": gold_hint,
        "affordable_now": affordable_now,
    }
    item_copy["data"] = data_copy
    out = dict(ai_advice)
    out["item"] = item_copy
    return out
