# HexCoach · Automated Tactical Assistant for ARAM: Mayhem

**English** | [简体中文](./README.zh-CN.md)

A local, zero-touch augment pick, per-slot reroll EV, real-time dynamic item build, and team-comp counter assistant built for **single-monitor and dual-monitor League of Legends ARAM: Mayhem** (Queue `2400`) setups. Natively supports **`en_US`**, **`zh_MY`** (NA/overseas Simplified Chinese), **`zh_TW`**, and **`zh_CN`** clients, with a full **bilingual English / Chinese UI** (`中文 | EN` toggle, `?lang=en` link, and automatic English mode on `en_US` clients).

📖 **Detailed User Guide (Chinese): [使用指南.md](./使用指南.md)** | **Dynamic Item Build & Cloud AI Doc: [docs/item-build-plan.md](./docs/item-build-plan.md)** | **Single-Monitor Transparent Overlay Roadmap: [docs/overlay-plan.md](./docs/overlay-plan.md)**

## Key Features

1. **Zero-Touch Voice Callouts (Single- & Dual-Monitor Ready)**:
   - Play safely in **Borderless** mode (read-only screen capture + official local APIs; zero DLL injection, zero memory reading, zero frame drops).
   - **Dual monitor**: keep the live dashboard on Monitor #2 while getting simultaneous voice callouts in your headset.
   - **Single monitor**: keep the browser tab open in the background after unlocking audio — no Alt-Tab needed in-game; just follow the voice callouts telling you which card to lock and which slots to reroll first. You can also launch with `--host 0.0.0.0 --no-browser` to use a phone or tablet on the same LAN as a companion screen.
2. **Live 10-Player Comp Sync & Champ Select Bench Ranking**:
   - During champ select, reads your lobby and bench via the local LCU API and ranks bench champions by win rate plus team-comp needs (frontline, AD/AP balance, etc.).
   - In game, automatically syncs both 5-player teams via Riot's official read-only Live Client Data API (`127.0.0.1:2999`) to generate real-time counter diagnostics.
3. **4-Locale Low-Overhead OCR + Passive Cursor Pick Memory**:
   - Single-threaded `RapidOCR` with thumbnail diffing (~0 overhead on static frames) recognizes `en_US`, `zh_MY`, `zh_TW`, and `zh_CN` augment titles while automatically filtering stat shards.
   - When the selection screen closes, passively records the augment slot your cursor hovered/clicked so future rounds factor in synergy bonuses and conflict warnings (e.g., *Back to Basics* sealing your ultimate).
4. **Per-Slot Reroll EV Engine**:
   - Modeled specifically for ARAM: Mayhem's rule of 1 independent free reroll per slot per round (no carryover). Computes backup-lock + joint upgrade probability and last-roll net expected value (`+EV`), giving clear **PICK**, **BACKUP**, **REROLL**, or **GAMBLE (+EV)** instructions.
5. **Real-Time Dynamic Item Build Advisor (Live `127.0.0.1:2999`)**:
   - Single-screen side-by-side cockpit layout keeps the 3 Augment cards, 5v5 comp, and **Dynamic Item Advisor** visible together with no scrolling required.
   - Combines core route locking (`core_builds.json`), Destiny Augment net win-rate lifts (`hero_augment_items.json`), hero suitability guardrails (`hero_items.json`), and unique-passive exclusivity filtering with live `2999` signals: enemy AD/AP threat & off-meta build detection (e.g. full AP Malphite), armor/MR/HP stacking counters, ally Grievous Wounds deduplication, dynamic boots, and gold/component combine hints. Gracefully falls back to offline 5v5 simulation between matches.
6. **Optional Local Ollama / Cloud AI Asynchronous Tactical Advisor**:
   - Supports **local Ollama** native `/api/chat` (`qwen3:8b` default, zero API key, `$0.0` cost, structured JSON schema, ChampSelect VRAM warmup & idle auto-unload), **Google Gemini Interactions API** (`gemini-3.5-flash-lite` default with `thinking_level: "low"`), and **OpenAI-compatible APIs** (DeepSeek, OpenAI, LM Studio, or compatible gateways) via pooled `httpx.Client` with bounded 429/5xx retries.
   - Grounded strictly in live match data, real tooltips, and statistical candidate allowlists (anti-hallucination whitelist + AD/AP guardrails). Runs asynchronously on game start, death, augment pick, and augment popup (Day-1 new card & hidden synergy badges) with 100% silent fallback when disabled, offline, or timed out. Keys remain strictly local in gitignored `data_cache/ai_config.json` (or `HEXCOACH_AI_*` env vars).
7. **Incremental Hot-Swap Sync + NA Day-1 Patch Bridge**:
   - Loads cached stats instantly on startup and checks for updates asynchronously using a 4 KB `SHA-256` manifest and HTTP `ETag` caching. While running idle (never mid-match), refreshes every 6 hours with atomic hot-swapping.
   - On NA patch mornings when the game updates 1–2 days ahead of the stats dataset, automatically pulls 4-locale augment names from CommunityDragon to keep OCR working and polls every 1 hour until new stats land. A one-click **`🔄`** refresh button is also available in the dashboard header.
