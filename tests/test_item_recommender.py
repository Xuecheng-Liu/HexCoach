"""Unit tests for Plan A dynamic item build engine & LiveClient:2999 parsing."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from hextool.data_store import DataStore
from hextool.item_recommender import _compute_gold_plan, recommend_items
from hextool.item_tags import conflicts_with_owned, get_exclusive_groups
from hextool.riot_live import RiotLiveConnector


@pytest.fixture(scope="module")
def store() -> DataStore:
    ds = DataStore()
    ds.load_or_sync()
    return ds


def _mock_player(
    hero_alias: str,
    team: str,
    riot_id: str,
    items: list[int],
    kills: int = 1,
    deaths: int = 1,
    assists: int = 2,
    level: int = 11,
    is_dead: bool = False,
    respawn_timer: float = 0.0,
) -> dict:
    return {
        "championName": hero_alias,
        "rawChampionName": f"game_character_displayname_{hero_alias}",
        "team": team,
        "riotId": riot_id,
        "level": level,
        "isDead": is_dead,
        "respawnTimer": respawn_timer,
        "scores": {"kills": kills, "deaths": deaths, "assists": assists},
        "items": [{"itemID": iid, "count": 1, "price": 0, "slot": idx} for idx, iid in enumerate(items)],
    }


def test_exclusive_passive_groups() -> None:
    assert "pct_armor_pen" in get_exclusive_groups("3036")
    assert conflicts_with_owned("3033", {"3036"}) is True
    assert conflicts_with_owned("6694", {"3036"}) is True
    assert conflicts_with_owned("3156", {"3053"}) is True
    assert conflicts_with_owned("6673", {"3053"}) is True
    assert conflicts_with_owned("3031", {"3036"}) is False
    # 6-digit mode prefix still collides with base item ID
    assert conflicts_with_owned("123036", {"3036"}) is True


def test_riot_live_parses_items_scores_dead_and_gold(store: DataStore, monkeypatch: pytest.MonkeyPatch) -> None:
    conn = RiotLiveConnector(store)
    players = [
        _mock_player("Jinx", "ORDER", "Me#NA1", [3031, 3006], kills=5, deaths=2, level=13, is_dead=True, respawn_timer=18.4),
        _mock_player("Lux", "ORDER", "Ally1#NA1", [3916], kills=2, deaths=1, level=12),
        _mock_player("Malphite", "CHAOS", "Enemy1#NA1", [4646, 4645, 3089], kills=9, deaths=1, level=14),
    ]
    active_data = {"riotId": "Me#NA1", "currentGold": 1480.7, "level": 13}

    def _fake_get(url: str, timeout: float = 0.6):
        resp = MagicMock()
        resp.ok = True
        if url.endswith("/playerlist"):
            resp.json.return_value = players
        elif url.endswith("/activeplayer"):
            resp.json.return_value = active_data
        else:
            resp.ok = False
        return resp

    monkeypatch.setattr(conn._session, "get", _fake_get)
    res = conn.poll_live_client()
    assert res is not None
    assert res["phase"] == "InGame"
    lm = res["live_match"]
    assert lm is not None
    assert lm["current_gold"] == 1481
    assert lm["self"]["is_dead"] is True
    assert lm["self"]["respawn_timer"] == 18.4
    assert lm["self"]["scores"]["kills"] == 5
    assert [it["id"] for it in lm["self"]["items"]] == ["3031", "3006"]
    assert lm["allies"][0]["items"][0]["id"] == "3916"
    assert lm["enemies"][0]["scores"]["kills"] == 9


def test_off_meta_ap_tank_and_ally_gw_dedup(store: DataStore) -> None:
    jinx = store.resolve_hero_id("Jinx")
    lux = store.resolve_hero_id("Lux")
    malph = store.resolve_hero_id("Malphite")
    mundo = store.resolve_hero_id("DrMundo")
    swain = store.resolve_hero_id("Swain")
    assert all([jinx, lux, malph, mundo, swain])

    live_match = {
        "in_game": True,
        "current_gold": 1350,
        "self": {
            "hero_id": jinx,
            "level": 13,
            "is_dead": True,
            "respawn_timer": 15.0,
            "scores": {"kills": 4, "deaths": 3, "assists": 5},
            "items": [{"id": "3032", "slot": 0}, {"id": "3006", "slot": 1}, {"id": "1038", "slot": 2}],
        },
        "allies": [
            {
                "hero_id": lux,
                "level": 13,
                "scores": {"kills": 2, "deaths": 2, "assists": 8},
                "items": [{"id": "3916", "slot": 0}],  # Oblivion Orb (800g GW component)
            }
        ],
        "enemies": [
            {
                "hero_id": malph,
                "level": 14,
                "scores": {"kills": 10, "deaths": 1, "assists": 2},
                "items": [{"id": "4646", "slot": 0}, {"id": "4645", "slot": 1}, {"id": "3089", "slot": 2}],
            },
            {
                "hero_id": mundo,
                "level": 13,
                "scores": {"kills": 2, "deaths": 3, "assists": 4},
                "items": [{"id": "3084", "slot": 0}, {"id": "3075", "slot": 1}, {"id": "3083", "slot": 2}],
            },
            {
                "hero_id": swain,
                "level": 13,
                "scores": {"kills": 3, "deaths": 3, "assists": 5},
                "items": [{"id": "6653", "slot": 0}, {"id": "3157", "slot": 1}],
            },
        ],
    }

    res = recommend_items(
        store=store,
        my_hero_id=jinx,
        ally_ids=[lux],
        enemy_ids=[malph, mundo, swain],
        live_match=live_match,
    )
    assert res["mode"] == "live"
    diag_kinds = {d["kind"] for d in res["diagnostics"]}
    assert "off_meta" in diag_kinds
    assert "fed_carry" in diag_kinds
    assert "ally_has_gw" in diag_kinds
    assert "armor_stack" in diag_kinds
    assert res["threat_profile"]["enemy_ap_share"] >= 0.70
    assert res["boots"]["owned"] is True
    assert res["next_primary"] is not None
    # Owning 3006 must not recommend another boot; owning no % pen keeps options open
    assert res["next_primary"]["is_boot"] is False


def test_offline_simulation_and_gold_plan(store: DataStore) -> None:
    jinx = store.resolve_hero_id("Jinx")
    enemies = [store.resolve_hero_id(x) for x in ("Sion", "Ornn", "Leona", "DrMundo", "Swain")]
    res = recommend_items(
        store=store,
        my_hero_id=jinx,
        enemy_ids=enemies,
        live_match=None,
    )
    assert res["mode"] == "offline_sim"
    assert res["boots"]["item"]["id"] in ("3006", "3009", "3020", "3047", "3111", "3158")
    assert res["next_primary"] is not None
    assert len(res["core_routes"]) >= 1
    assert len(res["ai_candidates"]) >= 1

    # Verify gold subtraction with owned BF Sword (1038, 1300g) toward Infinity Edge (3031, 3500g)
    gp = _compute_gold_plan(store, "3031", owned_component_ids=["1038"], current_gold=1000, locale="zh_CN")
    if gp["total_cost"] == 3500:
        assert gp["owned_value"] >= 1300
        assert gp["remaining_gold"] <= 2200
        assert gp["affordable_now"] is False
    gp_rich = _compute_gold_plan(store, "3031", owned_component_ids=["1038"], current_gold=4000, locale="zh_CN")
    if gp_rich["total_cost"] > 0:
        assert gp_rich["affordable_now"] is True


def test_destiny_augment_boost_and_hero_guardrail(store: DataStore) -> None:
    # Find any hero + augment pair in hero_augment_items.json with a strong lift
    found_pair = None
    for hid, aug_map in store.destiny_items.items():
        if hid not in store.heroes or not isinstance(aug_map, dict):
            continue
        for aid, entry in aug_map.items():
            if aid not in store.augments or not isinstance(entry, dict):
                continue
            for row in entry.get("items") or []:
                ctrl = row.get("control") or {}
                if row.get("games", 0) >= 800 and ctrl.get("games", 0) >= 1000:
                    lift = (row["wins"] / row["games"]) - (ctrl["wins"] / ctrl["games"])
                    if lift >= 0.025:
                        found_pair = (hid, aid, str(row["item"]))
                        break
            if found_pair:
                break
        if found_pair:
            break

    if found_pair:
        hid, aid, item_id = found_pair
        res = recommend_items(store=store, my_hero_id=hid, picked_augment_ids=[aid])
        cand_ids = {c["id"] for c in res["ai_candidates"]}
        if item_id in cand_ids:
            entry = next(c for c in res["ai_candidates"] if c["id"] == item_id)
            assert entry["is_destiny"] is True

    # Guardrail check: inject a fake terrible hero_items row for BotRK (3153) on Lux
    lux = store.resolve_hero_id("Lux")
    assert lux is not None
    orig = store.hero_items.get(lux)
    try:
        store.hero_items[lux] = {
            "3153": {"games": 500, "wins": 120},  # 24% WR -> must be filtered out!
            "3165": {"games": 5000, "wins": 2650},
        }
        res = recommend_items(
            store=store,
            my_hero_id=lux,
            enemy_ids=[store.resolve_hero_id(x) for x in ("Sion", "Ornn", "DrMundo", "Swain")],
        )
        all_rec_ids = {c["id"] for c in res["ai_candidates"]}
        assert "3153" not in all_rec_ids
    finally:
        if orig is None:
            store.hero_items.pop(lux, None)
        else:
            store.hero_items[lux] = orig


def test_english_item_recommendations(store: DataStore) -> None:
    jinx = store.resolve_hero_id("Jinx")
    enemies = [store.resolve_hero_id(x) for x in ("Sion", "Ornn", "Leona", "DrMundo", "Swain")]
    res = recommend_items(
        store=store,
        my_hero_id=jinx,
        enemy_ids=enemies,
        live_match=None,
        client_locale="en_US",
        ui_lang="en",
    )
    assert res["next_primary"] is not None
    assert res["next_primary"]["sub_name"] == ""
    assert res["boots"]["item"]["sub_name"] == ""
    assert res["boots"]["reason"] and all(ord(ch) < 128 or ch in "—·" for ch in res["boots"]["reason"])
    assert res["locked_style"] in ("Crit", "On-Hit", "Lethality", "Core Build", "Meta Core", "Bruiser", "AP Burst", "AP Burn", "Tank", "Enchanter")
    gp = _compute_gold_plan(store, "3031", owned_component_ids=["1038"], current_gold=1000, locale="en_US", ui_lang="en")
    assert "away" in gp["gold_hint"] or "Buy" in gp["gold_hint"] or "Total" in gp["gold_hint"]
