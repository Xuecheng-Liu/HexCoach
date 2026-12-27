"""CLI entrypoint: starts HexCoach server and opens the Second-Monitor dashboard."""

from __future__ import annotations

import argparse
import logging
import threading
import time
import webbrowser

import uvicorn

from .config import load_settings
from .data_store import DataStore
from .server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="HexCoach: NA ARAM Mayhem Second-Monitor Assistant")
    parser.add_argument("--host", default=None, help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=None, help="Bind port (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not auto-open browser tab")
    parser.add_argument("--sync", action="store_true", help="Force full upstream data re-download on startup")
    parser.add_argument(
        "--sync-only",
        action="store_true",
        help="Check/update cached dataset from upstream and exit immediately",
    )
    parser.add_argument(
        "--lan-token",
        default=None,
        help="Optional shared token allowing LAN devices to access admin endpoints (or HEXCOACH_LAN_TOKEN)",
    )
    args = parser.parse_args()

    settings = load_settings(
        host=args.host,
        port=args.port,
        lan_token=args.lan_token,
    )

    log_level = getattr(logging, settings.log_level.upper(), logging.INFO)
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    store = DataStore(cache_dir=settings.cache_dir) if settings.cache_dir is not None else DataStore()
    if args.sync_only:
        print("[HexCoach] Checking upstream ARAM: Mayhem dataset updates...")
        info = store.sync(force=bool(args.sync))
        print(f"[HexCoach] {info.get('summary')}")
        return
    if args.sync:
        print("[HexCoach] Force-syncing latest ARAM: Mayhem stats & NA static assets...")
        store.sync(force=True)
    else:
        print("[HexCoach] Loading local dataset cache (async update check runs automatically in background)...")
        store.load_or_sync()

    url = f"http://{settings.host}:{settings.port}"
    if settings.host not in {"127.0.0.1", "localhost", "::1"}:
        if settings.lan_token:
            print("[HexCoach] LAN mode: admin endpoints require X-HexCoach-Token matching --lan-token.")
        else:
            print(
                "[HexCoach] LAN mode: admin endpoints are restricted to localhost "
                "(set --lan-token or HEXCOACH_LAN_TOKEN to allow remote admin access)."
            )
    print(f"[HexCoach] Ready! Second-Monitor Tactical Dashboard: {url}")
    print("[HexCoach] Tip: Drag the opened browser window onto Monitor #2.")

    app = create_app(
        store=store,
        start_workers=True,
        lan_token=settings.lan_token,
        settings=settings,
    )

    if not args.no_browser:
        def _open() -> None:
            time.sleep(0.9)
            try:
                webbrowser.open(url)
            except Exception:
                pass

        threading.Thread(target=_open, daemon=True).start()

    uvicorn.run(app, host=settings.host, port=settings.port, log_level="warning")


if __name__ == "__main__":
    main()
