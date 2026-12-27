"""Voice Registry, Zero-GPU Modular WAV Stitcher & Offline IndexTTS-2.5 Pack Manager.

Architecture:
- Pre-generated clips live under `data_cache/voice_packs/<voice_id>/`:
  - `actions/<sha1_12>.wav`  (~26 canonical 3-slot ARAM tactical callout templates)
  - `augments/<aug_id>.wav`  (augment display names)
  - `phrases/<sha1_12>.wav`  (exact full-sentence cache for previews / live synthesis)
- During gameplay, HexCoach ONLY reads & stitches cached `.wav` files in <5ms (0% GPU / 0 MB VRAM).
- One-click offline pack building invokes `tts_engine/build_pack.py` inside `tts_engine/index-tts`
  via `uv run`, loads IndexTTS-2.5 (BF16) on RTX 4070 once, and exits cleanly when complete.
- Optional live fallback (`allow_live=True`) wakes `tts_engine/live_server.py` (127.0.0.1:8766),
  which auto-shuts down after 120s of inactivity.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np
import requests

from .data_store import DataStore
from .recommender import get_core_action_phrases

log = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_VOICES_DIR = ROOT_DIR / "voices"
DEFAULT_PACKS_DIR = ROOT_DIR / "data_cache" / "voice_packs"
DEFAULT_TTS_DIR = ROOT_DIR / "tts_engine"
CUSTOM_AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac"}
TARGET_SR = 22050  # Native IndexTTS-2.5 BigVGAN output rate (zero resampling artifacts!)
LIVE_WORKER_URL = "http://127.0.0.1:8766"
_SAFE_AUGMENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
_REGISTRY_CACHE_TTL_SEC = 2.0
_COVERAGE_CACHE_TTL_IDLE_SEC = 5.0
_COVERAGE_CACHE_TTL_BUILDING_SEC = 1.0


def is_safe_augment_id(augment_id: str) -> bool:
    """Allow only simple alphanumeric/underscore/hyphen augment IDs (blocks path traversal)."""
    return bool(_SAFE_AUGMENT_ID_RE.fullmatch(augment_id or ""))


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def text_hash(text: str) -> str:
    norm = re.sub(r"\s+", " ", (text or "").strip())
    return hashlib.sha1(norm.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


def _safe_slug(name: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff-]+", "_", (name or "").strip()).strip("_")
    if not s:
        return "custom_" + text_hash(name)
    # Keep ASCII slugs directly; hash pure-CJK filenames for safe cross-tool paths
    if re.fullmatch(r"[a-zA-Z0-9_-]+", s):
        return f"custom_{s.lower()}"
    return f"custom_{text_hash(name)}"


def _normalize_audio_to_wav(src: Path, dst: Path, max_sec: float = 9.5) -> bool:
    """Convert any user-dropped audio file into clean 24kHz mono 16-bit PCM WAV using bundled ffmpeg."""
    try:
        import imageio_ffmpeg

        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
        dst.parent.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_name(f".{dst.name}.part.wav")
        cmd = [
            ffmpeg, "-y", "-i", str(src),
            "-t", f"{max_sec:.2f}",
            "-vn", "-ac", "1", "-ar", str(TARGET_SR), "-sample_fmt", "s16",
            "-af",
            "silenceremove=start_periods=1:start_threshold=-42dB:start_silence=0.1,"
            "areverse,silenceremove=start_periods=1:start_threshold=-42dB:start_silence=0.15,areverse,"
            "loudnorm=I=-18:TP=-1.5:LRA=11",
            str(tmp),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if tmp.is_file() and tmp.stat().st_size > 1024:
            tmp.replace(dst)
            return True
    except Exception as exc:
        log.warning("Failed normalizing custom audio %s: %s", src, exc)
    return False


def _read_wav_mono_f32(path: Path, target_sr: int = TARGET_SR) -> np.ndarray | None:
    """Read a PCM WAV file as normalized mono float32 array at `target_sr`."""
    if not path.is_file() or path.stat().st_size < 128:
        return None
    try:
        with wave.open(str(path), "rb") as w:
            ch = w.getnchannels()
            sw = w.getsampwidth()
            sr = w.getframerate()
            raw = w.readframes(w.getnframes())
        if not raw:
            return None
        if sw == 2:
            data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
        elif sw == 4:
            data = np.frombuffer(raw, dtype=np.int32).astype(np.float32) / 2147483648.0
        elif sw == 1:
            data = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
        else:
            return None
        if ch > 1:
            data = data.reshape(-1, ch).mean(axis=1)
        if sr != target_sr and data.size > 1:
            new_len = max(1, int(round(data.size * target_sr / float(sr))))
            old_x = np.linspace(0.0, 1.0, num=data.size, endpoint=False)
            new_x = np.linspace(0.0, 1.0, num=new_len, endpoint=False)
            data = np.interp(new_x, old_x, data).astype(np.float32)
        return data
    except Exception as exc:
        log.debug("Failed reading wav %s: %s", path, exc)
        return None


def stitch_wavs(wav_paths: list[Path], pause_ms: int = 170, target_sr: int = TARGET_SR) -> bytes | None:
    """Concatenate 1+ WAV clips with gentle loudness matching, smooth fade edges, and natural comma gap."""
    segments: list[np.ndarray] = []
    target_rms = 0.13
    fade_len = min(int(target_sr * 0.010), 220)

    for p in wav_paths:
        arr = _read_wav_mono_f32(p, target_sr=target_sr)
        if arr is None or arr.size == 0:
            return None
        rms = float(np.sqrt(np.mean(arr * arr))) if arr.size > 0 else 0.0
        if rms > 0.005:
            gain = min(1.40, max(0.70, target_rms / rms))
            arr = arr * gain
        peak = float(np.max(np.abs(arr))) if arr.size > 0 else 0.0
        if peak > 0.94:
            arr = arr * (0.94 / peak)
        if arr.size > fade_len * 2:
            ramp = np.linspace(0.0, 1.0, fade_len, dtype=np.float32)
            arr = arr.copy()
            arr[:fade_len] *= ramp
            arr[-fade_len:] *= ramp[::-1]
        segments.append(arr)

    if not segments:
        return None

    gap = np.zeros(int(target_sr * pause_ms / 1000.0), dtype=np.float32)
    merged: list[np.ndarray] = []
    for i, seg in enumerate(segments):
        merged.append(seg)
        if i + 1 < len(segments) and gap.size > 0:
            merged.append(gap)
    full = np.clip(np.concatenate(merged), -1.0, 1.0)
    pcm = (full * 32767.0).astype(np.int16)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(target_sr)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


class VoiceManager:
    """Manages VTuber voice registry, offline pack coverage/building, and zero-GPU playback."""

    def __init__(
        self,
        voices_dir: Path = DEFAULT_VOICES_DIR,
        packs_dir: Path = DEFAULT_PACKS_DIR,
        tts_dir: Path = DEFAULT_TTS_DIR,
    ) -> None:
        self.voices_dir = Path(voices_dir)
        self.packs_dir = Path(packs_dir)
        self.tts_dir = Path(tts_dir)
        self.indextts_dir = self.tts_dir / "index-tts"
        self.gsv_dir = self.tts_dir / "gpt-sovits"
        self.gsv_python = self.gsv_dir / ".venv" / "Scripts" / "python.exe"
        self.build_script = self.tts_dir / "build_pack.py"
        self.build_gsv_script = self.tts_dir / "build_pack_gsv.py"
        self.live_script = self.tts_dir / "live_server.py"
        self.uv_exe = ROOT_DIR / ".venv" / "Scripts" / "uv.exe"

        self._lock = threading.RLock()
        self._build_proc: subprocess.Popen[str] | None = None
        self._live_proc: subprocess.Popen[bytes] | None = None
        self._live_lock = threading.Lock()
        self._live_token = secrets.token_urlsafe(24)
        self._voices_cache: dict[str, dict[str, Any]] | None = None
        self._voices_cache_sig: tuple[Any, ...] | None = None
        self._voices_cache_checked_at: float = 0.0
        self._coverage_cache: dict[tuple[str, int], tuple[float, dict[str, int]]] = {}
        self._build_meta: dict[str, Any] = {
            "running": False,
            "voice_id": "",
            "mode": "",
            "stage": "idle",
            "completed": 0,
            "total": 0,
            "current_text": "",
            "error": "",
            "progress_path": "",
        }
        self._core_actions = get_core_action_phrases()

    def is_engine_installed(self) -> bool:
        """Return True when IndexTTS-2.5 repo, checkpoints, and uv launcher are present."""
        cfg = self.indextts_dir / "checkpoints" / "config.yaml"
        return (
            self.indextts_dir.is_dir()
            and self.build_script.is_file()
            and cfg.is_file()
            and self.uv_exe.is_file()
        )

    def is_gsv_installed(self) -> bool:
        """Return True when isolated GPT-SoVITS v2Pro Python venv & pack builder script exist."""
        return self.gsv_python.is_file() and self.build_gsv_script.is_file()

    def invalidate_cache(self) -> None:
        """Clear cached voice registry and clip coverage counters."""
        with self._lock:
            self._voices_cache = None
            self._voices_cache_sig = None
            self._voices_cache_checked_at = 0.0
            self._coverage_cache.clear()

    def _compute_voices_sig(self) -> tuple[Any, ...]:
        reg_path = self.voices_dir / "registry.json"
        try:
            reg_mtime = reg_path.stat().st_mtime_ns
        except OSError:
            reg_mtime = -1
        custom_dir = self.voices_dir / "custom"
        custom_entries: list[tuple[str, int]] = []
        if custom_dir.is_dir():
            try:
                for f in sorted(custom_dir.iterdir()):
                    if f.is_file() and f.suffix.lower() in CUSTOM_AUDIO_EXTS:
                        try:
                            custom_entries.append((f.name, f.stat().st_mtime_ns))
                        except OSError:
                            continue
            except OSError:
                pass
        return (reg_mtime, tuple(custom_entries))

    def _load_registered_voices(self) -> dict[str, dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            if (
                self._voices_cache is not None
                and (now - self._voices_cache_checked_at) < _REGISTRY_CACHE_TTL_SEC
            ):
                return self._voices_cache
            sig = self._compute_voices_sig()
            if self._voices_cache is not None and self._voices_cache_sig == sig:
                self._voices_cache_checked_at = now
                return self._voices_cache

        voices: dict[str, dict[str, Any]] = {}
        reg_path = self.voices_dir / "registry.json"
        if reg_path.is_file():
            try:
                raw = json.loads(reg_path.read_text(encoding="utf-8"))
                for item in raw.get("voices") or []:
                    vid = str(item.get("id") or "").strip()
                    if not vid:
                        continue
                    rel_ref = str(item.get("ref_audio") or "")
                    ref_path = (self.voices_dir / rel_ref).resolve() if rel_ref else Path("")
                    eng = str(item.get("engine") or "index_tts").strip().lower()
                    gpt_rel = str(item.get("gpt_weights") or "")
                    sovits_rel = str(item.get("sovits_weights") or "")
                    avatar = str(item.get("avatar") or "").strip()
                    if not avatar:
                        avatars_dir = Path(__file__).resolve().parent / "static" / "avatars"
                        for ext in (".jpg", ".png", ".webp"):
                            if (avatars_dir / f"{vid}{ext}").is_file():
                                avatar = f"/static/avatars/{vid}{ext}"
                                break
                    voices[vid] = {
                        "id": vid,
                        "name": str(item.get("name") or vid),
                        "badge": str(item.get("badge") or "🎙️"),
                        "avatar": avatar,
                        "engine": eng,
                        "gpt_weights": str((ROOT_DIR / gpt_rel).resolve()) if gpt_rel else "",
                        "sovits_weights": str((ROOT_DIR / sovits_rel).resolve()) if sovits_rel else "",
                        "prompt_text": str(item.get("prompt_text") or ""),
                        "prompt_lang": str(item.get("prompt_lang") or "zh"),
                        "speed_factor": float(item.get("speed_factor") or 0.94),
                        "ref_audio": str(ref_path),
                        "ref_exists": ref_path.is_file(),
                        "duration_factor": float(item.get("duration_factor") or 1.12),
                        "preview_text": str(item.get("preview_text") or "直接选左卡，返璞归真！"),
                        "persona": item.get("persona") if isinstance(item.get("persona"), dict) else {},
                        "is_custom": False,
                        "source_note": str(item.get("source_note") or ""),
                    }
            except Exception as exc:
                log.warning("Failed reading voices/registry.json: %s", exc)

        # Auto-discover drop-in custom VTuber audio files under `voices/custom/`
        custom_dir = self.voices_dir / "custom"
        if custom_dir.is_dir():
            norm_cache_dir = self.packs_dir / "_custom_refs"
            for f in sorted(custom_dir.iterdir()):
                if not f.is_file() or f.suffix.lower() not in CUSTOM_AUDIO_EXTS:
                    continue
                vid = _safe_slug(f.stem)
                if vid in voices:
                    continue
                if f.suffix.lower() == ".wav":
                    ref_path = f.resolve()
                else:
                    norm_wav = norm_cache_dir / f"{vid}.wav"
                    if not norm_wav.is_file() or norm_wav.stat().st_mtime < f.stat().st_mtime:
                        _normalize_audio_to_wav(f, norm_wav)
                    ref_path = norm_wav.resolve() if norm_wav.is_file() else f.resolve()
                voices[vid] = {
                    "id": vid,
                    "name": f.stem,
                    "badge": "🎤",
                    "avatar": "",
                    "engine": "index_tts",
                    "gpt_weights": "",
                    "sovits_weights": "",
                    "prompt_text": "",
                    "prompt_lang": "zh",
                    "speed_factor": 0.94,
                    "ref_audio": str(ref_path),
                    "ref_exists": ref_path.is_file(),
                    "duration_factor": 1.12,
                    "preview_text": "直接选左卡，返璞归真！",
                    "persona": {},
                    "is_custom": True,
                    "source_note": f"voices/custom/{f.name}",
                }
        with self._lock:
            self._voices_cache = voices
            self._voices_cache_sig = sig
            self._voices_cache_checked_at = now
        return voices

    def _voice_pack_dir(self, voice_id: str) -> Path:
        return self.packs_dir / voice_id

    def has_any_ready_clip(self, voice_id: str) -> bool:
        pdir = self._voice_pack_dir(voice_id)
        for sub in ("actions", "augments", "phrases"):
            d = pdir / sub
            if d.is_dir() and any(f.is_file() and f.stat().st_size > 1024 for f in d.glob("*.wav")):
                return True
        return False

    def _count_coverage(self, voice_id: str, store: DataStore | None = None) -> dict[str, int]:
        active_ids = (
            [aid for aid, a in store.augments.items() if a.get("in_current_stats")]
            if store is not None
            else []
        )
        cache_key = (voice_id, len(active_ids))
        now = time.monotonic()
        with self._lock:
            building = self._build_proc is not None and self._build_proc.poll() is None
            ttl = _COVERAGE_CACHE_TTL_BUILDING_SEC if building else _COVERAGE_CACHE_TTL_IDLE_SEC
            cached = self._coverage_cache.get(cache_key)
            if cached is not None and (now - cached[0]) < ttl:
                return dict(cached[1])

        pdir = self._voice_pack_dir(voice_id)
        act_dir = pdir / "actions"
        aug_dir = pdir / "augments"
        actions_ready = sum(
            1 for p in self._core_actions
            if (act_dir / f"{text_hash(p)}.wav").is_file()
        )
        augments_total = len(active_ids) if active_ids else (
            sum(1 for f in aug_dir.glob("*.wav") if f.is_file()) if aug_dir.is_dir() else 0
        )
        if active_ids and aug_dir.is_dir():
            augments_ready = sum(1 for aid in active_ids if (aug_dir / f"{aid}.wav").is_file())
        elif aug_dir.is_dir():
            augments_ready = sum(1 for f in aug_dir.glob("*.wav") if f.is_file())
        else:
            augments_ready = 0
        result = {
            "actions_ready": actions_ready,
            "actions_total": len(self._core_actions),
            "augments_ready": augments_ready,
            "augments_total": augments_total,
        }
        with self._lock:
            self._coverage_cache[cache_key] = (now, result)
        return dict(result)

    def list_voices(self, store: DataStore | None = None) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [
            {
                "id": "browser",
                "name": "浏览器默认语音",
                "badge": "🌐",
                "avatar": "",
                "ref_exists": True,
                "is_custom": False,
                "actions_ready": 0,
                "actions_total": 0,
                "augments_ready": 0,
                "augments_total": 0,
                "ready": True,
                "preview_text": "全自动语音播报已激活",
            }
        ]
        for vid, info in self._load_registered_voices().items():
            cov = self._count_coverage(vid, store=store)
            out.append({
                "id": vid,
                "name": info["name"],
                "badge": info["badge"],
                "avatar": info.get("avatar", ""),
                "engine": info.get("engine", "index_tts"),
                "ref_exists": info["ref_exists"],
                "is_custom": info["is_custom"],
                "source_note": info["source_note"],
                "preview_text": info["preview_text"],
                **cov,
                "ready": cov["actions_ready"] > 0 or cov["augments_ready"] > 0,
            })
        return out

    def get_valid_voice_id(self, voice_id: str | None) -> str:
        if not voice_id or voice_id == "browser":
            return "browser"
        if voice_id in self._load_registered_voices():
            return voice_id
        return "browser"

    def get_build_status(self) -> dict[str, Any]:
        with self._lock:
            meta = dict(self._build_meta)
            proc = self._build_proc
            prog_path = Path(meta["progress_path"]) if meta.get("progress_path") else None
            if prog_path and prog_path.is_file():
                try:
                    p_data = json.loads(prog_path.read_text(encoding="utf-8"))
                    for k in ("stage", "completed", "total", "current_text", "error", "elapsed_sec"):
                        if k in p_data:
                            meta[k] = p_data[k]
                except Exception:
                    pass
            if proc is not None and proc.poll() is not None:
                meta["running"] = False
                if meta.get("stage") not in ("done", "error", "stopped"):
                    meta["stage"] = "done" if proc.returncode == 0 else "error"
                self._build_proc = None
                self._build_meta.update(meta)
                self._coverage_cache.clear()
            meta.pop("progress_path", None)
            return meta

    def get_status(
        self,
        selected_voice_id: str,
        live_tts_fallback: bool,
        store: DataStore | None = None,
    ) -> dict[str, Any]:
        return {
            "voice_id": self.get_valid_voice_id(selected_voice_id),
            "live_tts_fallback": bool(live_tts_fallback),
            "engine_installed": self.is_engine_installed(),
            "voices": self.list_voices(store=store),
            "build_job": self.get_build_status(),
        }

    # ------------------------------------------------------------------
    # Per-Voice Persona Text Styling
    # ------------------------------------------------------------------

    @staticmethod
    def _is_prefix_action(phrase: str) -> bool:
        return bool(re.fullmatch(r"(?:直接)?选.+", (phrase or "").strip()))

    @classmethod
    def style_action_text(
        cls,
        voice_info: dict[str, Any] | None,
        canonical_action: str,
        is_prefix: bool | None = None,
    ) -> str:
        text = (canonical_action or "").strip()
        if not text or not voice_info:
            return text
        persona = voice_info.get("persona") or {}
        if not isinstance(persona, dict) or not persona:
            return text

        exact = persona.get("exact_overrides") or {}
        if text in exact:
            return str(exact[text])

        prefix_mode = cls._is_prefix_action(text) if is_prefix is None else bool(is_prefix)
        rules = persona.get("prefix_rules") if prefix_mode else persona.get("pure_action_rules")
        for pair in rules or []:
            if not isinstance(pair, (list, tuple)) or len(pair) != 2:
                continue
            pat, repl = str(pair[0]), str(pair[1])
            new_text, count = re.subn(pat, repl, text)
            if count > 0:
                return new_text

        if not prefix_mode:
            suffix = str(persona.get("phrase_suffix") or "")
            if suffix and not re.search(r"喵[！!~～]*$", text):
                return text.rstrip("。！？!?") + suffix
        return text

    @staticmethod
    def style_augment_text(voice_info: dict[str, Any] | None, display_name: str) -> str:
        text = (display_name or "").strip()
        if not text or not voice_info:
            return text
        persona = voice_info.get("persona") or {}
        suffix = str(persona.get("augment_suffix") or "") if isinstance(persona, dict) else ""
        if suffix and not re.search(r"喵[！!~～]*$", text):
            return text.rstrip("。！？!?") + suffix
        return text

    def style_full_cue(
        self,
        voice_id: str,
        text: str,
        action_text: str = "",
        augment_name: str = "",
    ) -> str:
        voices = self._load_registered_voices()
        vinfo = voices.get(voice_id)
        if not vinfo or not (vinfo.get("persona") or {}):
            return (text or "").strip()
        clean_action = (action_text or "").strip()
        clean_aug = (augment_name or "").strip()
        if clean_action and clean_aug:
            s_act = self.style_action_text(vinfo, clean_action, is_prefix=True)
            s_aug = self.style_augment_text(vinfo, clean_aug)
            return f"{s_act}，{s_aug}"
        if clean_action:
            return self.style_action_text(vinfo, clean_action, is_prefix=False)
        clean_text = (text or "").strip()
        if not clean_text:
            return ""
        return self.style_action_text(vinfo, clean_text, is_prefix=False)

    # ------------------------------------------------------------------
    # Audio Resolution (0% GPU Stitch -> Optional Live Fallback)
    # ------------------------------------------------------------------

    def _augment_display_name(self, aug: dict[str, Any], locale: str) -> str:
        loc = (locale or "zh_MY").lower()
        if loc.startswith("zh_tw") or loc.startswith("zh_hk"):
            return str(aug.get("name_tw") or aug.get("name_my") or aug.get("name_cn") or aug.get("name_en") or "")
        if loc.startswith("zh_my") or loc.startswith("zh_sg"):
            return str(aug.get("name_my") or aug.get("name_cn") or aug.get("name_tw") or aug.get("name_en") or "")
        if loc.startswith("en"):
            return str(aug.get("name_en") or aug.get("name_my") or aug.get("name_cn") or "")
        return str(aug.get("name_cn") or aug.get("name_my") or aug.get("name_en") or "")

    def _ensure_live_worker(self) -> bool:
        if not self.is_engine_installed() or not self.live_script.is_file():
            return False
        try:
            r = requests.get(f"{LIVE_WORKER_URL}/health", timeout=0.6)
            if r.ok:
                return True
        except Exception:
            pass
        with self._live_lock:
            if self._live_proc is not None and self._live_proc.poll() is None:
                # Wait briefly for loading
                for _ in range(90):
                    try:
                        if requests.get(f"{LIVE_WORKER_URL}/health", timeout=0.6).ok:
                            return True
                    except Exception:
                        time.sleep(0.5)
                return False
            env = dict(os.environ)
            env.pop("VIRTUAL_ENV", None)
            env["HEXCOACH_TTS_TOKEN"] = self._live_token
            live_proc = subprocess.Popen(
                [
                    str(self.uv_exe),
                    "run",
                    "python",
                    str(self.live_script),
                    "--allowed-out-dir",
                    str(self.packs_dir.resolve()),
                    "--allowed-ref-dir",
                    str(self.voices_dir.resolve()),
                    "--allowed-ref-dir",
                    str((self.packs_dir / "_custom_refs").resolve()),
                ],
                cwd=str(self.indextts_dir),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            self._live_proc = live_proc
            for _ in range(90):
                if live_proc.poll() is not None:
                    return False
                try:
                    if requests.get(f"{LIVE_WORKER_URL}/health", timeout=0.6).ok:
                        return True
                except Exception:
                    time.sleep(0.5)
        return False

    def _synthesize_live(self, voice_info: dict[str, Any], text: str, out_path: Path) -> bool:
        if not text or not voice_info.get("ref_exists"):
            return False
        if not self._ensure_live_worker():
            return False
        try:
            r = requests.post(
                f"{LIVE_WORKER_URL}/synthesize",
                headers={"X-HexCoach-Token": self._live_token},
                json={
                    "ref_audio": voice_info["ref_audio"],
                    "text": text,
                    "out_path": str(out_path.resolve()),
                    "lang": "ZH",
                    "duration_factor": voice_info.get("duration_factor", 1.12),
                },
                timeout=45.0,
            )
            ok = bool(r.ok and out_path.is_file() and out_path.stat().st_size > 1024)
            if ok:
                self.invalidate_cache()
            return ok
        except Exception as exc:
            log.warning("Live TTS synthesis failed for %r: %s", text, exc)
            return False

    def resolve_audio(
        self,
        voice_id: str,
        text: str = "",
        action_text: str = "",
        augment_id: str = "",
        augment_name: str = "",
        allow_live: bool = False,
    ) -> bytes | None:
        """Resolve audio WAV bytes from cache/stitcher (0% GPU) or optional live fallback."""
        voices = self._load_registered_voices()
        if voice_id not in voices:
            return None
        vinfo = voices[voice_id]
        pdir = self._voice_pack_dir(voice_id)

        clean_text = (text or "").strip()
        clean_action = (action_text or "").strip()
        clean_aug_id = (augment_id or "").strip()
        clean_aug_name = (augment_name or "").strip()

        if clean_aug_id and not is_safe_augment_id(clean_aug_id):
            log.warning("Rejected unsafe augment_id in resolve_audio: %r", clean_aug_id)
            return None

        pdir_resolved = pdir.resolve()

        # 1. Exact full-phrase cache hit
        if clean_text:
            phrase_wav = pdir / "phrases" / f"{text_hash(clean_text)}.wav"
            if _is_within(phrase_wav, pdir_resolved) and phrase_wav.is_file() and phrase_wav.stat().st_size > 1024:
                return phrase_wav.read_bytes()

        # 2. Modular zero-GPU stitch: action.wav (+ augment.wav)
        if clean_action:
            act_wav = pdir / "actions" / f"{text_hash(clean_action)}.wav"
            if clean_aug_id:
                aug_wav = pdir / "augments" / f"{clean_aug_id}.wav"
                if (
                    _is_within(act_wav, pdir_resolved)
                    and _is_within(aug_wav, pdir_resolved)
                    and act_wav.is_file()
                    and aug_wav.is_file()
                ):
                    return stitch_wavs([act_wav, aug_wav], pause_ms=170)
            else:
                if _is_within(act_wav, pdir_resolved) and act_wav.is_file() and act_wav.stat().st_size > 1024:
                    return stitch_wavs([act_wav], pause_ms=0)

        # 3. Also check if `text` itself matches a pre-generated action phrase
        if clean_text and not clean_aug_id:
            act_wav = pdir / "actions" / f"{text_hash(clean_text)}.wav"
            if _is_within(act_wav, pdir_resolved) and act_wav.is_file() and act_wav.stat().st_size > 1024:
                return act_wav.read_bytes()

        # 4. Optional on-demand RTX 4070 synthesis (IndexTTS-2.5 voices only; GPT-SoVITS uses full offline pack)
        if not allow_live or vinfo.get("engine") == "gpt_sovits":
            return None

        if clean_action and clean_aug_id and clean_aug_name:
            act_wav = pdir / "actions" / f"{text_hash(clean_action)}.wav"
            aug_wav = pdir / "augments" / f"{clean_aug_id}.wav"
            if _is_within(act_wav, pdir_resolved) and _is_within(aug_wav, pdir_resolved):
                styled_act = self.style_action_text(vinfo, clean_action, is_prefix=True)
                styled_aug = self.style_augment_text(vinfo, clean_aug_name)
                ok_act = act_wav.is_file() or self._synthesize_live(vinfo, styled_act, act_wav)
                ok_aug = aug_wav.is_file() or self._synthesize_live(vinfo, styled_aug, aug_wav)
                if ok_act and ok_aug:
                    return stitch_wavs([act_wav, aug_wav], pause_ms=170)

        target_text = clean_text or (f"{clean_action}，{clean_aug_name}".strip("，") if clean_action else "")
        if target_text:
            styled_target = self.style_full_cue(voice_id, target_text, action_text=clean_action, augment_name=clean_aug_name)
            phrase_wav = pdir / "phrases" / f"{text_hash(target_text)}.wav"
            if _is_within(phrase_wav, pdir_resolved) and self._synthesize_live(vinfo, styled_target, phrase_wav):
                return phrase_wav.read_bytes()
        return None

    # ------------------------------------------------------------------
    # Offline Pack Builder Subprocess
    # ------------------------------------------------------------------

    def build_manifest(
        self,
        voice_id: str,
        store: DataStore,
        client_locale: str = "zh_MY",
        mode: str = "full",
    ) -> list[dict[str, str]]:
        pdir = self._voice_pack_dir(voice_id)
        vinfo = self._load_registered_voices().get(voice_id)
        entries: list[dict[str, str]] = []
        seen_paths: set[str] = set()

        def _add(key: str, text: str, out_path: Path) -> None:
            norm_p = str(out_path.resolve())
            if not text or norm_p in seen_paths:
                return
            seen_paths.add(norm_p)
            entries.append({"key": key, "text": text, "out_path": norm_p, "lang": "ZH"})

        # All canonical 3-slot ARAM tactical action templates (styled per voice persona!)
        for phrase in self._core_actions:
            styled_phrase = self.style_action_text(vinfo, phrase)
            _add(f"act_{text_hash(phrase)}", styled_phrase, pdir / "actions" / f"{text_hash(phrase)}.wav")

        if mode == "core":
            # Core pack: demo/popular augments across all rarities (~35 augments)
            picked_ids: list[str] = []
            for demo_id in ("1001", "1002", "1004"):
                if demo_id in store.augments:
                    picked_ids.append(demo_id)
            jinx = store.resolve_hero_id("Jinx")
            if jinx:
                _, ha, _ = store.get_hero_band_stats(jinx, "all")
                top_jinx = sorted(
                    [
                        (aid, r.get("games", 0))
                        for aid, r in ha.items()
                        if aid in store.augments and store.augments[aid].get("in_current_stats")
                    ],
                    key=lambda x: x[1],
                    reverse=True,
                )
                for aid, _ in top_jinx[:35]:
                    if aid not in picked_ids:
                        picked_ids.append(aid)
            # Ensure demo preset augments are covered
            for h_name in ("Ezreal", "Katarina"):
                hid = store.resolve_hero_id(h_name)
                if not hid:
                    continue
                _, ha, _ = store.get_hero_band_stats(hid, "all")
                for rarity, offset in (("gold", 15), ("prismatic", 8), ("silver", -12)):
                    arr = sorted(
                        [
                            (aid, r["win_rate"])
                            for aid, r in ha.items()
                            if aid in store.augments
                            and store.augments[aid]["rarity"] == rarity
                            and r.get("games", 0) > 2500
                        ],
                        key=lambda x: x[1],
                        reverse=True,
                    )
                    if arr:
                        idx = max(0, min(len(arr) - 1, offset))
                        if arr[idx][0] not in picked_ids:
                            picked_ids.append(arr[idx][0])
            target_aug_ids = picked_ids
        else:
            target_aug_ids = [
                aid for aid, aug in store.augments.items() if aug.get("in_current_stats")
            ]

        for aid in target_aug_ids:
            aug = store.augments.get(aid)
            if not aug:
                continue
            disp = self._augment_display_name(aug, client_locale)
            styled_disp = self.style_augment_text(vinfo, disp)
            _add(f"aug_{aid}", styled_disp, pdir / "augments" / f"{aid}.wav")

        return entries

    def start_pack_build(
        self,
        voice_id: str,
        store: DataStore,
        client_locale: str = "zh_MY",
        mode: str = "full",
    ) -> dict[str, Any]:
        voices = self._load_registered_voices()
        if voice_id not in voices:
            raise ValueError(f"Unknown voice_id: {voice_id}")
        vinfo = voices[voice_id]
        engine = str(vinfo.get("engine") or "index_tts")
        if engine == "gpt_sovits":
            if not self.is_gsv_installed():
                raise RuntimeError("GPT-SoVITS v2Pro 引擎尚未安装")
        elif not self.is_engine_installed():
            raise RuntimeError("IndexTTS-2.5 引擎尚未安装或模型权重缺失")
        if not vinfo.get("ref_exists"):
            raise RuntimeError(f"参考干声文件不存在: {vinfo.get('ref_audio')}")

        with self._lock:
            if self._build_proc is not None and self._build_proc.poll() is None:
                raise RuntimeError("已有语音包正在生成中，请等待完成或先点击停止")

            pdir = self._voice_pack_dir(voice_id)
            pdir.mkdir(parents=True, exist_ok=True)
            manifest_path = pdir / f"manifest_{mode}.json"
            progress_path = pdir / "build_progress.json"
            entries = self.build_manifest(voice_id, store=store, client_locale=client_locale, mode=mode)
            manifest_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding="utf-8")

            env = dict(os.environ)
            env.pop("VIRTUAL_ENV", None)
            log_path = pdir / "build.log"
            if engine == "gpt_sovits":
                cmd = [
                    str(self.gsv_python),
                    str(self.build_gsv_script),
                    "--manifest",
                    str(manifest_path.resolve()),
                    "--ref",
                    str(Path(vinfo["ref_audio"]).resolve()),
                    "--prompt-text",
                    str(vinfo.get("prompt_text") or ""),
                    "--prompt-lang",
                    str(vinfo.get("prompt_lang") or "zh"),
                    "--gpt-weights",
                    str(vinfo["gpt_weights"]),
                    "--sovits-weights",
                    str(vinfo["sovits_weights"]),
                    "--progress",
                    str(progress_path.resolve()),
                    "--speed-factor",
                    str(vinfo.get("speed_factor", 0.94)),
                    "--voice-id",
                    voice_id,
                ]
                proc_cwd = str(self.gsv_dir)
            else:
                cmd = [
                    str(self.uv_exe),
                    "run",
                    "python",
                    str(self.build_script),
                    "--manifest",
                    str(manifest_path.resolve()),
                    "--ref",
                    str(Path(vinfo["ref_audio"]).resolve()),
                    "--progress",
                    str(progress_path.resolve()),
                    "--duration-factor",
                    str(vinfo.get("duration_factor", 1.12)),
                    "--voice-id",
                    voice_id,
                ]
                proc_cwd = str(self.indextts_dir)
            with open(log_path, "w", encoding="utf-8") as log_fh:
                self._build_proc = subprocess.Popen(
                    cmd,
                    cwd=proc_cwd,
                    env=env,
                    stdout=log_fh,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
            self._coverage_cache.clear()
            self._build_meta = {
                "running": True,
                "voice_id": voice_id,
                "mode": mode,
                "stage": "starting",
                "completed": 0,
                "total": len(entries),
                "current_text": "正在启动本地 RTX 4070 语音合成进程...",
                "error": "",
                "progress_path": str(progress_path),
            }
            return self.get_build_status()

    def stop_pack_build(self) -> dict[str, Any]:
        with self._lock:
            proc = self._build_proc
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            self._build_proc = None
            self._coverage_cache.clear()
            self._build_meta["running"] = False
            self._build_meta["stage"] = "stopped"
            self._build_meta["current_text"] = "已停止生成（已完成片段已自动保留，下次可断点续传）"
            return self.get_build_status()
