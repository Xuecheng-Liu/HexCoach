"""Data synchronization, incremental ETag/SHA-256 caching, and NA patch-gap bridge.

Combines:
1. Statistical win rates from `czgreat/aramhex-data` (CC BY-NC 4.0) via 4KB `latest.json` SHA-256 diffing
2. Multilingual KIWI augment & shard mappings from `czgreat/aramhex` (MIT) with HTTP ETag caching
3. Riot Data Dragon (`ddragon.leagueoflegends.com`) for live NA patch detection, champion stats, and portraits
4. CommunityDragon (`default`, `zh_my`, `zh_tw`, `zh_cn` `cherry-augments.json`) for Day-1 NA patch-gap
   multilingual augment names (`ARAM_*` / `KIWI_*`), icons, and tooltips
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import requests

from .tags import AUGMENT_TAG_LABELS_CN, AUGMENT_TAG_LABELS_EN, classify_augment, classify_hero

log = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CACHE_DIR = ROOT_DIR / "data_cache"

ARAMHEX_DATA_RAW = "https://raw.githubusercontent.com/czgreat/aramhex-data/main"
ARAMHEX_APP_RAW = "https://raw.githubusercontent.com/czgreat/aramhex/main"
DDRAGON_BASE = "https://ddragon.leagueoflegends.com"
CDRAGON_GLOBAL_BASE = (
    "https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global"
)

STATS_FILES_WANTED: tuple[str, ...] = (
    "meta.json",
    "augments.json",
    "heroes.json",
    "hero_augments.json",
    "bands/high/heroes.json",
    "bands/high/hero_augments.json",
    "bands/mid/heroes.json",
    "bands/mid/hero_augments.json",
    "bands/casual/heroes.json",
    "bands/casual/hero_augments.json",
    "core_builds.json",
    "hero_augment_items.json",
    "hero_items.json",
    "item_metadata.json",
)

AUX_TARGETS: tuple[tuple[str, str, bool], ...] = (
    ("i18n.json", f"{ARAMHEX_APP_RAW}/lolhex/data/i18n.json", True),
    ("static_bundled.json", f"{ARAMHEX_APP_RAW}/lolhex/data/static_bundled.json", True),
    ("augment_aliases.json", f"{ARAMHEX_APP_RAW}/lolhex/data/augment_aliases.json", False),
    ("cherry_augments_en.json", f"{CDRAGON_GLOBAL_BASE}/default/v1/cherry-augments.json", False),
    ("cherry_augments_zh_my.json", f"{CDRAGON_GLOBAL_BASE}/zh_my/v1/cherry-augments.json", False),
    ("cherry_augments_zh_tw.json", f"{CDRAGON_GLOBAL_BASE}/zh_tw/v1/cherry-augments.json", False),
    ("cherry_augments_zh_cn.json", f"{CDRAGON_GLOBAL_BASE}/zh_cn/v1/cherry-augments.json", False),
    ("items_en.json", f"{CDRAGON_GLOBAL_BASE}/default/v1/items.json", False),
    ("items_zh_my.json", f"{CDRAGON_GLOBAL_BASE}/zh_my/v1/items.json", False),
    ("items_zh_tw.json", f"{CDRAGON_GLOBAL_BASE}/zh_tw/v1/items.json", False),
    ("items_zh_cn.json", f"{CDRAGON_GLOBAL_BASE}/zh_cn/v1/items.json", False),
)

RARITY_FIX: dict[str, str] = {
    "2078": "gold",  # Chain Lightning / 连锁反应: gold in-game
}

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"@[^@]+@")
_PATCH_MM_RE = re.compile(r"(\d+)\.(\d+)")


def parse_major_minor(version_str: str | None) -> tuple[int, int] | None:
    """Extract `(major, minor)` integers from a patch string like `'16.24'` or `'16.24.1'`."""
    if not version_str:
        return None
    m = _PATCH_MM_RE.search(str(version_str))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)))


def _clean_tooltip(raw: str) -> str:
    if not raw:
        return ""
    s = _BR_RE.sub(" ", raw)
    s = _HTML_TAG_RE.sub("", s)
    s = _PLACEHOLDER_RE.sub("X", s)
    return re.sub(r"\s+", " ", s).strip()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _atomic_write_bytes(dest: Path, raw: bytes) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.{threading.get_ident()}.part")
    try:
        tmp.write_bytes(raw)
        tmp.replace(dest)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _norm_lookup_key(text: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (text or "").lower())


class DataStore:
    """In-memory indexed game data & ARAM: Mayhem statistics with incremental hot-sync."""

    def __init__(self, cache_dir: Path = DEFAULT_CACHE_DIR) -> None:
        self.cache_dir = Path(cache_dir)
        self.stats_dir = self.cache_dir / "stats"
        # Note: avoid `aux` directory name because `AUX` is a reserved DOS device name on Windows
        self.aux_dir = self.cache_dir / "static_meta"
        self.sync_meta_path = self.cache_dir / "sync_meta.json"
        self._migrate_legacy_aux_dir()

        self.latest: dict[str, Any] = {}
        self.meta: dict[str, Any] = {}
        self.sync_meta: dict[str, Any] = {}
        self.ddragon_version: str = "16.24.1"
        self.last_synced_at: float = 0.0
        self.last_checked_at: float = 0.0
        self.last_updated_at: float = 0.0
        self.last_check_result: str = "never"
        self.last_summary: str = ""
        self.last_error: str = ""

        # Indexed records
        self.heroes: dict[str, dict[str, Any]] = {}
        self.hero_key_index: dict[str, str] = {}  # normalized alias/en/cn -> hero_id
        self.augments: dict[str, dict[str, Any]] = {}
        self.shards_en: list[str] = []
        self.shards_all: list[str] = []
        self.trad_map: dict[str, str] = {}
        self.trad_skip: list[str] = []
        self.augment_aliases: dict[str, list[str]] = {}
        self.augment_exact_aliases: dict[str, list[str]] = {}

        # Stats by band: band ("all", "high", "mid", "casual") -> dict
        self.hero_stats: dict[str, dict[str, dict[str, Any]]] = {}
        self.hero_augment_stats: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
        self.core_builds: dict[str, list[dict[str, Any]]] = {}
        self.destiny_items: dict[str, Any] = {}
        self.hero_items: dict[str, dict[str, dict[str, Any]]] = {}
        self.items: dict[str, dict[str, Any]] = {}

    def _migrate_legacy_aux_dir(self) -> None:
        """Migrate files from legacy `data_cache/aux` folder if present."""
        try:
            raw_target = self.cache_dir.resolve() / "aux"
            legacy = Path(f"\\\\?\\{raw_target}") if sys.platform == "win32" else raw_target
            if not legacy.is_dir():
                return
            self.aux_dir.mkdir(parents=True, exist_ok=True)
            for src in list(legacy.iterdir()):
                if not src.is_file():
                    continue
                dst_name = "cherry_augments_en.json" if src.name == "cherry_augments.json" else src.name
                dst = self.aux_dir / dst_name
                if not dst.is_file():
                    _atomic_write_bytes(dst, src.read_bytes())
                try:
                    src.unlink()
                except OSError:
                    pass
            try:
                legacy.rmdir()
            except OSError:
                pass
        except Exception as exc:
            log.debug("Legacy aux migration skipped: %s", exc)

    # ------------------------------------------------------------------
    # NA Patch-Day Gap Detection (Scheme C)
    # ------------------------------------------------------------------

    def get_patch_gap_info(self, client_version: str = "") -> dict[str, Any]:
        """Compare live NA game/DataDragon patch vs `aramhex-data` statistical snapshot patch."""
        stats_patch = str(self.latest.get("patch") or "")
        stats_mm = parse_major_minor(stats_patch)
        candidates: list[tuple[int, int]] = []
        if stats_mm:
            candidates.append(stats_mm)
            for ver in (self.ddragon_version, client_version):
                mm = parse_major_minor(ver)
                # Guard `abs(major_diff) <= 2` against internal season-offset strings (e.g. 26.x vs 16.x)
                if mm and abs(mm[0] - stats_mm[0]) <= 2:
                    candidates.append(mm)

        live_mm = max(candidates) if candidates else stats_mm
        active = bool(stats_mm and live_mm and live_mm > stats_mm)
        client_patch = f"{live_mm[0]}.{live_mm[1]}" if live_mm else stats_patch
        note = (
            f"美服已更新至 {client_patch}，统计库暂为 {stats_patch}：新卡四语种 OCR 已就绪，后台已切换为每 1 小时追更"
            if active
            else ""
        )
        return {
            "active": active,
            "client_patch": client_patch,
            "stats_patch": stats_patch,
            "note": note,
        }

    def is_patch_gap_active(self, client_version: str = "") -> bool:
        return bool(self.get_patch_gap_info(client_version).get("active"))

    # ------------------------------------------------------------------
    # Incremental Sync from Upstream (Scheme A + C)
    # ------------------------------------------------------------------

    def _load_sync_meta(self) -> dict[str, Any]:
        meta = self._read_json(self.sync_meta_path, {})
        if not isinstance(meta, dict):
            meta = {}
        meta.setdefault("etags", {})
        return meta

    def _save_sync_meta(self, meta: dict[str, Any]) -> None:
        self.sync_meta = meta
        self.last_checked_at = float(meta.get("last_checked_at") or 0.0)
        self.last_updated_at = float(meta.get("last_updated_at") or 0.0)
        self.last_check_result = str(meta.get("last_check_result") or "unknown")
        self.last_summary = str(meta.get("last_summary") or "")
        self.last_error = str(meta.get("last_error") or "")
        _atomic_write_bytes(
            self.sync_meta_path,
            json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"),
        )

    def sync(self, force: bool = False, timeout: float = 25.0) -> dict[str, Any]:
        """Incrementally check and update cached JSON datasets from upstream sources.

        - `force=False`: Fast incremental check (~0.3-1.2s when up-to-date). Fetches 4KB `latest.json`
          to diff SHA-256 hashes, uses HTTP `If-None-Match` (ETag) / `If-Modified-Since` for static/CDragon
          files, and checks Data Dragon `versions.json` before downloading `champion.json`.
        - `force=True`: Re-verifies and re-downloads all upstream resources unconditionally.
        """
        self.stats_dir.mkdir(parents=True, exist_ok=True)
        self.aux_dir.mkdir(parents=True, exist_ok=True)

        meta = self._load_sync_meta()
        etags: dict[str, dict[str, str]] = meta.get("etags") or {}
        etags_lock = threading.Lock()

        old_latest = self._read_json(self.stats_dir / "latest.json", {})
        old_patch = str(old_latest.get("patch") or "")
        old_seq = int(old_latest.get("seq") or 0)
        old_matches = int(old_latest.get("matches") or 0)

        session = requests.Session()
        session.headers.update({"User-Agent": "HexCoach-Personal/0.2"})

        updated_files: list[str] = []
        used_offline_manifest = False

        # 1. Fetch 4KB `latest.json` from `aramhex-data` (bypass CDN staleness via Cache-Control)
        latest_path = self.stats_dir / "latest.json"
        try:
            resp = session.get(
                f"{ARAMHEX_DATA_RAW}/latest.json",
                headers={"Cache-Control": "no-cache"},
                timeout=min(12.0, timeout),
            )
            resp.raise_for_status()
            latest = resp.json()
            raw_latest = json.dumps(latest, ensure_ascii=False, indent=2).encode("utf-8")
            if _sha256_file(latest_path) != _sha256_bytes(raw_latest):
                _atomic_write_bytes(latest_path, raw_latest)
                updated_files.append("latest.json")
        except Exception as exc:
            if not latest_path.is_file():
                err_msg = f"无法连接 aramhex-data 获取 latest.json: {exc}"
                meta.update({
                    "last_checked_at": time.time(),
                    "last_check_result": "error",
                    "last_error": err_msg,
                })
                self._save_sync_meta(meta)
                raise RuntimeError(err_msg) from exc
            log.warning("Using cached latest.json (%s)", exc)
            used_offline_manifest = True
            latest = old_latest

        patch_path = latest["path"]
        manifest_files: dict[str, dict[str, Any]] = latest.get("files") or {}

        to_fetch: list[tuple[str, str, Path]] = []
        for rel in STATS_FILES_WANTED:
            info = manifest_files.get(rel)
            if not info:
                continue
            dest = self.stats_dir / rel
            expected_sha = info.get("sha256", "")
            if not force and dest.is_file() and expected_sha and _sha256_file(dest) == expected_sha:
                continue
            url = f"{ARAMHEX_DATA_RAW}/{patch_path}/{rel}"
            to_fetch.append((rel, url, dest))

        def _download_stat(item: tuple[str, str, Path]) -> str:
            rel, url, dest = item
            r = session.get(url, timeout=timeout)
            r.raise_for_status()
            raw = r.content
            expected = (manifest_files.get(rel) or {}).get("sha256")
            if expected and _sha256_bytes(raw) != expected:
                raise ValueError(f"SHA-256 mismatch for {rel}")
            _atomic_write_bytes(dest, raw)
            return rel

        if to_fetch:
            with ThreadPoolExecutor(max_workers=6) as pool:
                futures = [pool.submit(_download_stat, item) for item in to_fetch]
                for fut in as_completed(futures):
                    updated_files.append(fut.result())

        # 2. Fetch auxiliary multilingual & CommunityDragon definitions via ETag conditional GET
        def _fetch_aux(target: tuple[str, str, bool]) -> str | None:
            fname, url, required = target
            dest = self.aux_dir / fname
            req_headers: dict[str, str] = {}
            if not force and dest.is_file():
                cached_tag = etags.get(url) or {}
                if cached_tag.get("etag"):
                    req_headers["If-None-Match"] = cached_tag["etag"]
                if cached_tag.get("last_modified"):
                    req_headers["If-Modified-Since"] = cached_tag["last_modified"]
            try:
                r = session.get(url, headers=req_headers, timeout=timeout)
                if r.status_code == 304 and dest.is_file():
                    return None
                r.raise_for_status()
                raw = r.content
                # Ensure valid JSON payload before overwriting cache
                json.loads(raw.decode("utf-8"))
                changed = _sha256_file(dest) != _sha256_bytes(raw)
                if changed or force or not dest.is_file():
                    _atomic_write_bytes(dest, raw)
                with etags_lock:
                    etags[url] = {
                        "etag": r.headers.get("ETag", ""),
                        "last_modified": r.headers.get("Last-Modified", ""),
                    }
                return f"static_meta/{fname}" if changed else None
            except Exception as exc:
                if required and not dest.is_file():
                    raise RuntimeError(f"Failed to download required file {fname}: {exc}") from exc
                log.warning("Optional/cached aux fetch skipped for %s: %s", fname, exc)
                return None

        with ThreadPoolExecutor(max_workers=5) as pool:
            aux_futs = [pool.submit(_fetch_aux, t) for t in AUX_TARGETS]
            for aux_fut in as_completed(aux_futs):
                res_name = aux_fut.result()
                if res_name:
                    updated_files.append(res_name)

        # 3. Check Data Dragon `versions.json` (tiny 3KB check) -> update `champion.json` on new NA patch!
        i18n_data = self._read_json(self.aux_dir / "i18n.json", {})
        dd_ver_file = self.aux_dir / "ddragon_version.txt"
        dd_champ_file = self.aux_dir / "ddragon_champions_en.json"
        cached_dd_ver = (
            dd_ver_file.read_text(encoding="utf-8").strip()
            if dd_ver_file.is_file()
            else ""
        )
        target_dd_ver = cached_dd_ver or str(i18n_data.get("ddragon") or "16.24.1")
        try:
            vr = session.get(f"{DDRAGON_BASE}/api/versions.json", timeout=10)
            if vr.ok:
                versions = vr.json()
                if isinstance(versions, list) and versions:
                    target_dd_ver = str(versions[0])
            if force or not dd_champ_file.is_file() or target_dd_ver != cached_dd_ver:
                cr = session.get(
                    f"{DDRAGON_BASE}/cdn/{target_dd_ver}/data/en_US/champion.json",
                    timeout=timeout,
                )
                cr.raise_for_status()
                raw_champ = cr.content
                json.loads(raw_champ.decode("utf-8"))
                changed_dd = _sha256_file(dd_champ_file) != _sha256_bytes(raw_champ)
                _atomic_write_bytes(dd_champ_file, raw_champ)
                _atomic_write_bytes(dd_ver_file, target_dd_ver.encode("utf-8"))
                if changed_dd or target_dd_ver != cached_dd_ver:
                    updated_files.append(f"ddragon/{target_dd_ver}")
        except Exception as exc:
            log.warning("Data Dragon version check/fetch skipped: %s", exc)

        self.load()

        now = time.time()
        new_patch = str(self.latest.get("patch") or "")
        new_seq = int(self.latest.get("seq") or 0)
        new_matches = int(self.latest.get("matches") or 0)
        matches_delta = (new_matches - old_matches) if old_matches > 0 else 0
        changed = bool(updated_files) or (old_patch, old_seq) != (new_patch, new_seq)

        if used_offline_manifest:
            result_code = "offline_cached"
            summary = f"网络暂不可达，继续使用本地缓存 ({new_patch} #{new_seq})"
        elif changed:
            result_code = "updated"
            delta_txt = f"，新增 {matches_delta / 1e4:.1f} 万场样本" if matches_delta > 0 else ""
            summary = f"已更新至 {new_patch} (#{new_seq}) · 共更新 {len(updated_files)} 个文件{delta_txt}"
        else:
            result_code = "up_to_date"
            summary = f"已是最新数据 ({new_patch} #{new_seq} · {new_matches / 1e6:.1f}M 场)"

        meta["etags"] = etags
        meta["last_checked_at"] = now
        if changed or not meta.get("last_updated_at"):
            meta["last_updated_at"] = now
        meta["last_check_result"] = result_code
        meta["last_summary"] = summary
        meta["last_error"] = ""
        self._save_sync_meta(meta)
        self.last_synced_at = self.last_updated_at

        return {
            "changed": changed,
            "old_patch": old_patch,
            "old_seq": old_seq,
            "patch": new_patch,
            "seq": new_seq,
            "matches": new_matches,
            "matches_delta": matches_delta,
            "ddragon_version": self.ddragon_version,
            "updated_files": sorted(updated_files),
            "heroes_count": len(self.heroes),
            "augments_count": len(self.augments),
            "checked_at": self.last_checked_at,
            "updated_at": self.last_updated_at,
            "result": result_code,
            "summary": summary,
            "patch_gap": self.get_patch_gap_info(),
        }

    def load_or_sync(self) -> None:
        """Fast-load from disk cache if complete (0 startup wait); otherwise run initial sync()."""
        needed = [
            self.stats_dir / "latest.json",
            self.stats_dir / "heroes.json",
            self.stats_dir / "hero_augments.json",
            self.stats_dir / "augments.json",
            self.aux_dir / "i18n.json",
            self.aux_dir / "static_bundled.json",
        ]
        if all(p.is_file() for p in needed):
            self.load()
            meta = self._load_sync_meta()
            self.sync_meta = meta
            fallback_mtime = (self.stats_dir / "latest.json").stat().st_mtime
            self.last_checked_at = float(meta.get("last_checked_at") or 0.0)
            self.last_updated_at = float(meta.get("last_updated_at") or fallback_mtime)
            self.last_synced_at = self.last_updated_at
            self.last_check_result = str(meta.get("last_check_result") or "cached")
            self.last_summary = str(meta.get("last_summary") or "")
            self.last_error = str(meta.get("last_error") or "")
        else:
            self.sync(force=False)

    # ------------------------------------------------------------------
    # Load & index
    # ------------------------------------------------------------------

    def _read_json(self, path: Path, default: Any = None) -> Any:
        if not path.is_file():
            return {} if default is None else default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            log.warning("Failed reading JSON %s: %s", path, exc)
            return {} if default is None else default

    @staticmethod
    def _index_cdragon_augments(raw_list: Any) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if isinstance(raw_list, list):
            for entry in raw_list:
                if isinstance(entry, dict) and entry.get("id") is not None:
                    out[str(entry["id"])] = entry
        return out

    @staticmethod
    def _index_cdragon_items(raw_list: Any) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        if isinstance(raw_list, list):
            for entry in raw_list:
                if isinstance(entry, dict) and entry.get("id") is not None:
                    out[str(entry["id"])] = entry
        return out

    def load(self) -> None:
        self.latest = self._read_json(self.stats_dir / "latest.json", {})
        self.meta = self._read_json(self.stats_dir / "meta.json", {})
        i18n = self._read_json(self.aux_dir / "i18n.json", {})
        sb = self._read_json(self.aux_dir / "static_bundled.json", {})
        aliases_raw = self._read_json(self.aux_dir / "augment_aliases.json", {})

        cherry_en = self._index_cdragon_augments(
            self._read_json(self.aux_dir / "cherry_augments_en.json", [])
        )
        cherry_my = self._index_cdragon_augments(
            self._read_json(self.aux_dir / "cherry_augments_zh_my.json", [])
        )
        cherry_tw = self._index_cdragon_augments(
            self._read_json(self.aux_dir / "cherry_augments_zh_tw.json", [])
        )
        cherry_cn = self._index_cdragon_augments(
            self._read_json(self.aux_dir / "cherry_augments_zh_cn.json", [])
        )
        dd_champs_raw = self._read_json(self.aux_dir / "ddragon_champions_en.json", {})

        self.trad_map = {
            str(k): str(v)
            for k, v in (i18n.get("trad") or {}).items()
            if len(str(k)) == 1 and len(str(v)) == 1
        }
        self.trad_skip = [str(x) for x in (i18n.get("trad_skip") or [])]
        self.augment_aliases = {
            str(k): [str(x) for x in (v or [])]
            for k, v in (aliases_raw.get("aliases") or {}).items()
        }
        self.augment_exact_aliases = {
            str(k): [str(x) for x in (v or [])]
            for k, v in (aliases_raw.get("exact_only") or {}).items()
        }

        dd_ver_file = self.aux_dir / "ddragon_version.txt"
        if dd_ver_file.is_file():
            self.ddragon_version = dd_ver_file.read_text(encoding="utf-8").strip() or "16.24.1"
        else:
            self.ddragon_version = i18n.get("ddragon") or "16.24.1"

        patch_gap = self.is_patch_gap_active()

        # Shards (stat anvils) to ignore during OCR
        shards_dict = i18n.get("shards") or {}
        self.shards_en = list(shards_dict.get("en_US") or [])
        all_shards: list[str] = []
        for names in shards_dict.values():
            for n in names or []:
                if n not in all_shards:
                    all_shards.append(n)
        self.shards_all = all_shards

        # Stats by band
        self.hero_stats = {
            "all": self._read_json(self.stats_dir / "heroes.json", {}),
            "high": self._read_json(self.stats_dir / "bands/high/heroes.json", {}),
            "mid": self._read_json(self.stats_dir / "bands/mid/heroes.json", {}),
            "casual": self._read_json(self.stats_dir / "bands/casual/heroes.json", {}),
        }
        self.hero_augment_stats = {
            "all": self._read_json(self.stats_dir / "hero_augments.json", {}),
            "high": self._read_json(self.stats_dir / "bands/high/hero_augments.json", {}),
            "mid": self._read_json(self.stats_dir / "bands/mid/hero_augments.json", {}),
            "casual": self._read_json(self.stats_dir / "bands/casual/hero_augments.json", {}),
        }
        self.core_builds = self._read_json(self.stats_dir / "core_builds.json", {})
        self.destiny_items = self._read_json(self.stats_dir / "hero_augment_items.json", {})
        self.hero_items = self._read_json(self.stats_dir / "hero_items.json", {})

        # Items metadata merged with 4-locale CommunityDragon items.json
        raw_items = self._read_json(self.stats_dir / "item_metadata.json", {})
        sb_items = sb.get("items") or {}
        cd_items_en = self._index_cdragon_items(self._read_json(self.aux_dir / "items_en.json", []))
        cd_items_my = self._index_cdragon_items(self._read_json(self.aux_dir / "items_zh_my.json", []))
        cd_items_tw = self._index_cdragon_items(self._read_json(self.aux_dir / "items_zh_tw.json", []))
        cd_items_cn = self._index_cdragon_items(self._read_json(self.aux_dir / "items_zh_cn.json", []))

        self.items = {}
        for iid in set(raw_items) | set(sb_items) | set(cd_items_en):
            sid = str(iid)
            ri = raw_items.get(sid) or {}
            si = sb_items.get(sid) or {}
            ce = cd_items_en.get(sid) or {}
            cm = cd_items_my.get(sid) or {}
            ct = cd_items_tw.get(sid) or {}
            cc = cd_items_cn.get(sid) or {}

            name_cn = (
                ri.get("name")
                or cc.get("name")
                or si.get("name")
                or cm.get("name")
                or ce.get("name")
                or sid
            )
            name_my = cm.get("name") or name_cn
            name_tw = ct.get("name") or name_my
            name_en = ce.get("name") or name_cn
            desc_cn = _clean_tooltip(str(cc.get("description") or cm.get("description") or ct.get("description") or ""))
            desc_en = _clean_tooltip(str(ce.get("description") or ""))

            price_total = int(ri.get("total") or ce.get("priceTotal") or 0)
            price_combine = int(ce.get("price") or 0)
            from_ids = [str(x) for x in (ce.get("from") or [])]
            into_ids = [str(x) for x in (ri.get("into") or ce.get("to") or [])]
            types = [str(t) for t in (ri.get("types") or ce.get("categories") or [])]
            is_boot = "Boots" in types
            category = str(
                ri.get("category")
                or ("complete_equipment" if (price_total >= 2000 and not into_ids and not is_boot) else "other")
            )
            is_completed = (category == "complete_equipment") and (not is_boot)

            cd_icon_path = str(ce.get("iconPath") or "")
            if cd_icon_path.startswith("/lol-game-data/assets/"):
                rel_asset = cd_icon_path[len("/lol-game-data/assets/"):].lower()
                cdragon_icon = f"{CDRAGON_GLOBAL_BASE}/default/{rel_asset}"
            else:
                cdragon_icon = ""

            dd_icon = f"{DDRAGON_BASE}/cdn/{self.ddragon_version}/img/item/{sid}.png"
            ri_icon = str(ri.get("icon") or si.get("icon") or "")
            if len(sid) == 4 and sid.isdigit():
                icon_url = dd_icon
                fallback_icon = ri_icon or cdragon_icon
            else:
                icon_url = ri_icon or cdragon_icon or dd_icon
                fallback_icon = cdragon_icon or ri_icon

            self.items[sid] = {
                "id": sid,
                "name_cn": str(name_cn),
                "name_my": str(name_my),
                "name_tw": str(name_tw),
                "name_en": str(name_en),
                "desc_cn": desc_cn,
                "desc_en": desc_en,
                "price_total": price_total,
                "price_combine": price_combine,
                "from_ids": from_ids,
                "into_ids": into_ids,
                "types": types,
                "is_boot": is_boot,
                "category": category,
                "is_completed": is_completed,
                "icon": icon_url,
                "fallback_icon": fallback_icon,
            }

        # Index Data Dragon champions by numeric key
        dd_by_key: dict[str, dict[str, Any]] = {}
        for _alias_key, cobj in (dd_champs_raw.get("data") or {}).items():
            if isinstance(cobj, dict) and cobj.get("key"):
                dd_by_key[str(cobj["key"])] = cobj

        # Build unified heroes dict
        sb_heroes = sb.get("heroes") or {}
        i18n_heroes = i18n.get("heroes") or {}
        all_hids = set(self.hero_stats["all"]) | set(sb_heroes) | set(dd_by_key)
        self.heroes = {}
        self.hero_key_index = {}

        for hid in sorted(all_hids, key=lambda x: int(x) if str(x).isdigit() else 99999):
            sh = sb_heroes.get(hid) or {}
            ih = i18n_heroes.get(hid) or {}
            dd = dd_by_key.get(hid) or {}
            st = self.hero_stats["all"].get(hid) or {}

            alias = dd.get("id") or sh.get("alias") or f"Hero{hid}"
            en_pair = ih.get("en_US") or []
            tw_pair = ih.get("zh_TW") or []
            my_pair = ih.get("zh_MY") or []
            name_en = dd.get("name") or (en_pair[0] if en_pair else alias)
            title_en = dd.get("title") or (en_pair[1] if len(en_pair) > 1 else "")
            name_cn = st.get("name") or sh.get("name") or name_en
            title_cn = st.get("title") or sh.get("nick") or ""
            name_my = (my_pair[0] if my_pair else "") or name_cn
            name_tw = (tw_pair[0] if tw_pair else "") or name_my
            roles = [r.lower() for r in (dd.get("tags") or sh.get("roles") or [])]

            combat = classify_hero(
                alias=alias,
                roles=roles,
                dd_info=dd.get("info"),
                dd_stats=dd.get("stats"),
            )
            icon_url = f"{DDRAGON_BASE}/cdn/{self.ddragon_version}/img/champion/{alias}.png"

            hero_record = {
                "id": str(hid),
                "alias": alias,
                "name_en": name_en,
                "title_en": title_en,
                "name_cn": name_cn,
                "title_cn": title_cn,
                "name_my": name_my,
                "name_tw": name_tw,
                "roles": roles,
                "icon": icon_url,
                "win_rate": st.get("win_rate", 0.50),
                "pick_rate": st.get("pick_rate", 0.0),
                "games": st.get("games", 0),
                "rank": st.get("rank"),
                "keywords": sh.get("keywords", ""),
                **combat,
            }
            self.heroes[str(hid)] = hero_record

            for candidate in (
                str(hid), alias, name_en, name_cn, title_cn,
                *my_pair, *tw_pair, *(ih.get("zh_CN") or []),
            ):
                nk = _norm_lookup_key(candidate)
                if nk:
                    self.hero_key_index[nk] = str(hid)

        # Build unified augments dict (including Day-1 CDragon `ARAM_*` / `KIWI_*` augments!)
        stat_augs = self._read_json(self.stats_dir / "augments.json", {})
        sb_augs = sb.get("augments") or {}
        i18n_augs = i18n.get("augments") or {}
        cdragon_aram_ids = {
            aid
            for aid, entry in cherry_en.items()
            if str(entry.get("augmentNameId") or "").upper().startswith(("ARAM_", "KIWI_"))
        }
        all_aids = set(stat_augs) | set(sb_augs) | set(i18n_augs) | cdragon_aram_ids

        self.augments = {}
        for aid in sorted(all_aids, key=lambda x: int(x) if str(x).isdigit() else 99999):
            sa = stat_augs.get(aid) or {}
            sba = sb_augs.get(aid) or {}
            ia = i18n_augs.get(aid) or {}
            ca_en = cherry_en.get(aid) or {}
            ca_my = cherry_my.get(aid) or {}
            ca_tw = cherry_tw.get(aid) or {}
            ca_cn = cherry_cn.get(aid) or {}

            cd_en_name = str(ca_en.get("nameTRA") or ca_en.get("name") or "").strip()
            cd_my_name = str(ca_my.get("nameTRA") or ca_my.get("name") or "").strip()
            cd_tw_name = str(ca_tw.get("nameTRA") or ca_tw.get("name") or "").strip()
            cd_cn_name = str(ca_cn.get("nameTRA") or ca_cn.get("name") or "").strip()

            rarity = (
                RARITY_FIX.get(str(aid))
                or sa.get("rarity")
                or sba.get("rarity")
                or str(ca_en.get("rarity", "")).replace("k", "").lower()
                or "silver"
            )
            if rarity not in ("silver", "gold", "prismatic"):
                rarity = "silver"

            base_cn = sa.get("name") or sba.get("name") or ia.get("zh_CN") or cd_cn_name or ia.get("zh_TW") or cd_en_name or f"Augment {aid}"
            base_my = ia.get("zh_MY") or cd_my_name or base_cn
            base_tw = ia.get("zh_TW") or cd_tw_name or base_my
            base_en = ia.get("en_US") or cd_en_name or sba.get("en") or base_cn

            # During NA Day-1 patch gap, prefer live CommunityDragon localized names if Riot renamed a card
            name_cn = (cd_cn_name or base_cn) if patch_gap else base_cn
            name_my = (cd_my_name or base_my) if patch_gap else base_my
            name_tw = (cd_tw_name or base_tw) if patch_gap else base_tw
            name_en = (cd_en_name or base_en) if patch_gap else base_en

            # Keep ALL historical + live CDragon localized variants in `ocr_aliases` so OCR recognizes both!
            extra_ocr_variants: list[str] = list(self.augment_aliases.get(str(aid), []))
            for cand in (base_cn, base_my, base_tw, base_en, cd_cn_name, cd_my_name, cd_tw_name, cd_en_name):
                if cand and cand not in extra_ocr_variants:
                    extra_ocr_variants.append(cand)

            desc_cn = _clean_tooltip(
                sba.get("desc")
                or ca_my.get("desc")
                or ca_cn.get("desc")
                or ca_my.get("summaryDescription")
                or ""
            )
            desc_en = _clean_tooltip(ca_en.get("desc") or ca_en.get("summaryDescription") or "")

            cd_icon_path = str(ca_en.get("augmentSmallIconPath") or "")
            if cd_icon_path.startswith("/lol-game-data/assets/"):
                rel_asset = cd_icon_path[len("/lol-game-data/assets/"):].lower()
                icon = (
                    f"{CDRAGON_GLOBAL_BASE}/default/{rel_asset}"
                )
            else:
                icon = sba.get("icon") or ""

            tags = classify_augment(
                aid=str(aid),
                name_cn=name_cn,
                name_en=name_en,
                desc_cn=desc_cn,
                desc_en=desc_en,
            )

            self.augments[str(aid)] = {
                "id": str(aid),
                "name_en": name_en,
                "name_cn": name_cn,
                "name_my": name_my,
                "name_tw": name_tw,
                "ocr_aliases": extra_ocr_variants,
                "rarity": rarity,
                "desc_cn": desc_cn,
                "desc_en": desc_en,
                "icon": icon,
                "fallback_icon": sba.get("icon") or "",
                "tags": tags,
                "tag_labels": [AUGMENT_TAG_LABELS_CN[t] for t in tags if t in AUGMENT_TAG_LABELS_CN],
                "tag_labels_en": [AUGMENT_TAG_LABELS_EN[t] for t in tags if t in AUGMENT_TAG_LABELS_EN],
                "in_current_stats": str(aid) in stat_augs,
            }

    # ------------------------------------------------------------------
    # Lookup helpers
    # ------------------------------------------------------------------

    def resolve_hero_id(self, query: str | int | None) -> str | None:
        """Resolve numeric ID, Riot alias ('MonkeyKing'), EN name ('Wukong'), or CN name ('孙悟空')."""
        if query is None:
            return None
        s = str(query).strip()
        if not s:
            return None
        if s in self.heroes:
            return s
        if "game_character_displayname_" in s.lower():
            s = s.split("_")[-1]
        nk = _norm_lookup_key(s)
        return self.hero_key_index.get(nk)

    def resolve_item(self, item_id: str | int) -> dict[str, Any]:
        """Resolve item metadata by ID, with fallback for 6-digit ARAM/mode prefixes (12/22/32xxxx)."""
        sid = str(item_id).strip()
        if sid in self.items:
            return self.items[sid]
        if len(sid) == 6 and sid.isdigit() and sid[:2] in ("12", "22", "32"):
            base_id = sid[2:]
            if base_id in self.items:
                base = dict(self.items[base_id])
                base["id"] = sid
                return base
        return {
            "id": sid,
            "name_cn": sid,
            "name_my": sid,
            "name_tw": sid,
            "name_en": sid,
            "price_total": 0,
            "price_combine": 0,
            "from_ids": [],
            "into_ids": [],
            "types": [],
            "is_boot": False,
            "category": "other",
            "is_completed": False,
            "icon": f"{DDRAGON_BASE}/cdn/{self.ddragon_version}/img/item/{sid}.png",
            "fallback_icon": "",
        }

    def get_localized_item_name(self, item_id: str | int, locale: str = "zh_MY") -> tuple[str, str]:
        """Return (primary_screen_name, secondary_reference_name) matching client locale."""
        item = self.resolve_item(item_id)
        loc = (locale or "zh_MY").strip()
        n_cn = item.get("name_cn") or item["id"]
        n_my = item.get("name_my") or n_cn
        n_tw = item.get("name_tw") or n_my
        n_en = item.get("name_en") or n_cn

        if loc == "zh_TW":
            primary = n_tw
        elif loc == "zh_CN":
            primary = n_cn
        elif loc == "en_US":
            return n_en, ""
        else:
            primary = n_my

        extras: list[str] = []
        if n_cn and n_cn != primary:
            extras.append(f"国服: {n_cn}")
        if n_en and n_en != primary:
            extras.append(n_en)
        return primary, " · ".join(extras)

    def get_hero_band_stats(self, hero_id: str, band: str = "all") -> tuple[dict[str, Any], dict[str, dict[str, Any]], str]:
        """Return (hero_summary, hero_augments_map, actual_band_used)."""
        b = band if band in self.hero_augment_stats else "all"
        ha_map = (self.hero_augment_stats.get(b) or {}).get(hero_id)
        h_sum = (self.hero_stats.get(b) or {}).get(hero_id)
        if not ha_map or not h_sum:
            b = "all"
            ha_map = (self.hero_augment_stats.get("all") or {}).get(hero_id) or {}
            h_sum = (self.hero_stats.get("all") or {}).get(hero_id) or {}
        return h_sum, ha_map, b
