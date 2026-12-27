# HexCoach · Automated Tactical Assistant for ARAM: Mayhem

**English** | [简体中文](./README.zh-CN.md)

A local, zero-touch augment pick, per-slot reroll EV, and team-comp counter assistant built for **single-monitor and dual-monitor League of Legends ARAM: Mayhem** (Queue `2400`) setups. Natively supports **`en_US`**, **`zh_MY`** (NA/overseas Simplified Chinese), **`zh_TW`**, and **`zh_CN`** clients.

📖 **Detailed User Guide (Chinese): [使用指南.md](./使用指南.md)** | **Single-Monitor Transparent Overlay Roadmap: [docs/overlay-plan.md](./docs/overlay-plan.md)**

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
5. **Incremental Hot-Swap Sync + NA Day-1 Patch Bridge**:
   - Loads cached stats instantly on startup and checks for updates asynchronously using a 4 KB `SHA-256` manifest and HTTP `ETag` caching. While running idle (never mid-match), refreshes every 6 hours with atomic hot-swapping.
   - On NA patch mornings when the game updates 1–2 days ahead of the stats dataset, automatically pulls 4-locale augment names from CommunityDragon to keep OCR working and polls every 1 hour until new stats land. A one-click **`🔄`** refresh button is also available in the dashboard header.
6. **Zero-GPU Offline VTuber Voice Packs (IndexTTS-2.5 + GPT-SoVITS v2Pro)**:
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
4. Open `http://127.0.0.1:8765`, click the audio preview/activate button once to unlock browser playback, then:
   - **Dual monitor**: drag the browser window onto Monitor #2.
   - **Single monitor**: leave the tab open in the background (don't close it) and play with voice callouts — no Alt-Tab required.

Stats sync incrementally in the background during normal use. Useful CLI options:

```powershell
.\.venv\Scripts\python.exe -m hextool --host 0.0.0.0 --no-browser  # Allow a phone/tablet on the same LAN as a companion screen
.\.venv\Scripts\python.exe -m hextool --sync-only                  # Fast incremental check and exit
.\.venv\Scripts\python.exe -m hextool --sync                       # Force full redownload and launch
```

## Data Sources & Acknowledgments

- ARAM: Mayhem win-rate and core-item statistics: [czgreat/aramhex-data](https://github.com/czgreat/aramhex-data) (CC BY-NC 4.0, personal non-commercial use only)
- Multi-locale augment ID mapping reference: [czgreat/aramhex](https://github.com/czgreat/aramhex) (MIT)
- Champion base stats, classes, and CDN icons: Riot Data Dragon & CommunityDragon

## License

- Source code in this repository is licensed under the **[MIT License](./LICENSE)**.
- Statistics fetched at runtime from [czgreat/aramhex-data](https://github.com/czgreat/aramhex-data) are governed by **CC BY-NC 4.0** (personal non-commercial use only).
- Optional local TTS engines, model weights, and third-party reference voice clips remain subject to their respective original licenses and copyrights and are intended strictly for personal, non-commercial use.
