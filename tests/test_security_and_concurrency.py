"""Regression tests for concurrency safety, security boundaries, and resource limits."""

from __future__ import annotations

import base64
import importlib.util
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from hextool.ai_advisor import MAX_CACHE_ENTRIES, AIAdvisor, validate_ai_base_url
from hextool.data_store import DataStore
from hextool.server import MAX_UPLOAD_IMAGE_BYTES, AppController, create_app
from hextool.voice_engine import VoiceManager, is_safe_augment_id


def _load_live_server_module():
    path = Path(__file__).resolve().parent.parent / "tts_engine" / "live_server.py"
    spec = importlib.util.spec_from_file_location("hexcoach_live_server", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_no_abba_deadlock_under_concurrent_snapshot_and_ai_cache_hits(
    store: DataStore,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("HEXCOACH_AI_API_KEY", raising=False)
    ctrl = AppController(store, start_workers=False)
    ctrl.ai_advisor = AIAdvisor(config_path=tmp_path / "ai_config.json", on_update=ctrl._on_ai_update)
    ctrl.ai_advisor.update_config({"enabled": True, "provider": "gemini", "api_key": "test-concurrency-key"})

    def _fake_post(*args, **kwargs):
        resp = MagicMock()
        resp.ok = True
        resp.is_success = True
        resp.status_code = 200
        resp.json.return_value = {
            "steps": [{
                "type": "model_output",
                "content": [{
                    "type": "text",
                    "text": (
                        '{"recommended_item_id":"3036","override_statistical":false,'
                        '"headline":"OK","reasoning":"Test","macro_plan":"Next"}'
                    ),
                }],
            }]
        }
        return resp

    monkeypatch.setattr(httpx.Client, "post", _fake_post)

    # Seed both item and augment caches
    assert ctrl.ai_advisor.request_item_advice({"k": 1}, ["3036"]) is True
    assert ctrl.ai_advisor.request_augment_advice({"k": 1}, ["1001"]) is True
    deadline = time.time() + 3.0
    while time.time() < deadline:
        snap_ai = ctrl.ai_advisor.get_snapshot_payload()
        if snap_ai["item"]["status"] == "ready" and snap_ai["augment"]["status"] == "ready":
            break
        time.sleep(0.02)

    errors: list[Exception] = []
    stop_evt = threading.Event()

    def _snapshot_hammer() -> None:
        try:
            for _ in range(80):
                if stop_evt.is_set():
                    return
                snap = ctrl.get_snapshot()
                assert "ai_advice" in snap
        except Exception as exc:
            errors.append(exc)
            stop_evt.set()

    def _ai_cache_hammer() -> None:
        try:
            for _ in range(80):
                if stop_evt.is_set():
                    return
                # Hits cache repeatedly and triggers _notify() -> ctrl._on_ai_update()
                ctrl.ai_advisor.request_item_advice({"k": 1}, ["3036"])
                ctrl.ai_advisor.request_augment_advice({"k": 1}, ["1001"])
        except Exception as exc:
            errors.append(exc)
            stop_evt.set()

    threads = [
        threading.Thread(target=_snapshot_hammer),
        threading.Thread(target=_snapshot_hammer),
        threading.Thread(target=_ai_cache_hammer),
        threading.Thread(target=_ai_cache_hammer),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)
        assert not t.is_alive(), "Deadlock detected: worker thread failed to finish within 5s"

    assert not errors
    ctrl.stop()


def test_ai_cache_bounded_lru(tmp_path: Path) -> None:
    adv = AIAdvisor(config_path=tmp_path / "ai_config.json")
    for i in range(MAX_CACHE_ENTRIES + 25):
        adv._lru_put(adv._item_cache, f"fp-{i}", {"status": "ready", "idx": i})
    assert len(adv._item_cache) == MAX_CACHE_ENTRIES
    assert "fp-0" not in adv._item_cache
    assert f"fp-{MAX_CACHE_ENTRIES + 24}" in adv._item_cache
    adv.shutdown()


def test_voice_audio_rejects_path_traversal(store: DataStore, tmp_path: Path) -> None:
    assert is_safe_augment_id("1004") is True
    assert is_safe_augment_id("aug_2026-a") is True
    for bad in ("../secret", "..\\secret", "1004/../../x", "a.b", "x" * 40):
        assert is_safe_augment_id(bad) is False

    vm = VoiceManager(voices_dir=tmp_path / "voices", packs_dir=tmp_path / "packs")
    (tmp_path / "voices").mkdir()
    (tmp_path / "voices" / "registry.json").write_text(
        '{"voices":[{"id":"taffy","name":"Taffy","ref_audio":"refs/taffy.wav"}]}',
        encoding="utf-8",
    )
    assert vm.resolve_audio("taffy", action_text="选左卡", augment_id="../secret", allow_live=False) is None

    app = create_app(store=store, start_workers=False)
    app.state.controller.voice_mgr = vm
    client = TestClient(app)
    r = client.get("/api/voice/audio", params={"voice_id": "taffy", "augment_id": "../../evil"})
    assert r.status_code == 400


@pytest.mark.parametrize(
    ("url", "provider"),
    [
        ("file:///etc/passwd", "openai_compatible"),
        ("ftp://example.com/v1", "openai_compatible"),
        ("gopher://127.0.0.1:6379/_INFO", "ollama"),
        ("http://169.254.169.254/latest/meta-data", "openai_compatible"),
        ("http://0.0.0.0:11434", "ollama"),
        ("http://user:pass@127.0.0.1:11434", "ollama"),
        ("http://api.example.com/v1", "openai_compatible"),
        ("https://api.example.com/v1", "ollama"),
    ],
)
def test_ai_base_url_ssrf_validation_rejects_unsafe(url: str, provider: str, store: DataStore) -> None:
    with pytest.raises(ValueError):
        validate_ai_base_url(url, provider)

    app = create_app(store=store, start_workers=False)
    client = TestClient(app)
    if provider == "ollama":
        r = client.get("/api/ai/ollama/models", params={"base_url": url})
        assert r.status_code == 400
    r_cfg = client.post("/api/ai/config", json={"provider": provider, "base_url": url})
    assert r_cfg.status_code == 400
    r_test = client.post("/api/ai/test", json={"provider": provider, "base_url": url})
    assert r_test.status_code == 400


@pytest.mark.parametrize(
    ("url", "provider"),
    [
        ("", "gemini"),
        ("http://127.0.0.1:11434", "ollama"),
        ("http://localhost:11434", "ollama"),
        ("http://192.168.1.10:11434", "ollama"),
        ("http://127.0.0.1:1234/v1", "openai_compatible"),
        ("https://api.deepseek.com/v1", "openai_compatible"),
        ("https://generativelanguage.googleapis.com/v1beta", "gemini"),
    ],
)
def test_ai_base_url_ssrf_validation_allows_safe(url: str, provider: str) -> None:
    assert isinstance(validate_ai_base_url(url, provider), str)


def test_vision_upload_and_paste_enforce_size_limit(store: DataStore) -> None:
    app = create_app(store=store, start_workers=False)
    client = TestClient(app)

    oversized = b"x" * (MAX_UPLOAD_IMAGE_BYTES + 1024)
    r_up = client.post("/api/vision/upload", files={"file": ("big.png", oversized, "image/png")})
    assert r_up.status_code == 413

    b64_big = base64.b64encode(oversized).decode("ascii")
    r_paste = client.post("/api/vision/paste", json={"image_base64": b64_big})
    assert r_paste.status_code == 413


def test_live_tts_worker_path_sandbox_and_token(tmp_path: Path) -> None:
    mod = _load_live_server_module()

    assert mod.check_auth_token("secret-123", "secret-123") is True
    assert mod.check_auth_token("wrong", "secret-123") is False
    assert mod.check_auth_token(None, "secret-123") is False
    assert mod.check_auth_token("secret-123", "") is False

    ref_dir = tmp_path / "voices"
    out_dir = tmp_path / "packs"
    outside_dir = tmp_path / "outside"
    ref_dir.mkdir()
    out_dir.mkdir()
    outside_dir.mkdir()

    valid_ref = ref_dir / "taffy.wav"
    valid_ref.write_bytes(b"RIFF" + b"\x00" * 64)
    outside_ref = outside_dir / "evil.wav"
    outside_ref.write_bytes(b"RIFF" + b"\x00" * 64)

    ref_ok, out_ok = mod.validate_synthesize_paths(
        str(valid_ref),
        str(out_dir / "taffy" / "actions" / "abc.wav"),
        [ref_dir],
        out_dir,
    )
    assert ref_ok == valid_ref.resolve()
    assert out_ok == (out_dir / "taffy" / "actions" / "abc.wav").resolve()

    with pytest.raises(PermissionError):
        mod.validate_synthesize_paths(str(outside_ref), str(out_dir / "a.wav"), [ref_dir], out_dir)
    with pytest.raises(PermissionError):
        mod.validate_synthesize_paths(str(valid_ref), str(outside_dir / "evil.wav"), [ref_dir], out_dir)
    with pytest.raises(PermissionError):
        mod.validate_synthesize_paths(str(valid_ref), str(out_dir / "evil.txt"), [ref_dir], out_dir)
    with pytest.raises(FileNotFoundError):
        mod.validate_synthesize_paths(str(ref_dir / "missing.wav"), str(out_dir / "a.wav"), [ref_dir], out_dir)


def test_lan_admin_guard_allows_local_and_blocks_unauthenticated_remote(store: DataStore) -> None:
    app = create_app(store=store, start_workers=False, lan_token="lan-secret-42")
    local_client = TestClient(app)
    assert local_client.post("/api/ai/config", json={"enabled": False}).status_code == 200

    remote_client = TestClient(app, client=("192.168.1.50", 54321))
    assert remote_client.get("/api/state").status_code == 200
    assert remote_client.post("/api/ai/config", json={"enabled": False}).status_code == 403
    assert remote_client.post("/api/vision/scan-now").status_code == 403
    assert remote_client.get("/api/ai/ollama/models").status_code == 403
    assert (
        remote_client.post(
            "/api/ai/config",
            json={"enabled": False},
            headers={"X-HexCoach-Token": "wrong"},
        ).status_code
        == 403
    )
    assert (
        remote_client.post(
            "/api/ai/config",
            json={"enabled": False},
            headers={"X-HexCoach-Token": "lan-secret-42"},
        ).status_code
        == 200
    )
