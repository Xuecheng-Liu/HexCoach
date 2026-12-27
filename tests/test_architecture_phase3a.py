"""Regression tests for Phase 3A architecture: SSE, EventBroker, config, retries, tracing, OpenAPI."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from hextool.ai import TraceLogger, get_provider
from hextool.ai.providers import LLMRequest, _post_with_retry
from hextool.config import load_settings
from hextool.data_store import DataStore
from hextool.engine import EventBroker
from hextool.server import create_app


def test_event_broker_fanout_backpressure_and_unsubscribe() -> None:
    async def _run() -> None:
        broker = EventBroker()
        loop = asyncio.get_running_loop()
        q1 = broker.subscribe(loop, maxsize=2)
        q2 = broker.subscribe(loop, maxsize=4)
        assert broker.subscriber_count == 2

        assert broker.publish("state_changed", {"version": 1}) == 2
        assert broker.publish("state_changed", {"version": 2}) == 2
        assert broker.publish("state_changed", {"version": 3}) == 2
        await asyncio.sleep(0)

        # q1 had maxsize=2 -> oldest (version 1) dropped, keeps 2 and 3
        got_q1 = [q1.get_nowait()["data"]["version"], q1.get_nowait()["data"]["version"]]
        assert got_q1 == [2, 3]
        assert q1.empty()

        # q2 keeps all 3
        got_q2 = [q2.get_nowait()["data"]["version"] for _ in range(3)]
        assert got_q2 == [1, 2, 3]

        broker.unsubscribe(q1)
        assert broker.subscriber_count == 1
        assert broker.total_published == 3
        broker.unsubscribe(q2)
        assert broker.subscriber_count == 0

    asyncio.run(_run())


def test_sse_stream_pushes_initial_snapshot_and_state_changes(store: DataStore) -> None:
    app = create_app(store=store, start_workers=False)
    ctrl = app.state.controller
    client = TestClient(app)

    events: list[tuple[str, dict]] = []

    def _mutator() -> None:
        deadline = time.time() + 2.0
        while ctrl.events.subscriber_count == 0 and time.time() < deadline:
            time.sleep(0.01)
        client.post("/api/state", json={"band": "high"})

    mut_thread = threading.Thread(target=_mutator, daemon=True)
    mut_thread.start()

    with client.stream("GET", "/api/events?max_events=2&heartbeat_sec=2") as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers.get("content-type", "")
        cur_event = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                cur_event = line[7:].strip()
            elif line.startswith("data: "):
                events.append((cur_event, json.loads(line[6:])))

    mut_thread.join(timeout=2.0)
    assert len(events) == 2
    assert events[0][0] == "snapshot"
    assert events[0][1]["snapshot"]["settings"]["band"] == "all"
    assert events[1][0] == "state_changed"
    assert events[1][1]["snapshot"]["settings"]["band"] == "high"
    assert ctrl.events.subscriber_count == 0


def test_healthz_and_diagnostics_lan_guard(store: DataStore) -> None:
    app = create_app(store=store, start_workers=False, lan_token="diag-secret")
    local_client = TestClient(app)

    r_hz = local_client.get("/healthz")
    assert r_hz.status_code == 200
    hz = r_hz.json()
    assert hz["status"] == "ok"
    assert hz["version"] == "0.2.0"
    assert hz["uptime_sec"] >= 0

    r_diag = local_client.get("/api/diagnostics")
    assert r_diag.status_code == 200
    diag = r_diag.json()
    assert "riot_poll" in diag["metrics"]
    assert "ocr_scan" in diag["metrics"]
    assert "data_sync" in diag["metrics"]
    assert "event_broker" in diag

    remote = TestClient(app, client=("192.168.1.99", 50000))
    assert remote.get("/healthz").status_code == 200
    assert remote.get("/api/diagnostics").status_code == 403
    assert remote.get("/api/diagnostics", headers={"X-HexCoach-Token": "diag-secret"}).status_code == 200


def test_settings_precedence_cli_over_env_over_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HEXCOACH_HOST", raising=False)
    monkeypatch.delenv("HEXCOACH_PORT", raising=False)
    monkeypatch.delenv("HEXCOACH_LAN_TOKEN", raising=False)

    s_default = load_settings()
    assert s_default.host == "127.0.0.1"
    assert s_default.port == 8765
    assert s_default.lan_token is None

    monkeypatch.setenv("HEXCOACH_HOST", "0.0.0.0")
    monkeypatch.setenv("HEXCOACH_PORT", "9001")
    monkeypatch.setenv("HEXCOACH_LAN_TOKEN", "env-tok")
    s_env = load_settings()
    assert s_env.host == "0.0.0.0"
    assert s_env.port == 9001
    assert s_env.lan_token == "env-tok"

    s_cli = load_settings(port=9123, lan_token="cli-tok")
    assert s_cli.host == "0.0.0.0"
    assert s_cli.port == 9123
    assert s_cli.lan_token == "cli-tok"


def test_httpx_retry_on_429_503_and_no_retry_on_400(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("hextool.ai.providers.time.sleep", lambda _s: None)

    attempts = {"transient": 0, "client_err": 0}

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/retry":
            attempts["transient"] += 1
            if attempts["transient"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0.1"}, json={"error": "rate limited"})
            if attempts["transient"] == 2:
                return httpx.Response(503, json={"error": "unavailable"})
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": '{"ok": true}'}}]},
            )
        attempts["client_err"] += 1
        return httpx.Response(400, json={"error": "bad request"})

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    try:
        resp_ok = _post_with_retry(
            client,
            "https://example.test/retry",
            json_body={"ping": 1},
            timeout=5.0,
        )
        assert resp_ok.status_code == 200
        assert attempts["transient"] == 3

        prov = get_provider("openai_compatible")
        with pytest.raises(RuntimeError, match="HTTP 400"):
            prov.call_json(
                client,
                {"base_url": "https://example.test", "api_key": "sk-test", "model": "gpt-4o-mini"},
                LLMRequest(system_instruction="s", user_prompt="u", schema={"type": "object"}),
            )
        assert attempts["client_err"] == 1
    finally:
        client.close()


def test_trace_logger_rotation_and_clean_close(tmp_path: Path) -> None:
    trace_file = tmp_path / "ai_traces.jsonl"
    tl = TraceLogger(trace_file, max_bytes=200, backup_count=2)
    for i in range(10):
        tl.append({"idx": i, "payload": "x" * 60})
    tl.close()

    assert trace_file.is_file()
    backups = list(tmp_path.glob("ai_traces.jsonl.*"))
    assert len(backups) >= 1
    # Every line in active file must be valid JSON
    for line in trace_file.read_text(encoding="utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            assert "idx" in obj


def test_openapi_schemas_and_unified_error_envelope(store: DataStore) -> None:
    app = create_app(store=store, start_workers=False, lan_token="tok")
    client = TestClient(app)

    schema = client.get("/openapi.json").json()
    schemas = schema.get("components", {}).get("schemas", {})
    for expected in (
        "StateSnapshotResponse",
        "HealthResponse",
        "DiagnosticsResponse",
        "AIPublicConfigModel",
        "ErrorResponse",
    ):
        assert expected in schemas, f"Missing OpenAPI schema: {expected}"

    # Verify unified error envelope on 400 and 403 while preserving top-level `detail`
    r_400 = client.post("/api/preset/does_not_exist")
    assert r_400.status_code == 400
    body_400 = r_400.json()
    assert body_400["error_code"] == "http_400"
    assert body_400["status_code"] == 400
    assert "Unknown preset" in body_400["detail"]

    remote = TestClient(app, client=("192.168.1.77", 54321))
    r_403 = remote.post("/api/ai/config", json={"enabled": False})
    assert r_403.status_code == 403
    body_403 = r_403.json()
    assert body_403["error_code"] == "http_403"
    assert body_403["status_code"] == 403
    assert body_403["detail"]


def test_ingest_detected_cards_ignores_partial_subset_downgrade(store: DataStore) -> None:
    from hextool.engine import AppController

    ctrl = AppController(store=store, start_workers=False)
    aug_ids = [aid for aid in store.augments][:4]
    a, b, c, d = aug_ids

    # Initial 2-card partial detection upgrades cleanly to 3 cards
    assert ctrl.ingest_detected_cards([a, c], now=10.0) is True
    assert ctrl.choice_augment_ids == [a, c]
    assert ctrl.ingest_detected_cards([a, b, c], now=10.4) is True
    assert ctrl.choice_augment_ids == [a, b, c]

    # Mark slot 1 as rerolled via 3-card update ([a, d, c])
    assert ctrl.ingest_detected_cards([a, d, c], now=12.0) is True
    assert ctrl.slot_rerolled == [False, True, False]
    seq_before = ctrl.announce_seq

    # Partial 2-card subset ([a, c]) must NOT downgrade cards, reset slot_rerolled, or bump announce_seq
    assert ctrl.ingest_detected_cards([a, c], now=13.0) is False
    assert ctrl.choice_augment_ids == [a, d, c]
    assert ctrl.slot_rerolled == [False, True, False]
    assert ctrl.announce_seq == seq_before
    assert ctrl.last_cards_seen_at == 13.0

    # Full 3-card reroll still works normally
    assert ctrl.ingest_detected_cards([a, b, c], now=14.0) is True
    assert ctrl.choice_augment_ids == [a, b, c]
    assert ctrl.slot_rerolled == [False, True, False]
    assert ctrl.announce_seq == seq_before + 1


def test_vision_static_cache_does_not_freeze_on_partial_two_cards(store: DataStore, monkeypatch: pytest.MonkeyPatch) -> None:
    import numpy as np

    from hextool.vision_watcher import AugmentVisionDetector

    det = AugmentVisionDetector(store)
    frame = np.full((720, 1280, 3), 120, dtype=np.uint8)
    frame[::16, ::16] = 200  # avoid black_fullscreen std threshold

    class _FakeOcr:
        def __call__(self, *args, **kwargs):
            return type("Out", (), {"txts": (), "scores": (), "boxes": None})()

    monkeypatch.setattr(det, "_get_ocr", lambda: _FakeOcr())

    # Prime thumbnail with 0-card idle state -> second static frame reuses cache
    r0 = det.analyze_rgb_frame(frame, force_full_scan=False)
    assert r0["mode"] == "band_empty"
    r1 = det.analyze_rgb_frame(frame, force_full_scan=False)
    assert r1["mode"] == "cached_unchanged"

    # With only 2 cards detected previously, static frame must NOT freeze on cached_unchanged
    det.last_detection = ["1001", "1002"]
    det._last_band_scan_at = 0.0
    r2 = det.analyze_rgb_frame(frame, force_full_scan=False)
    assert r2["mode"] != "cached_unchanged"

    # With complete 3-card detection, static frame reuses cache normally
    det.last_detection = ["1001", "1002", "1003"]
    r3 = det.analyze_rgb_frame(frame, force_full_scan=False)
    assert r3["mode"] == "cached_unchanged"


def test_built_dual_surface_routes_and_overlay_geometry(store: DataStore) -> None:
    import re

    app = create_app(store=store, start_workers=False)
    client = TestClient(app)

    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "/static/dist/assets/" in r_root.text

    r_ov = client.get("/overlay")
    assert r_ov.status_code == 200
    assert "/static/dist/assets/" in r_ov.text

    m = re.search(r'(/static/dist/assets/[^"\']+\.js)', r_root.text)
    assert m is not None
    r_asset = client.get(m.group(1))
    assert r_asset.status_code == 200

    snap = client.get("/api/state").json()
    assert "overlay_geometry" in snap
    assert "card_boxes" in snap["overlay_geometry"]


def test_normalize_gemini_endpoint_and_404_diagnostics() -> None:
    from hextool.ai.validation import normalize_gemini_endpoint

    assert normalize_gemini_endpoint("") == "https://generativelanguage.googleapis.com/v1beta/interactions"
    assert (
        normalize_gemini_endpoint("https://generativelanguage.googleapis.com")
        == "https://generativelanguage.googleapis.com/v1beta/interactions"
    )
    assert (
        normalize_gemini_endpoint("https://generativelanguage.googleapis.com/v1beta")
        == "https://generativelanguage.googleapis.com/v1beta/interactions"
    )
    assert (
        normalize_gemini_endpoint("https://generativelanguage.googleapis.com/v1beta/interactions")
        == "https://generativelanguage.googleapis.com/v1beta/interactions"
    )

    def _handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"message": "Model not found"}})

    client = httpx.Client(transport=httpx.MockTransport(_handler))
    try:
        prov = get_provider("gemini")
        with pytest.raises(RuntimeError) as exc_info:
            prov.call_json(
                client,
                {
                    "api_key": "SUPER_SECRET_KEY_123",
                    "model": "gemini-bad-model",
                    "base_url": "https://generativelanguage.googleapis.com",
                },
                LLMRequest(system_instruction="s", user_prompt="u", schema={"type": "object"}),
            )
        msg = str(exc_info.value)
        assert "HTTP 404" in msg
        assert "model=gemini-bad-model" in msg
        assert "endpoint=https://generativelanguage.googleapis.com/v1beta/interactions" in msg
        assert "SUPER_SECRET_KEY_123" not in msg
    finally:
        client.close()
