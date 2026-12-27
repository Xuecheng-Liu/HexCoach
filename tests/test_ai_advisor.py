"""Offline mock unit tests for optional Cloud LLM AIAdvisor & API endpoints."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests
from fastapi.testclient import TestClient

from hextool.ai_advisor import AIAdvisor, estimate_cost_usd
from hextool.data_store import DataStore
from hextool.server import AppController, create_app


@pytest.fixture(scope="module")
def store() -> DataStore:
    ds = DataStore()
    ds.load_or_sync()
    return ds


def _wait_not_loading(advisor: AIAdvisor, kind: str = "item", timeout: float = 3.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = advisor.get_snapshot_payload()[kind]
        if snap["status"] != "loading":
            return snap
        time.sleep(0.03)
    return advisor.get_snapshot_payload()[kind]


def test_config_masking_and_partial_update(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("HEXCOACH_AI_ENABLED", "HEXCOACH_AI_PROVIDER", "HEXCOACH_AI_MODEL", "HEXCOACH_AI_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    cfg_path = tmp_path / "ai_config.json"
    adv = AIAdvisor(config_path=cfg_path)
    pub0 = adv.get_public_config()
    assert pub0["enabled"] is False
    assert pub0["has_api_key"] is False
    assert pub0["model"] == "gemini-3.5-flash-lite"
    assert pub0["augment_auto_mode"] == "smart"
    assert "api_key" not in pub0

    pub1 = adv.update_config({"enabled": True, "provider": "gemini", "api_key": "AIzaSySecretTestKey9876"})
    assert pub1["ready"] is True
    assert pub1["has_api_key"] is True
    assert "SecretTestKey" not in pub1["api_key_masked"]
    assert "api_key" not in pub1

    # Partial update without api_key preserves saved key and updates augment_auto_mode
    pub2 = adv.update_config({"model": "gemini-helium", "augment_auto_mode": "once_per_round"})
    assert pub2["has_api_key"] is True
    assert pub2["model"] == "gemini-helium"
    assert pub2["augment_auto_mode"] == "once_per_round"

    # Clear key explicitly
    pub3 = adv.update_config({"clear_api_key": True})
    assert pub3["has_api_key"] is False
    assert pub3["ready"] is False


def test_gemini_interactions_payload_and_whitelist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    adv.update_config({"enabled": True, "provider": "gemini", "model": "gemini-helium", "api_key": "test-gem-key"})

    captured = {}

    def _fake_post(url: str, headers: dict, json: dict, timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        captured["body"] = json
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        # Return an illegal hallucinated item ID (999999) to verify whitelist blocking!
        resp.json.return_value = {
            "steps": [
                {"type": "user_input", "content": [{"type": "text", "text": "prompt"}]},
                {
                    "type": "model_output",
                    "content": [{
                        "type": "text",
                        "text": '{"recommended_item_id": "999999", "override_statistical": true, "headline": "转穿透", "reasoning": "敌方全堆甲", "macro_plan": "补穿甲和保命"}',
                    }],
                },
            ]
        }
        return resp

    monkeypatch.setattr(requests, "post", _fake_post)

    submitted = adv.request_item_advice(
        context={"my_hero": "Jinx", "candidates": [{"id": "3036"}]},
        legal_item_ids=["3036", "3031"],
    )
    assert submitted is True
    st = _wait_not_loading(adv, "item")
    assert st["status"] == "ready"
    assert captured["url"].endswith("/interactions")
    assert captured["headers"]["x-goog-api-key"] == "test-gem-key"
    assert captured["body"]["store"] is False
    gen_cfg = captured["body"].get("generation_config", {})
    assert "temperature" not in gen_cfg
    assert gen_cfg.get("thinking_level") == "low"
    assert gen_cfg.get("max_output_tokens", 0) >= 1024
    # Illegal item ID must be sanitized!
    assert st["data"]["recommended_item_id"] is None
    assert st["data"]["override_statistical"] is False
    assert st["data"]["headline"] == "转穿透"

    # Identical fingerprint hits cache without firing a second HTTP request
    submitted_dup = adv.request_item_advice(
        context={"my_hero": "Jinx", "candidates": [{"id": "3036"}]},
        legal_item_ids=["3036", "3031"],
        force=False,
    )
    assert submitted_dup is False

    # Switching ui_lang='en' uses a distinct cache fingerprint and English system prompt
    submitted_en = adv.request_item_advice(
        context={"my_hero": "Jinx", "candidates": [{"id": "3036"}]},
        legal_item_ids=["3036", "3031"],
        force=False,
        ui_lang="en",
    )
    assert submitted_en is True
    st_en = _wait_not_loading(adv, "item")
    assert st_en["status"] == "ready"
    assert "English" in captured["body"]["system_instruction"]


def test_openai_compatible_augment_and_timeout_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    adv.update_config({
        "enabled": True,
        "provider": "openai_compatible",
        "base_url": "https://api.example.com/v1",
        "model": "deepseek-chat",
        "api_key": "sk-test-1234",
    })

    def _fake_openai_post(url: str, headers: dict, json: dict, timeout: float):
        assert url == "https://api.example.com/v1/chat/completions"
        assert headers["Authorization"] == "Bearer sk-test-1234"
        resp = MagicMock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "choices": [{
                "message": {
                    "content": '{"summary": "注意新卡联动", "card_notes": [{"augment_id": "1001", "badge": "强联动", "tone": "good", "note": "搭配高攻速收益高"}, {"augment_id": "FAKE999", "badge": "幻觉", "tone": "danger", "note": "应被拦截"}]}'
                }
            }]
        }
        return resp

    monkeypatch.setattr(requests, "post", _fake_openai_post)
    assert adv.request_augment_advice({"candidates": [{"augment_id": "1001"}]}, ["1001", "1002"]) is True
    st = _wait_not_loading(adv, "augment")
    assert st["status"] == "ready"
    assert len(st["data"]["card_notes"]) == 1
    assert st["data"]["card_notes"][0]["augment_id"] == "1001"

    # Simulate timeout -> degrades silently to error state without throwing
    def _timeout_post(*args, **kwargs):
        raise requests.Timeout("timed out")

    monkeypatch.setattr(requests, "post", _timeout_post)
    assert adv.request_item_advice({"x": 1}, ["3036"], force=True) is True
    st_err = _wait_not_loading(adv, "item")
    assert st_err["status"] == "error"
    assert "timed out" in st_err["error"]


def test_api_endpoints_expose_item_and_ai_advice(store: DataStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    app = create_app(store=store, start_workers=False)
    app.state.controller.ai_advisor = AIAdvisor(
        config_path=tmp_path / "ai_config.json",
        on_update=app.state.controller._on_ai_update,
    )
    client = TestClient(app)

    st = client.get("/api/state").json()
    assert "item_advice" in st
    assert "ai_advice" in st
    assert st["item_advice"]["next_primary"] is not None
    assert st["ai_advice"]["enabled"] is False

    # Saving config never leaks raw key
    upd = client.post("/api/ai/config", json={"enabled": True, "provider": "gemini", "api_key": "AIzaMySecret123456"}).json()
    assert upd["config"]["ready"] is True
    assert "api_key" not in upd["config"]
    assert "Secret123456" not in json.dumps(upd)

    # Analyze while disabled returns 400 cleanly
    client.post("/api/ai/config", json={"enabled": False})
    r_bad = client.post("/api/ai/analyze", json={"scope": "items"})
    assert r_bad.status_code == 400


def test_cache_key_dedup_and_usage_tracking(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    adv.update_config({"enabled": True, "provider": "gemini", "api_key": "test-gem-key"})

    calls = {"n": 0}

    def _fake_post(url: str, headers: dict, json: dict, timeout: float):
        calls["n"] += 1
        resp = MagicMock()
        resp.ok = True
        resp.json.return_value = {
            "usage": {"total_input_tokens": 500, "total_output_tokens": 120},
            "steps": [
                {
                    "type": "model_output",
                    "content": [{
                        "type": "text",
                        "text": '{"recommended_item_id": "3036", "override_statistical": false, "headline": "正常出装", "reasoning": "数据支持", "macro_plan": "补穿甲"}',
                    }],
                }
            ],
        }
        return resp

    monkeypatch.setattr(requests, "post", _fake_post)

    stable_key = {"hero": "222", "picked": [], "my_items": ["3031"]}
    assert adv.request_item_advice({"gold": 1200}, ["3036"], cache_key=stable_key) is True
    assert _wait_not_loading(adv, "item")["status"] == "ready"

    # Passive gold changed in context, but stable cache_key is identical -> cache hit!
    assert adv.request_item_advice({"gold": 1450}, ["3036"], cache_key=stable_key) is False
    assert calls["n"] == 1
    usage = adv.get_public_config()["usage"]
    assert usage["requests"] == 1
    assert usage["cache_hits"] == 1
    assert usage["input_tokens"] == 500
    assert usage["output_tokens"] == 120
    expected_usd = estimate_cost_usd("gemini-3.5-flash-lite", 500, 120)
    assert expected_usd > 0
    assert usage["estimated_usd"] == expected_usd

    # Monthly usage persists across restarts in ai_usage.json
    monthly = adv.get_public_config()["monthly_usage"]
    assert monthly["requests"] == 1
    assert monthly["cache_hits"] == 1
    assert monthly["estimated_usd"] == expected_usd
    assert (tmp_path / "ai_usage.json").is_file()

    adv_reloaded = AIAdvisor(config_path=tmp_path / "ai_config.json")
    monthly_reloaded = adv_reloaded.get_public_config()["monthly_usage"]
    assert monthly_reloaded["requests"] == 1
    assert monthly_reloaded["input_tokens"] == 500
    assert monthly_reloaded["estimated_usd"] == expected_usd


def test_ai_item_enrichment_and_game_time_context(store: DataStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    app = create_app(store=store, start_workers=False)
    ctrl = app.state.controller
    ctrl.ai_advisor = AIAdvisor(config_path=tmp_path / "ai_config.json", on_update=ctrl._on_ai_update)
    ctrl.ai_advisor.update_config({"enabled": True, "provider": "gemini", "api_key": "test-gem-key"})

    jinx = store.resolve_hero_id("Jinx") or "222"
    enemy = store.resolve_hero_id("Orianna") or "61"
    ctrl.my_hero_id = jinx
    ctrl.enemy_ids = [enemy]
    ctrl.live_match = {
        "in_game": True,
        "current_gold": 2500,
        "game_time_sec": 725.0,
        "self": {"hero_id": jinx, "is_dead": True, "level": 11, "scores": {"kills": 5, "deaths": 3, "assists": 7}, "items": []},
        "allies": [],
        "enemies": [{"hero_id": enemy, "level": 12, "scores": {"kills": 8, "deaths": 2, "assists": 5}, "items": [{"id": "6655"}]}],
    }

    ctx, _legal, cache_key = ctrl.build_ai_item_payload()
    assert ctx["game_min"] == 12
    assert ctx["self_kda"] == "5-3-7"
    assert "game_min" not in cache_key
    assert "self_kda" not in cache_key

    # Inject a ready AI override pointing to 3102 (Banshee's Veil) and verify snapshot enrichment
    ctrl.ai_advisor._item_state = {
        "status": "ready",
        "fingerprint": "fp-test-3102",
        "updated_at": time.time(),
        "latency_ms": 900,
        "model": "gemini-3.5-flash-lite",
        "error": "",
        "data": {
            "recommended_item_id": "3102",
            "override_statistical": True,
            "headline": "出女妖防秒杀",
            "reasoning": "发条发育极好",
            "macro_plan": "补爆发",
        },
    }
    client = TestClient(app)
    snap = client.get("/api/state").json()
    rec_item = snap["ai_advice"]["item"]["data"].get("recommended_item")
    assert rec_item is not None
    assert rec_item["id"] == "3102"
    assert rec_item["display_name"]
    assert rec_item["icon"].startswith("http")
    assert rec_item["price_total"] > 0
    # Original cached dict inside AIAdvisor must not be mutated
    assert "recommended_item" not in ctrl.ai_advisor._item_state["data"]


def test_riot_blip_tolerance_and_death_cooldown(store: DataStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    ctrl = AppController(store=store, start_workers=False)
    ctrl.ai_advisor = AIAdvisor(config_path=tmp_path / "ai_config.json", on_update=ctrl._on_ai_update)
    ctrl.ai_advisor.update_config({"enabled": True, "provider": "gemini", "api_key": "test-gem-key"})

    jinx = store.resolve_hero_id("Jinx") or "222"
    ally = store.resolve_hero_id("Zed") or "238"
    enemy = store.resolve_hero_id("Sion") or "14"

    submitted_reasons: list[str] = []

    def _fake_req(ctx, legal_ids, force=False, ui_lang="zh", cache_key=None):
        submitted_reasons.append(f"call#{len(submitted_reasons) + 1}")
        return True

    monkeypatch.setattr(ctrl.ai_advisor, "request_item_advice", _fake_req)

    def _make_poll(phase: str, is_dead: bool, gold: int, my_items: list[str], with_live: bool = True):
        live = None
        if with_live:
            live = {
                "in_game": True,
                "current_gold": gold,
                "self": {"hero_id": jinx, "is_dead": is_dead, "level": 6, "scores": {"kills": 1, "deaths": 1 if is_dead else 0, "assists": 0}, "items": [{"id": x} for x in my_items]},
                "allies": [{"hero_id": ally, "level": 6, "scores": {"kills": 0, "deaths": 0, "assists": 0}, "items": []}],
                "enemies": [{"hero_id": enemy, "level": 6, "scores": {"kills": 0, "deaths": 0, "assists": 0}, "items": []}],
            }
        return {
            "connected": True,
            "phase": phase,
            "source": "live" if with_live else "lcu",
            "my_hero_id": jinx,
            "ally_ids": [ally],
            "enemy_ids": [enemy],
            "live_match": live,
        }

    # Match start fires once
    ctrl._process_riot_poll(_make_poll("InGame", False, 1400, []), now=100.0)
    assert len(submitted_reasons) == 1

    # Player dies at t=110 (within 90s cooldown) -> skipped
    ctrl._process_riot_poll(_make_poll("InGame", True, 1500, []), now=110.0)
    assert len(submitted_reasons) == 1

    # Transient 2999 timeout blips (1 and 2 polls) must NOT wipe live_match or reset _prev_is_dead
    ctrl._process_riot_poll(_make_poll("InProgress", False, 0, [], with_live=False), now=112.0)
    ctrl._process_riot_poll(_make_poll("InProgress", False, 0, [], with_live=False), now=114.0)
    assert ctrl.live_match is not None
    assert ctrl._prev_is_dead is True

    # Recovers still dead at t=210 (past 90s cooldown) -> still not a new death transition
    ctrl._process_riot_poll(_make_poll("InGame", True, 1550, []), now=210.0)
    assert len(submitted_reasons) == 1

    # Revives, then dies at t=220 with NO completed item change and gold < 2400 -> skipped
    ctrl._process_riot_poll(_make_poll("InGame", False, 1600, []), now=215.0)
    ctrl._process_riot_poll(_make_poll("InGame", True, 1800, []), now=220.0)
    assert len(submitted_reasons) == 1

    # Dies at t=240 with a completed item (3031 Infinity Edge) -> triggers!
    ctrl._process_riot_poll(_make_poll("InGame", False, 2000, ["3031"]), now=230.0)
    ctrl._process_riot_poll(_make_poll("InGame", True, 2000, ["3031"]), now=240.0)
    assert len(submitted_reasons) == 2

    # 3 consecutive misses DO clear live_match
    ctrl._process_riot_poll(_make_poll("InProgress", False, 0, [], with_live=False), now=242.0)
    ctrl._process_riot_poll(_make_poll("InProgress", False, 0, [], with_live=False), now=244.0)
    assert ctrl.live_match is not None
    ctrl._process_riot_poll(_make_poll("InProgress", False, 0, [], with_live=False), now=246.0)
    assert ctrl.live_match is None


def test_smart_augment_debounce_and_policy(store: DataStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    ctrl = AppController(store=store, start_workers=False)
    ctrl.ai_advisor = AIAdvisor(config_path=tmp_path / "ai_config.json", on_update=ctrl._on_ai_update)
    ctrl.ai_advisor.update_config({"enabled": True, "provider": "gemini", "api_key": "test-gem-key", "augment_auto_mode": "smart"})

    aug_calls: list[list[str]] = []

    def _fake_aug_req(ctx, legal_ids, force=False, ui_lang="zh", cache_key=None):
        aug_calls.append(list(legal_ids))
        return True

    monkeypatch.setattr(ctrl.ai_advisor, "request_augment_advice", _fake_aug_req)

    _, ha, _ = store.get_hero_band_stats(ctrl.my_hero_id, "all")
    high_sample = [aid for aid, row in ha.items() if aid in store.augments and int(row.get("games", 0)) > 2000]
    assert len(high_sample) >= 4
    low_sample = [aid for aid in store.augments if int((ha.get(aid) or {}).get("games", 0)) < 100]

    # Round 1 with NO picked augments and all high-sample cards -> smart mode SKIPS auto AI
    ctrl.picked_augment_ids = []
    ctrl.ingest_detected_cards(high_sample[:2], now=10.0)
    # 2-card frame debounces 0.90s -> nothing yet at t=10.5
    assert ctrl.flush_pending_ai_augments(now=10.5) is False
    # 3rd card arrives at t=10.6 -> settles faster (0.35s)
    ctrl.ingest_detected_cards(high_sample[:3], now=10.6)
    assert ctrl.flush_pending_ai_augments(now=10.8) is False
    assert ctrl.flush_pending_ai_augments(now=11.0) is False
    assert len(aug_calls) == 0

    # Picking >= 1 augment enables synergy check once per round
    ctrl.picked_augment_ids = [high_sample[3]]
    ctrl.ingest_detected_cards(high_sample[:2], now=20.0)
    ctrl.ingest_detected_cards(high_sample[:3], now=20.1)
    assert ctrl.flush_pending_ai_augments(now=20.5) is True
    assert len(aug_calls) == 1

    # Reroll to another high-sample card in the same round -> skipped (synergy check already ran)
    ctrl.ingest_detected_cards([high_sample[0], high_sample[1], high_sample[2]], now=21.0)
    assert ctrl.flush_pending_ai_augments(now=22.0) is False
    assert len(aug_calls) == 1

    # Low-sample / unseen card triggers even on round 1 with 0 picked augments
    if low_sample:
        ctrl.picked_augment_ids = []
        ctrl.round_number += 1
        ctrl.selection_active = False
        ctrl.ingest_detected_cards([low_sample[0], high_sample[0], high_sample[1]], now=50.0)
        assert ctrl.flush_pending_ai_augments(now=50.5) is True
        assert len(aug_calls) == 2

    # Manual mode never auto-triggers
    ctrl.ai_advisor.update_config({"augment_auto_mode": "manual"})
    ctrl.round_number += 1
    ctrl.selection_active = False
    ctrl.picked_augment_ids = [high_sample[3]]
    ctrl.ingest_detected_cards(high_sample[:3], now=80.0)
    assert ctrl.flush_pending_ai_augments(now=81.0) is False
    assert len(aug_calls) == (2 if low_sample else 1)
