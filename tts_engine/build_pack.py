"""Standalone RTX 4070 IndexTTS-2.5 offline voice pack builder.

Run from `tts_engine/index-tts` so relative `./checkpoints` paths match IndexTTS defaults:
    ..\\..\\.venv\\Scripts\\uv.exe run python ..\\build_pack.py ^
        --manifest <manifest.json> --ref <ref.wav> --progress <status.json> [--duration-factor 0.90]

Writes atomic `.wav` files and skips already-generated clips (>1 KB), making runs fully resumable.
Exits cleanly when done so 100% of GPU VRAM is immediately returned to Windows / League of Legends.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import traceback
import wave
from pathlib import Path
from typing import Any

import numpy as np

# Ensure `indextts` package is importable when invoked as `python ../build_pack.py`
SCRIPT_DIR = Path(__file__).resolve().parent
INDEXTTS_DIR = SCRIPT_DIR / "index-tts"
if str(INDEXTTS_DIR) not in sys.path:
    sys.path.insert(0, str(INDEXTTS_DIR))


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _trim_silence_wav(
    wav_path: Path,
    keep_head_ms: int = 30,
    keep_tail_ms: int = 140,
    thresh_ratio: float = 0.007,
) -> None:
    """Gently trim dead silence while preserving soft breathy tails + smooth 15ms cosine fade-out."""
    try:
        with wave.open(str(wav_path), "rb") as w:
            ch = w.getnchannels()
            sw = w.getsampwidth()
            sr = w.getframerate()
            raw = w.readframes(w.getnframes())
        if sw != 2 or not raw:
            return
        samples = np.frombuffer(raw, dtype=np.int16)
        if ch > 1:
            mono = np.abs(samples.reshape(-1, ch)).max(axis=1)
        else:
            mono = np.abs(samples)
        if mono.size == 0:
            return
        peak = float(mono.max())
        if peak < 120:
            return
        thresh = max(80.0, peak * thresh_ratio)
        active = np.flatnonzero(mono >= thresh)
        if active.size == 0:
            return
        head_pad = int(sr * keep_head_ms / 1000.0)
        tail_pad = int(sr * keep_tail_ms / 1000.0)
        start = max(0, int(active[0]) - head_pad)
        end = min(mono.size, int(active[-1]) + tail_pad + 1)
        if ch > 1:
            trimmed = samples.reshape(-1, ch)[start:end].astype(np.float32)
            fade_n = min(int(sr * 0.015), trimmed.shape[0] // 2)
            if fade_n > 2:
                fade = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, fade_n, dtype=np.float32)))
                trimmed[-fade_n:, :] *= fade[:, None]
            out_pcm = np.clip(trimmed, -32767.0, 32767.0).astype(np.int16).reshape(-1)
        else:
            trimmed = samples[start:end].astype(np.float32)
            fade_n = min(int(sr * 0.015), trimmed.size // 2)
            if fade_n > 2:
                fade = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, fade_n, dtype=np.float32)))
                trimmed[-fade_n:] *= fade
            out_pcm = np.clip(trimmed, -32767.0, 32767.0).astype(np.int16)
        tmp = wav_path.with_name(f".{wav_path.name}.trim.part")
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(ch)
            w.setsampwidth(sw)
            w.setframerate(sr)
            w.writeframes(out_pcm.tobytes())
        tmp.replace(wav_path)
    except Exception:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Build offline IndexTTS-2.5 voice pack")
    parser.add_argument("--manifest", required=True, help="JSON list of {key, text, out_path, lang?}")
    parser.add_argument("--ref", required=True, help="Path to normalized reference WAV")
    parser.add_argument("--progress", required=True, help="Path to progress status JSON")
    parser.add_argument("--model-dir", default="checkpoints", help="IndexTTS-2.5 checkpoints dir")
    parser.add_argument("--duration-factor", type=float, default=1.12, help="Speech speed duration factor (>1 slower & clearer)")
    parser.add_argument("--voice-id", default="", help="Voice identifier for logging")
    args = parser.parse_args()

    manifest_path = Path(args.manifest)
    ref_path = Path(args.ref).resolve()
    progress_path = Path(args.progress)
    model_dir = Path(args.model_dir)
    cfg_path = model_dir / "config.yaml"

    items = json.loads(manifest_path.read_text(encoding="utf-8"))
    total = len(items)
    t_start = time.time()

    def _report(completed: int, current_text: str, done: bool = False, error: str = "", stage: str = "synthesizing") -> None:
        _atomic_write_json(
            progress_path,
            {
                "voice_id": args.voice_id,
                "stage": stage,
                "completed": completed,
                "total": total,
                "current_text": current_text,
                "done": done,
                "error": error,
                "elapsed_sec": round(time.time() - t_start, 2),
                "updated_at": time.time(),
            },
        )

    pending = [
        it for it in items
        if not (Path(it["out_path"]).is_file() and Path(it["out_path"]).stat().st_size > 1024)
    ]
    already_done = total - len(pending)
    if not pending:
        _report(total, "", done=True, stage="done")
        print(f"[build_pack] All {total} clips already cached.")
        return

    try:
        if not ref_path.is_file():
            raise FileNotFoundError(f"Reference audio not found: {ref_path}")
        if not cfg_path.is_file():
            raise FileNotFoundError(f"IndexTTS-2.5 config not found: {cfg_path.resolve()}")

        _report(already_done, "正在加载 IndexTTS-2.5 模型到 RTX 4070...", stage="loading_model")
        print(f"[build_pack] Loading IndexTTS-2.5 (use_bf16=True) from {model_dir}...")

        # Run relative to model_dir parent so HF_HUB_CACHE hits ./checkpoints/hf_cache
        os.chdir(str(INDEXTTS_DIR))
        from indextts.infer_v2_5 import IndexTTS2

        tts = IndexTTS2(
            cfg_path=str(cfg_path),
            model_dir=str(model_dir),
            use_bf16=True,
        )
        print(f"[build_pack] Model ready in {time.time() - t_start:.1f}s. Pending: {len(pending)}/{total}")

        completed = already_done
        for it in pending:
            text = str(it.get("text") or "").strip()
            out_path = Path(it["out_path"]).resolve()
            lang = str(it.get("lang") or "ZH").upper()
            if not text:
                completed += 1
                continue
            out_path.parent.mkdir(parents=True, exist_ok=True)
            tmp_out = out_path.with_name(f".{out_path.name}.{os.getpid()}.part.wav")
            _report(completed, text, stage="synthesizing")
            t0 = time.perf_counter()
            try:
                tts.infer(
                    spk_audio_prompt=str(ref_path),
                    text=text,
                    lang=lang,
                    output_path=str(tmp_out),
                    duration_factor=float(args.duration_factor),
                    temperature=0.72,
                    top_p=0.82,
                    verbose=False,
                )
                if not tmp_out.is_file() or tmp_out.stat().st_size <= 512:
                    raise RuntimeError(f"Empty WAV generated for: {text}")
                _trim_silence_wav(tmp_out)
                tmp_out.replace(out_path)
            finally:
                if tmp_out.exists():
                    try:
                        tmp_out.unlink()
                    except OSError:
                        pass
            completed += 1
            dt = time.perf_counter() - t0
            print(f"[build_pack] ({completed}/{total}) {dt:.2f}s -> {text}")
            _report(completed, text, stage="synthesizing")

        _report(completed, "", done=True, stage="done")
        print(f"[build_pack] Done! {completed}/{total} clips ready in {time.time() - t_start:.1f}s.")
    except Exception as exc:
        err = f"{exc}"
        traceback.print_exc()
        _report(already_done, "", done=True, error=err, stage="error")
        sys.exit(1)


if __name__ == "__main__":
    main()
