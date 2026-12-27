"""Offline mock unit tests for optional Cloud LLM AIAdvisor & API endpoints."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from hextool.ai_advisor import AIAdvisor, estimate_cost_usd
from hextool.data_store import DataStore
from hextool.server import AppController, create_app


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

    def _fake_post(self, url: str, headers: dict, json: dict, timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        captured["body"] = json
        resp = MagicMock()
        resp.is_success = True
        resp.status_code = 200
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

    monkeypatch.setattr(httpx.Client, "post", _fake_post)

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

    def _fake_openai_post(self, url: str, headers: dict, json: dict, timeout: float):
        assert url == "https://api.example.com/v1/chat/completions"
        assert headers["Authorization"] == "Bearer sk-test-1234"
        resp = MagicMock()
        resp.is_success = True
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "choices": [{
                "message": {
                    "content": '{"summary": "注意新卡联动", "card_notes": [{"augment_id": "1001", "badge": "强联动", "tone": "good", "note": "搭配高攻速收益高"}, {"augment_id": "FAKE999", "badge": "幻觉", "tone": "danger", "note": "应被拦截"}]}'
                }
            }]
        }
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_openai_post)
    assert adv.request_augment_advice({"candidates": [{"augment_id": "1001"}]}, ["1001", "1002"]) is True
    st = _wait_not_loading(adv, "augment")
    assert st["status"] == "ready"
    assert len(st["data"]["card_notes"]) == 1
    assert st["data"]["card_notes"][0]["augment_id"] == "1001"

    # Simulate timeout -> degrades silently to error state without throwing
    def _timeout_post(self, *args, **kwargs):
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(httpx.Client, "post", _timeout_post)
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

    def _fake_post(self, url: str, headers: dict, json: dict, timeout: float):
        calls["n"] += 1
        resp = MagicMock()
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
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

    monkeypatch.setattr(httpx.Client, "post", _fake_post)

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
    ctrl.round_number += 1
    ctrl.selection_active = False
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


def test_ollama_native_chat_structured_schema_and_zero_cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("HEXCOACH_AI_ENABLED", "HEXCOACH_AI_PROVIDER", "HEXCOACH_AI_MODEL", "HEXCOACH_AI_API_KEY", "HEXCOACH_AI_BASE_URL"):
        monkeypatch.delenv(var, raising=False)

    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    pub = adv.update_config({"enabled": True, "provider": "ollama", "model": "qwen3:8b", "base_url": "http://127.0.0.1:11434/v1"})
    assert pub["ready"] is True
    assert pub["requires_api_key"] is False
    assert pub["has_api_key"] is False

    captured = {}

    def _fake_ollama_post(self, url: str, json: dict, timeout: float, headers: dict | None = None):
        captured["url"] = url
        captured["body"] = json
        captured["headers"] = headers
        captured["timeout"] = timeout
        resp = MagicMock()
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
        resp.json.return_value = {
            "prompt_eval_count": 420,
            "eval_count": 95,
            "message": {
                "content": '{"recommended_item_id": "999999", "override_statistical": true, "headline": "先做穿透", "reasoning": "对面坦克多", "macro_plan": "补保命装"}'
            },
        }
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_ollama_post)

    assert adv.request_item_advice({"my_hero": "Jinx", "candidates": [{"id": "3036"}]}, ["3036", "3031"]) is True
    st = _wait_not_loading(adv, "item")
    assert st["status"] == "ready"
    assert captured["url"] == "http://127.0.0.1:11434/api/chat"
    assert captured["headers"] is None
    assert captured["timeout"] >= 25.0
    body = captured["body"]
    assert body["model"] == "qwen3:8b"
    assert body["stream"] is False
    assert isinstance(body["format"], dict) and body["format"]["type"] == "object"
    assert body["keep_alive"] == "15m"
    assert body["options"]["num_ctx"] == 4096
    assert body["think"] is False
    # Whitelist still strips hallucinated item ID
    assert st["data"]["recommended_item_id"] is None
    assert st["data"]["override_statistical"] is False
    assert st["data"]["headline"] == "先做穿透"

    usage = adv.get_public_config()["usage"]
    assert usage["requests"] == 1
    assert usage["input_tokens"] == 420
    assert usage["output_tokens"] == 95
    assert usage["estimated_usd"] == 0.0


def test_ollama_non_thinking_model_and_400_retry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    adv.update_config({"enabled": True, "provider": "ollama", "model": "qwen2.5:7b"})

    seen_bodies: list[dict] = []

    def _fake_post(self, url: str, json: dict, timeout: float, headers: dict | None = None):
        seen_bodies.append(dict(json))
        resp = MagicMock()
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
        resp.json.return_value = {
            "prompt_eval_count": 100,
            "eval_count": 30,
            "message": {"content": '{"recommended_item_id": "3036", "override_statistical": false, "headline": "常规出装", "reasoning": "统计领先", "macro_plan": "补暴击"}'},
        }
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_post)
    assert adv.request_item_advice({"x": 1}, ["3036"]) is True
    assert _wait_not_loading(adv, "item")["status"] == "ready"
    assert "think" not in seen_bodies[0]

    # Now simulate a thinking-marked model whose backend returns HTTP 400 rejecting "think"
    adv.update_config({"model": "qwen3:custom-nothink"})
    seen_bodies.clear()
    call_idx = {"n": 0}

    def _fake_retry_post(self, url: str, json: dict, timeout: float, headers: dict | None = None):
        call_idx["n"] += 1
        seen_bodies.append(dict(json))
        resp = MagicMock()
        if call_idx["n"] == 1:
            resp.ok = False
            resp.is_success = False
            resp.status_code = 400
            resp.text = '{"error": "model does not support thinking"}'
            return resp
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
        resp.json.return_value = {
            "prompt_eval_count": 120,
            "eval_count": 40,
            "message": {"content": '{"recommended_item_id": "3036", "override_statistical": false, "headline": "重试成功", "reasoning": "已移除 think", "macro_plan": "继续出装"}'},
        }
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_retry_post)
    assert adv.request_item_advice({"x": 2}, ["3036"], force=True) is True
    st = _wait_not_loading(adv, "item")
    assert st["status"] == "ready"
    assert st["data"]["headline"] == "重试成功"
    assert len(seen_bodies) == 2
    assert seen_bodies[0].get("think") is False
    assert "think" not in seen_bodies[1]


def test_local_openai_compatible_no_key_schema_and_zero_cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    pub = adv.update_config({
        "enabled": True,
        "provider": "openai_compatible",
        "base_url": "http://127.0.0.1:1234/v1",
        "model": "qwen2.5-7b-instruct",
    })
    assert pub["ready"] is True
    assert pub["requires_api_key"] is False

    captured = {}

    def _fake_local_openai(self, url: str, headers: dict, json: dict, timeout: float):
        captured["url"] = url
        captured["headers"] = headers
        captured["body"] = json
        resp = MagicMock()
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
        resp.json.return_value = {
            "usage": {"prompt_tokens": 300, "completion_tokens": 80},
            "choices": [{
                "message": {
                    "content": '{"recommended_item_id": "3036", "override_statistical": false, "headline": "本地兼容", "reasoning": "OK", "macro_plan": "继续"}'
                }
            }],
        }
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_local_openai)
    assert adv.request_item_advice({"x": 1}, ["3036"]) is True
    st = _wait_not_loading(adv, "item")
    assert st["status"] == "ready"
    assert captured["url"] == "http://127.0.0.1:1234/v1/chat/completions"
    assert "Authorization" not in captured["headers"]
    assert "recommended_item_id" in captured["body"]["messages"][0]["content"]
    assert adv.get_public_config()["usage"]["estimated_usd"] == 0.0


def test_ollama_models_endpoint(store: DataStore, tmp_path: Path) -> None:
    app = create_app(store=store, start_workers=False)

    def _handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://127.0.0.1:11434/api/tags"
        return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}, {"name": "qwen2.5:7b"}]})

    mock_client = httpx.Client(transport=httpx.MockTransport(_handler))
    app.state.controller.ai_advisor = AIAdvisor(
        config_path=tmp_path / "ai_config.json",
        on_update=app.state.controller._on_ai_update,
        http_client=mock_client,
    )
    try:
        client = TestClient(app)
        r = client.get("/api/ai/ollama/models")
        assert r.status_code == 200
        assert r.json() == {"models": ["qwen3:8b", "qwen2.5:7b"]}
    finally:
        mock_client.close()


def test_datastore_item_desc_and_grounded_payload(store: DataStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    dd = store.resolve_item("6333")
    assert "流血" in dd.get("desc_cn", "")
    assert dd.get("desc_en")

    ctrl = AppController(store=store, start_workers=False)
    ctrl.ai_advisor = AIAdvisor(config_path=tmp_path / "ai_config.json", on_update=ctrl._on_ai_update)
    xinzhao = store.resolve_hero_id("XinZhao") or "5"
    varus = store.resolve_hero_id("Varus") or "110"
    zed = store.resolve_hero_id("Zed") or "238"
    ctrl.my_hero_id = xinzhao
    ctrl.ally_ids = [zed]
    ctrl.enemy_ids = [varus]
    ctrl.live_match = {
        "in_game": True,
        "current_gold": 3100,
        "game_time_sec": 840.0,
        "self": {"hero_id": xinzhao, "is_dead": True, "level": 13, "scores": {"kills": 5, "deaths": 4, "assists": 9}, "items": [{"id": "6631"}]},
        "allies": [{"hero_id": zed, "level": 12, "scores": {"kills": 4, "deaths": 4, "assists": 4}, "items": [{"id": "6692"}]}],
        "enemies": [{
            "hero_id": varus,
            "level": 14,
            "scores": {"kills": 12, "deaths": 2, "assists": 7},
            "items": [{"id": "3115"}, {"id": "3089"}, {"id": "4645"}],
        }],
    }

    ctx, legal_ids, _ck = ctrl.build_ai_item_payload()
    assert "物理(AD)" in ctx["my_profile"]
    assert "近战" in ctx["my_profile"]
    assert ctx["ally_frontline"] == 0
    assert ctx["fed_enemies"][0]["build"] == "AP"
    assert ctx["fed_enemies"][0]["kda"] == "12-2-7"
    assert legal_ids
    assert any(c.get("desc") and c.get("tags") for c in ctx["candidates"])

    aug_ctx, _al, _ack = ctrl.build_ai_augment_payload()
    assert "my_profile" in aug_ctx
    assert aug_ctx["ally_frontline"] == 0


def test_post_validators_smart_trim_and_trace_logging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    from hextool.ai_advisor import _smart_trim

    # Smart trim cuts cleanly on sentence boundary
    long_text = "这是一段很长的说明，用来验证是否会在标点处截断。后面这句不应该保留下来，因为它已经超过了字数限制。"
    trimmed = _smart_trim(long_text, 30)
    assert len(trimmed) <= 30
    assert trimmed.endswith("。")

    # Pure AD hero strips off-role AP macro_plan item
    flags: list[str] = []
    ad_ctx = {"dmg": "AD", "style": "重装/战士", "picked": []}
    val_item = AIAdvisor._validate_item_advice(
        {
            "recommended_item_id": "6333",
            "override_statistical": False,
            "headline": "稳住抗爆发",
            "reasoning": "死亡之舞延迟伤害。",
            "macro_plan": "后期补中娅沙漏防秒杀。",
        },
        {"6333"},
        context=ad_ctx,
        flags_out=flags,
    )
    assert val_item["macro_plan"] == ""
    assert "stripped_ap_macro_on_ad_hero" in flags

    # Weak high-sample augment downgraded from good -> warn
    aug_flags: list[str] = []
    val_aug = AIAdvisor._validate_augment_advice(
        {
            "summary": "测试",
            "card_notes": [
                {"augment_id": "2119", "badge": "强推", "tone": "good", "note": "看起来不错"},
                {"augment_id": "9901", "badge": "新卡", "tone": "good", "note": "无样本新卡"},
            ],
        },
        {"2119", "9901"},
        context={
            "candidates": [
                {"augment_id": "2119", "games": 3100, "wr": 0.452, "unseen": False},
                {"augment_id": "9901", "games": 10, "wr": None, "unseen": True},
            ]
        },
        flags_out=aug_flags,
    )
    assert val_aug["card_notes"][0]["tone"] == "warn"
    assert val_aug["card_notes"][1]["tone"] == "good"
    assert "downgraded_weak_good:2119" in aug_flags

    # Trace JSONL written on request and never leaks API key
    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    adv.update_config({"enabled": True, "provider": "gemini", "api_key": "SECRET_TRACE_KEY_XYZ"})

    def _fake_post(self, url: str, headers: dict, json: dict, timeout: float):
        resp = MagicMock()
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
        resp.json.return_value = {
            "steps": [{
                "type": "model_output",
                "content": [{
                    "type": "text",
                    "text": '{"recommended_item_id":"6333","override_statistical":false,"headline":"死亡之舞","reasoning":"抗爆发","macro_plan":"补中娅沙漏"}',
                }],
            }]
        }
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_post)
    assert adv.request_item_advice(ad_ctx, ["6333"]) is True
    assert _wait_not_loading(adv, "item")["status"] == "ready"
    trace_file = tmp_path / "ai_traces.jsonl"
    assert trace_file.is_file()
    raw_trace = trace_file.read_text(encoding="utf-8")
    assert "SECRET_TRACE_KEY_XYZ" not in raw_trace
    rec = json.loads(raw_trace.splitlines()[-1])
    assert rec["scope"] == "items"
    assert rec["status"] == "ready"
    assert "stripped_ap_macro_on_ad_hero" in rec["guardrails"]


def test_ollama_warmup_unload_and_champ_select_hook(store: DataStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict]] = []

    def _fake_post(self, url: str, json: dict, timeout: float):
        calls.append((url, dict(json)))
        resp = MagicMock()
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_post)

    ctrl = AppController(store=store, start_workers=False)
    ctrl.ai_advisor = AIAdvisor(config_path=tmp_path / "ai_config.json", on_update=ctrl._on_ai_update)
    ctrl.ai_advisor.update_config({"enabled": True, "provider": "ollama", "model": "qwen3:8b"})

    ctrl._process_riot_poll({"connected": True, "phase": "ChampSelect", "source": "LCU"}, now=100.0)
    deadline = time.time() + 2.0
    while len(calls) < 1 and time.time() < deadline:
        time.sleep(0.02)
    assert len(calls) == 1
    assert calls[0][0] == "http://127.0.0.1:11434/api/generate"
    assert calls[0][1]["keep_alive"] == "25m"
    assert calls[0][1]["prompt"] == ""

    assert ctrl.ai_advisor.unload_ollama() is True
    deadline = time.time() + 2.0
    while len(calls) < 2 and time.time() < deadline:
        time.sleep(0.02)
    assert calls[1][1]["keep_alive"] == 0


