"""Shared pytest fixtures ensuring tests never touch real local AI config or call live cloud APIs."""

from __future__ import annotations

from pathlib import Path

import pytest

from hextool.ai_advisor import AIAdvisor

REAL_AI_CONFIG_PATH = (Path(__file__).resolve().parent.parent / "data_cache" / "ai_config.json").resolve()


@pytest.fixture(autouse=True)
def isolate_real_ai_config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect any AIAdvisor pointed at the repo's real data_cache/ai_config.json into tmp_path."""
    orig_init = AIAdvisor.__init__

    def _patched_init(self: AIAdvisor, config_path: Path, on_update=None) -> None:
        cfg_p = Path(config_path)
        try:
            if cfg_p.resolve() == REAL_AI_CONFIG_PATH:
                cfg_p = tmp_path / "isolated_ai_config.json"
        except Exception:
            pass
        orig_init(self, cfg_p, on_update=on_update)

    monkeypatch.setattr(AIAdvisor, "__init__", _patched_init)
