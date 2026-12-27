"""Standalone RTX 4070 GPT-SoVITS v2Pro offline voice pack builder.

Used for voices with fine-tuned GPT-SoVITS v2Pro checkpoints (e.g., 东雪莲 `azuma`).
Run with `tts_engine/gpt-sovits/.venv/Scripts/python.exe`:
    tts_engine/gpt-sovits/.venv/Scripts/python.exe tts_engine/build_pack_gsv.py ^
        --manifest <manifest.json> --ref <ref.wav> --prompt-text <text> ^
        --gpt-weights <ckpt> --sovits-weights <pth> --progress <status.json> ^
        [--speed-factor 0.94] [--voice-id azuma]

Writes atomic 22,050 Hz mono 16-bit PCM `.wav` files (band-limited resampled via `resample_poly`
to match HexCoach's native WAV stitcher with zero aliasing) and skips clips >1 KB (resumable).
Exits cleanly when done so 100% of GPU VRAM is freed immediately.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import threading
import time
import traceback
import wave
from pathlib import Path
from typing import Any

import numpy as np
from scipy.signal import resample_poly

SCRIPT_DIR = Path(__file__).resolve().parent
GSV_DIR = SCRIPT_DIR / "gpt-sovits"
TARGET_SR = 22050


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.part")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _save_clean_22k_wav(
    audio: np.ndarray,
    src_sr: int,
    out_path: Path,
    target_sr: int = TARGET_SR,
    keep_head_ms: int = 30,
    keep_tail_ms: int = 140,
    thresh_ratio: float = 0.007,
) -> None:
    arr = np.asarray(audio)
    if arr.ndim > 1:
        arr = arr.mean(axis=1) if arr.shape[1] < arr.shape[0] else arr.mean(axis=0)
    if arr.dtype == np.int16:
        f32 = arr.astype(np.float32) / 32768.0
    else:
        f32 = arr.astype(np.float32)
        mx = float(np.max(np.abs(f32))) if f32.size else 0.0
        if mx > 1.5:
            f32 = f32 / 32768.0

    if src_sr != target_sr and f32.size > 4:
        g = math.gcd(int(src_sr), int(target_sr))
        f32 = resample_poly(f32, target_sr // g, src_sr // g).astype(np.float32)

    abs_f = np.abs(f32)
    peak = float(abs_f.max()) if abs_f.size else 0.0
    if peak >= 0.004:
        thresh = max(0.0025, peak * thresh_ratio)
        active = np.flatnonzero(abs_f >= thresh)
        if active.size > 0:
            head_pad = int(target_sr * keep_head_ms / 1000.0)
            tail_pad = int(target_sr * keep_tail_ms / 1000.0)
            start = max(0, int(active[0]) - head_pad)
            end = min(f32.size, int(active[-1]) + tail_pad + 1)
            f32 = f32[start:end]

    fade_n = min(int(target_sr * 0.015), f32.size // 2)
    if fade_n > 2:
        fade_out = 0.5 * (1.0 + np.cos(np.linspace(0.0, np.pi, fade_n, dtype=np.float32)))
        f32 = f32.copy()
        f32[-fade_n:] *= fade_out

    pcm = np.clip(f32 * 32767.0, -32767.0, 32767.0).astype(np.int16)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(f".{out_path.name}.{os.getpid()}.part.wav")
    try:
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(target_sr)
            w.writeframes(pcm.tobytes())
        tmp.replace(out_path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Build offline GPT-SoVITS v2Pro voice pack")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--prompt-text", required=True)
    parser.add_argument("--prompt-lang", default="zh")
    parser.add_argument("--gpt-weights", required=True)
    parser.add_argument("--sovits-weights", required=True)
    parser.add_argument("--progress", required=True)
    parser.add_argument("--speed-factor", type=float, default=0.94)
    parser.add_argument("--voice-id", default="azuma")
    args = parser.parse_args()

    manifest_path = Path(args.manifest).resolve()
    ref_path = Path(args.ref).resolve()
    gpt_w = Path(args.gpt_weights).resolve()
    sovits_w = Path(args.sovits_weights).resolve()
    progress_path = Path(args.progress).resolve()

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
        print(f"[build_pack_gsv] All {total} clips already cached.")
        return

    try:
        for req_p in (ref_path, gpt_w, sovits_w):
            if not req_p.is_file():
                raise FileNotFoundError(f"Missing required file: {req_p}")

        _report(already_done, "正在加载 GPT-SoVITS v2Pro 专训模型到 RTX 4070...", stage="loading_model")
        print(f"[build_pack_gsv] Loading GPT-SoVITS v2Pro for {args.voice_id}...", flush=True)

        os.chdir(str(GSV_DIR))
        (GSV_DIR / "GPT_SoVITS" / "pretrained_models" / "fast_langdetect").mkdir(parents=True, exist_ok=True)
        sys.path.insert(0, str(GSV_DIR))
        sys.path.insert(0, str(GSV_DIR / "GPT_SoVITS"))

        # Pure-Python drop-in alias so Windows needs no MSVC build tools for `jieba_fast`
        try:
            import jieba_fast  # noqa: F401
        except ImportError:
            import jieba
            import jieba.posseg
            sys.modules["jieba_fast"] = jieba
            sys.modules["jieba_fast.posseg"] = jieba.posseg

        from GPT_SoVITS.TTS_infer_pack.TTS import TTS, TTS_Config

        cfg_dict = {
            "custom": {
                "device": "cuda",
                "is_half": True,
                "version": "v2Pro",
                "t2s_weights_path": str(gpt_w),
                "vits_weights_path": str(sovits_w),
                "cnhuhbert_base_path": "GPT_SoVITS/pretrained_models/chinese-hubert-base",
                "bert_base_path": "GPT_SoVITS/pretrained_models/chinese-roberta-wwm-ext-large",
            }
        }
        tts_cfg = TTS_Config(cfg_dict)
        tts = TTS(tts_cfg)
        print(f"[build_pack_gsv] Model ready in {time.time() - t_start:.1f}s. Pending: {len(pending)}/{total}", flush=True)

        completed = already_done
        for it in pending:
            text = str(it.get("text") or "").strip()
            out_path = Path(it["out_path"]).resolve()
            if not text:
                completed += 1
                continue
            _report(completed, text, stage="synthesizing")
            t0 = time.perf_counter()
            req = {
                "text": text,
                "text_lang": "all_zh",
                "ref_audio_path": str(ref_path),
                "prompt_text": str(args.prompt_text),
                "prompt_lang": "all_zh" if str(args.prompt_lang or "zh").lower() in ("zh", "all_zh") else str(args.prompt_lang),
                "top_k": 15,
                "top_p": 0.85,
                "temperature": 0.75,
                "text_split_method": "cut5",
                "batch_size": 1,
                "speed_factor": float(args.speed_factor),
                "fragment_interval": 0.25,
                "seed": 42,
                "parallel_infer": True,
                "repetition_penalty": 1.35,
            }
            sr_out = TARGET_SR
            audio_chunks: list[np.ndarray] = []
            for sr_i, chunk in tts.run(req):
                sr_out = int(sr_i)
                audio_chunks.append(np.asarray(chunk))
            if not audio_chunks:
                raise RuntimeError(f"Empty audio returned for: {text}")
            merged = np.concatenate(audio_chunks, axis=0) if len(audio_chunks) > 1 else audio_chunks[0]
            _save_clean_22k_wav(merged, sr_out, out_path, target_sr=TARGET_SR)
            if not out_path.is_file() or out_path.stat().st_size <= 1024:
                raise RuntimeError(f"WAV write too small for: {text}")
            completed += 1
            if completed % 10 == 0 or completed == total or len(pending) <= 5:
                print(f"[build_pack_gsv] ({completed}/{total}) {time.perf_counter() - t0:.2f}s -> {text}", flush=True)
            _report(completed, text, stage="synthesizing")

        _report(completed, "", done=True, stage="done")
        print(f"[build_pack_gsv] Done! {completed}/{total} clips ready in {time.time() - t_start:.1f}s.", flush=True)
    except Exception as exc:
        traceback.print_exc()
        _report(already_done, "", done=True, error=str(exc), stage="error")
        sys.exit(1)


if __name__ == "__main__":
    main()
