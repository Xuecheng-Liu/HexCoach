"""Optional lightweight on-demand IndexTTS-2.5 synthesis worker (127.0.0.1:8766).

Automatically shuts itself down after `--idle-timeout` seconds (default 120s) so GPU VRAM
is never held indefinitely while playing League of Legends.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
INDEXTTS_DIR = SCRIPT_DIR / "index-tts"
if str(INDEXTTS_DIR) not in sys.path:
    sys.path.insert(0, str(INDEXTTS_DIR))

from build_pack import _trim_silence_wav  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="On-demand IndexTTS-2.5 HTTP worker")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--model-dir", default="checkpoints")
    parser.add_argument("--idle-timeout", type=float, default=120.0)
    args = parser.parse_args()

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
            try:
                length = int(self.headers.get("Content-Length") or "0")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                ref_audio = str(Path(body["ref_audio"]).resolve())
                text = str(body["text"]).strip()
                out_path = Path(body["out_path"]).resolve()
                lang = str(body.get("lang") or "ZH").upper()
                duration_factor = float(body.get("duration_factor") or 1.12)
                if not text or not Path(ref_audio).is_file():
                    self._send_json(400, {"error": "invalid text or ref_audio"})
                    return
                out_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = out_path.with_name(f".{out_path.name}.{os.getpid()}.part.wav")
                with lock:
                    state["last_active"] = time.time()
                    try:
                        tts.infer(
                            spk_audio_prompt=ref_audio,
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
                        tmp.replace(out_path)
                    finally:
                        if tmp.exists():
                            try:
                                tmp.unlink()
                            except OSError:
                                pass
                    state["last_active"] = time.time()
                self._send_json(200, {"ok": True, "out_path": str(out_path)})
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