8. **Zero-GPU Offline VTuber Voice Packs (IndexTTS-2.5 + GPT-SoVITS v2Pro)**:
   - Includes 6 built-in VTuber personas with custom catchphrases and live playback speed control (`0.85x–1.1x`): **Azuma (东雪莲, GPT-SoVITS v2Pro)**, **Taffy (永雏塔菲)**, **Nana7mi (七海Nana7mi)**, **Hazel (灰泽满)**, **Azusa (阿梓)**, and **Nailv (奶绿)**. Drop any 5–10 s clean dry vocal into `voices/custom/` to add your own voice automatically.
   - During matches, stitches pre-generated local `.wav` clips in milliseconds with **0% GPU/VRAM usage**. Generate full offline packs with one click (resumable), and optionally enable on-demand live synthesis (auto-unloads after 120 s idle).
   - Pre-built voice packs and offline data caches can be downloaded directly from [GitHub Releases](https://github.com/Xuecheng-Liu/HexCoach/releases) and extracted to the repository root.

## Quick Start

1. Set League of Legends display mode to **Borderless**.
2. *(Optional)* Download the pre-built voice packs and offline data bundle from [GitHub Releases](https://github.com/Xuecheng-Liu/HexCoach/releases) and extract into the repository root (gives zero-GPU VTuber voice playback without needing an RTX GPU or installing local TTS models):
   ```powershell
   Expand-Archive .\hexcoach-voice-packs.zip -DestinationPath . -Force
   Expand-Archive .\hexcoach-data-cache.zip -DestinationPath . -Force
   ```
3. Double-click **`start.bat`** (or run `.\.venv\Scripts\python.exe -m hextool`).
4. Open `http://127.0.0.1:8765` (or **`http://127.0.0.1:8765/?lang=en`** / click **`EN`** in the topbar; auto-switches to English on `en_US` clients), click the audio preview/activate button once to unlock browser playback, then:
   - **Dual monitor**: drag the browser window onto Monitor #2.
   - **Single monitor**: leave the tab open in the background (don't close it) and play with voice callouts — no Alt-Tab required.
   - *(Optional)* Click **`🤖 AI Advisor`** in the topbar to enable Cloud AI reviews with your Gemini or OpenAI-compatible API key (stored locally only, 0% VRAM).

Stats sync incrementally in the background during normal use. Useful CLI options:

```powershell
.\.venv\Scripts\python.exe -m hextool --host 0.0.0.0 --no-browser --lan-token <secret>  # LAN companion screen + optional token for remote admin actions
.\.venv\Scripts\python.exe -m hextool --sync-only                                       # Fast incremental check and exit
.\.venv\Scripts\python.exe -m hextool --sync                                            # Force full redownload and launch
```

## Architecture & Development

HexCoach follows a layered local-engine architecture (`hextool/domain/`, `hextool/ai/`, `hextool/engine/`, `hextool/api/`):

- **Real-time SSE Stream**: `GET /api/events` (pushing `snapshot`, `state_changed`, `ocr_update`, `riot_poll`, and `ai_updated` events from a thread-safe `EventBroker`)
- **Dual-Surface Preact + TypeScript Frontend (`frontend/`)**: Built with Vite + `@preact/signals` + `openapi-typescript` (types generated from FastAPI OpenAPI schema), compiling into `hextool/static/dist/` so end users need zero Node.js at runtime. Serves both **`/`** (Companion Dashboard) and **`/overlay`** (transparent HUD preview: `/overlay?preview=augments|bench|items|all`).
- **Observability & Contracts**: `GET /healthz`, `GET /api/diagnostics` (LAN-guarded), and auto-generated OpenAPI schema at `/docs`
- **Unified Settings**: `HEXCOACH_*` environment variables with CLI override precedence (`CLI > Env > Defaults`)

```powershell
uv sync                                                                # Install runtime + dev dependencies from uv.lock
.\.venv\Scripts\python.exe -m pytest -q                                # Run hermetic offline test suite
.\.venv\Scripts\python.exe -m ruff check hextool tests scripts tts_engine/live_server.py
.\.venv\Scripts\python.exe -m mypy hextool
.\.venv\Scripts\python.exe -m bandit -r hextool tts_engine/live_server.py -c pyproject.toml -ll -q
.\.venv\Scripts\python.exe scripts/export_openapi.py frontend/openapi.json  # Export OpenAPI schema for TS types
npm --prefix frontend run gen:types                                    # Regenerate frontend/src/api/schema.d.ts
npm --prefix frontend run typecheck                                    # Strict TypeScript check
npm --prefix frontend test                                             # Vitest frontend unit tests
npm --prefix frontend run build                                        # Rebuild hextool/static/dist/
```

## Data Sources & Acknowledgments

- ARAM: Mayhem win-rate and core-item statistics: [czgreat/aramhex-data](https://github.com/czgreat/aramhex-data) (CC BY-NC 4.0, personal non-commercial use only)
- Multi-locale augment ID mapping reference: [czgreat/aramhex](https://github.com/czgreat/aramhex) (MIT)
- Champion base stats, classes, and CDN icons: Riot Data Dragon & CommunityDragon

## License

- Source code in this repository is licensed under the **[MIT License](./LICENSE)**.
- Statistics fetched at runtime from [czgreat/aramhex-data](https://github.com/czgreat/aramhex-data) are governed by **CC BY-NC 4.0** (personal non-commercial use only).
- Optional local TTS engines, model weights, and third-party reference voice clips remain subject to their respective original licenses and copyrights and are intended strictly for personal, non-commercial use.
