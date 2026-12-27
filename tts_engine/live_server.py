"""Optional lightweight on-demand IndexTTS-2.5 synthesis worker (127.0.0.1:8766).

Automatically shuts itself down after `--idle-timeout` seconds (default 120s) so GPU VRAM
is never held indefinitely while playing League of Legends.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
INDEXTTS_DIR = SCRIPT_DIR / "index-tts"
MAX_BODY_BYTES = 65536


def check_auth_token(header_token: str | None, expected_token: str) -> bool:
    """Constant-time token check for the local TTS worker."""
    if not expected_token or not header_token:
        return False
    return secrets.compare_digest(header_token, expected_token)


def _is_within(path: Path, base: Path) -> bool:
    try:
        path.resolve().relative_to(base.resolve())
        return True
    except ValueError:
        return False


def validate_synthesize_paths(
    ref_audio: str,
    out_path: str,
    allowed_ref_dirs: list[Path],
    allowed_out_dir: Path,
) -> tuple[Path, Path]:
    """Validate reference audio and output paths stay inside sandboxed directories."""
    if not ref_audio or not out_path:
        raise ValueError("ref_audio and out_path are required")
    ref_resolved = Path(ref_audio).resolve()
    out_resolved = Path(out_path).resolve()

    if not any(_is_within(ref_resolved, d) for d in allowed_ref_dirs):
        raise PermissionError("ref_audio path is outside allowed reference directories")
    if not ref_resolved.is_file():
        raise FileNotFoundError("ref_audio file does not exist")

    if not _is_within(out_resolved, allowed_out_dir):
        raise PermissionError("out_path is outside allowed output directory")
    if out_resolved.suffix.lower() != ".wav":
        raise PermissionError("out_path must be a .wav file")

    return ref_resolved, out_resolved


def main() -> None:
    parser = argparse.ArgumentParser(description="On-demand IndexTTS-2.5 HTTP worker")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--model-dir", default="checkpoints")
    parser.add_argument("--idle-timeout", type=float, default=120.0)
    parser.add_argument("--token", default="", help="Shared auth token (or HEXCOACH_TTS_TOKEN env var)")
    parser.add_argument(
        "--allowed-out-dir",
        default=str(REPO_ROOT / "data_cache" / "voice_packs"),
        help="Sandbox root directory for synthesized .wav outputs",
    )
    parser.add_argument(
        "--allowed-ref-dir",
        action="append",
        default=[],
        help="Allowed reference audio directory (repeatable)",
    )
    args = parser.parse_args()

    expected_token = (args.token or os.environ.get("HEXCOACH_TTS_TOKEN") or "").strip()
    if not expected_token:
        expected_token = secrets.token_urlsafe(24)
        print("[live_server] Generated ephemeral auth token (set HEXCOACH_TTS_TOKEN to share with HexCoach).")

    allowed_out_dir = Path(args.allowed_out_dir).resolve()
    if args.allowed_ref_dir:
        allowed_ref_dirs = [Path(p).resolve() for p in args.allowed_ref_dir]
    else:
        allowed_ref_dirs = [
            (REPO_ROOT / "voices").resolve(),
            (allowed_out_dir / "_custom_refs").resolve(),
        ]

    if str(INDEXTTS_DIR) not in sys.path:
        sys.path.insert(0, str(INDEXTTS_DIR))
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    from build_pack import _trim_silence_wav  # noqa: E402

    os.chdir(str(INDEXTTS_DIR))
    model_dir = Path(args.model_dir)
    cfg_path = model_dir / "config.yaml"

    from indextts.infer_v2_5 import IndexTTS2

    tts = IndexTTS2(cfg_path=str(cfg_path), model_dir=str(model_dir), use_bf16=True)
    lock = threading.Lock()
    state = {"last_active": time.time()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *msg_args) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                state["last_active"] = time.time()
                self._send_json(200, {"ok": True, "idle_sec": round(time.time() - state["last_active"], 1)})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/synthesize":
                self._send_json(404, {"error": "not found"})
                return
            if not check_auth_token(self.headers.get("X-HexCoach-Token"), expected_token):
                self._send_json(403, {"error": "forbidden"})
                return
            try:
                length = int(self.headers.get("Content-Length") or "0")
            except ValueError:
                self._send_json(400, {"error": "invalid Content-Length"})
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self._send_json(413 if length > MAX_BODY_BYTES else 400, {"error": "invalid payload size"})
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                text = str(body.get("text") or "").strip()
                lang = str(body.get("lang") or "ZH").upper()
                duration_factor = float(body.get("duration_factor") or 1.12)
                if not text:
                    self._send_json(400, {"error": "invalid text"})
                    return
                try:
                    ref_resolved, out_resolved = validate_synthesize_paths(
                        ref_audio=str(body.get("ref_audio") or ""),
                        out_path=str(body.get("out_path") or ""),
                        allowed_ref_dirs=allowed_ref_dirs,
                        allowed_out_dir=allowed_out_dir,
                    )
                except PermissionError as exc:
                    self._send_json(403, {"error": str(exc)})
                    return
                except (ValueError, FileNotFoundError) as exc:
                    self._send_json(400, {"error": str(exc)})
                    return

                out_resolved.parent.mkdir(parents=True, exist_ok=True)
                tmp = out_resolved.with_name(f".{out_resolved.name}.{os.getpid()}.part.wav")
                with lock:
                    state["last_active"] = time.time()
                    try:
                        tts.infer(
                            spk_audio_prompt=str(ref_resolved),
                            text=text,
                            lang=lang,
                            output_path=str(tmp),
                            duration_factor=duration_factor,
                            temperature=0.72,
                            top_p=0.82,
                            verbose=False,
                        )
                        if not tmp.is_file() or tmp.stat().st_size <= 512:
                            raise RuntimeError("empty audio output")
                        _trim_silence_wav(tmp)
                        tmp.replace(out_resolved)
                    finally:
                        if tmp.exists():
                            try:
                                tmp.unlink()
                            except OSError:
                                pass
                    state["last_active"] = time.time()
                self._send_json(200, {"ok": True, "out_path": str(out_resolved)})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

    server = ThreadingHTTPServer((args.host, args.port), Handler)

    def _idle_watchdog() -> None:
        while True:
            time.sleep(5.0)
            if (time.time() - state["last_active"]) >= args.idle_timeout:
                print(f"[live_server] Idle for {args.idle_timeout:.0f}s, shutting down to free VRAM.")
                server.shutdown()
                return

    threading.Thread(target=_idle_watchdog, daemon=True).start()
    print(f"[live_server] IndexTTS-2.5 ready on http://{args.host}:{args.port} (idle timeout {args.idle_timeout:.0f}s)")
    server.serve_forever()


if __name__ == "__main__":
    main()
