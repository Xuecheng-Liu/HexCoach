"""Shared pytest fixtures ensuring hermetic offline tests with zero real-cache side effects."""

from __future__ import annotations

from pathlib import Path

import pytest

from hextool.ai_advisor import AIAdvisor
from hextool.data_store import DataStore
from hextool.server import AppController

REPO_ROOT = Path(__file__).resolve().parent.parent
FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "mini_dataset"
REAL_DATA_CACHE_DIR = (REPO_ROOT / "data_cache").resolve()
REAL_AI_CONFIG_PATH = (REAL_DATA_CACHE_DIR / "ai_config.json").resolve()
REAL_USER_PREFS_PATH = (REAL_DATA_CACHE_DIR / "user_prefs.json").resolve()


@pytest.fixture(scope="module")
def store() -> DataStore:
    """Load the compact, deterministic offline test fixture (zero network calls)."""
    ds = DataStore(cache_dir=FIXTURE_DIR)
    ds.load()
    return ds


@pytest.fixture(autouse=True)
def isolate_real_user_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect any AIAdvisor or AppController pointed at real data_cache files into tmp_path."""
    orig_ai_init = AIAdvisor.__init__
    orig_ctrl_init = AppController.__init__

    def _patched_ai_init(self: AIAdvisor, config_path: Path, on_update=None) -> None:
        cfg_p = Path(config_path)
        try:
            resolved = cfg_p.resolve()
            if resolved == REAL_AI_CONFIG_PATH or resolved.parent == FIXTURE_DIR.resolve():
                cfg_p = tmp_path / "isolated_ai_config.json"
        except OSError:
            pass
        orig_ai_init(self, cfg_p, on_update=on_update)

    def _patched_ctrl_init(self: AppController, store: DataStore, start_workers: bool = True) -> None:
        orig_ctrl_init(self, store, start_workers=start_workers)
        try:
            resolved = self.user_prefs_path.resolve()
            if resolved == REAL_USER_PREFS_PATH or resolved.parent == FIXTURE_DIR.resolve():
                self.user_prefs_path = tmp_path / "isolated_user_prefs.json"
        except OSError:
            pass

    monkeypatch.setattr(AIAdvisor, "__init__", _patched_ai_init)
    monkeypatch.setattr(AppController, "__init__", _patched_ctrl_init)
