"""Offline mock unit tests for optional Cloud LLM AIAdvisor & API endpoints."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests
from fastapi.testclient import TestClient

from hextool.ai_advisor import AIAdvisor
from hextool.data_store import DataStore
from hextool.server import create_app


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
    assert pub0["model"] == "gemini-helium"
    assert "api_key" not in pub0

    pub1 = adv.update_config({"enabled": True, "provider": "gemini", "api_key": "AIzaSySecretTestKey9876"})
    assert pub1["ready"] is True
    assert pub1["has_api_key"] is True
    assert "SecretTestKey" not in pub1["api_key_masked"]
    assert "api_key" not in pub1

    # Partial update without api_key preserves saved key
    pub2 = adv.update_config({"model": "gemini-3.5-flash-lite"})
    assert pub2["has_api_key"] is True
    assert pub2["model"] == "gemini-3.5-flash-lite"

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
