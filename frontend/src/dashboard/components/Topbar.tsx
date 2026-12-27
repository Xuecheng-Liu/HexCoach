import { formatRelativeTime, formatSnapshotDate } from "../../lib/format";
import {
  aiModalOpen,
  connectionMode,
  manualSyncInFlight,
  previewCurrentCue,
  scanScreenNow,
  snapshot,
  switchLanguage,
  syncData,
  tr,
  uiLang,
  uploadScreenshotFile,
} from "../../state/store";
import { VoiceAvatar } from "./Common";

export function Topbar() {
  const snap = snapshot.value;
  const lang = uiLang.value;
  const ds = snap?.dataset;
  const gs = snap?.game_status;
  const os = snap?.ocr_status;
  const ai = snap?.ai_advice;
  const vs = snap?.voice_status;
  const mode = connectionMode.value;

  const matchesM = ds?.matches ? (ds.matches / 1e6).toFixed(1) : "?";
  const snapDateTxt = formatSnapshotDate(lang, ds?.snapshot_at);
  const checkedTxt = formatRelativeTime(lang, ds?.last_checked_at);
  const intervalHrs = ds?.auto_interval_hours || 6;
  const syncTail = ds?.syncing
    ? tr("meta_syncing")
    : ds?.last_check_result === "error"
    ? tr("meta_sync_err")
    : tr("meta_checked", { time: checkedTxt, hrs: intervalHrs });
  const metaLine = ds
    ? tr("meta_patch_line", {
        patch: ds.patch || "?",
        seq: ds.seq || "?",
        matches: matchesM,
        date: snapDateTxt,
        tail: syncTail,
      })
    : tr("meta_loading");

  const gap = ds?.patch_gap as { active?: boolean; note?: string } | undefined;

  // Game status pill
  const locTag = gs?.locale ? ` · ${gs.region || ""}/${gs.locale}` : "";
  let gameDotCls = "dot";
  let gameText = tr("game_detecting");
  if (gs) {
    if (gs.connected && gs.phase === "InGame") {
      gameDotCls = "dot live";
      gameText = tr("game_ingame", { src: gs.source, loc: locTag });
    } else if (gs.connected && gs.phase === "ChampSelect") {
      gameDotCls = "dot warn";
      gameText = tr("game_champ_select", { loc: locTag });
    } else if (gs.connected) {
      gameDotCls = "dot warn";
      gameText = tr("game_online", { phase: gs.phase, loc: locTag });
    } else {
      gameText = tr("game_waiting");
    }
  }

  // OCR status pill
  let ocrDotCls = "dot";
  let ocrText = tr("ocr_idle");
  if (os) {
    if (os.last_mode === "black_fullscreen") {
      ocrDotCls = "dot warn";
      ocrText = tr("ocr_black_screen");
    } else if (os.window_found) {
      ocrDotCls = "dot live";
      ocrText = tr("ocr_locked", { mode: os.last_mode || "watching" });
    } else if (snap?.settings?.scan_monitor_fallback) {
      ocrDotCls = "dot warn";
      ocrText = tr("ocr_fallback", { idx: snap.settings.monitor_index });
    } else if (os.last_raw_texts?.length) {
      ocrText = tr("ocr_last_raw", { txt: os.last_raw_texts.slice(0, 3).join(" / ") });
    } else {
      ocrText = tr("ocr_wait_game");
    }
  }

  const sseDotCls = mode === "sse" ? "dot live" : mode === "polling" ? "dot warn" : "dot";
  const sseLabel = mode === "sse" ? tr("sse_live") : mode === "polling" ? tr("sse_polling") : tr("sse_connecting");

  const aiDotCls = ai?.ready ? "dot live" : ai?.enabled && !ai.has_api_key ? "dot warn" : "dot";
  const voices = vs?.voices || [];
  const activeVoice = voices.find((v) => v.id === (vs?.voice_id || "browser")) || voices[0];

  const syncBusy = manualSyncInFlight.value || Boolean(ds?.syncing);
  const syncLabel = manualSyncInFlight.value
    ? tr("sync_checking")
    : ds?.syncing
    ? tr("sync_syncing")
    : tr("sync_btn_label");

  return (
    <header class="topbar">
      <div class="brand">
        <div class="brand-emblem">◆</div>
        <div>
          <h1>
            HEXCOACH <span class="brand-sub">{tr("brand_sub")}</span>
          </h1>
          <div class="meta-line" id="datasetMeta">
            {metaLine}
          </div>
          {gap?.active && gap.note ? (
            <div class="patch-gap-banner" id="patchGapBanner">
              ⚡ {gap.note}
            </div>
          ) : null}
        </div>
      </div>

      <div class="status-cluster">
        <div class="status-pill" id="gameStatusPill" title={tr("game_pill_title")}>
          <span class={gameDotCls} />
          <span>{gameText}</span>
        </div>

        <div class="status-pill" id="ocrStatusPill" title={tr("ocr_pill_title")}>
          <span class={ocrDotCls} />
          <span>{ocrText}</span>
        </div>

        <div class="status-pill sse-pill" title={tr("sse_title")}>
          <span class={sseDotCls} />
          <span>{sseLabel}</span>
        </div>

        <button class="btn btn-cyan" id="btnTestVoice" title={tr("btn_test_voice_title")} onClick={previewCurrentCue}>
          {activeVoice?.avatar ? (
            <span class="voice-btn-avatar-slot">
              <VoiceAvatar voice={activeVoice} className="voice-avatar-btn" />
            </span>
          ) : null}
          <span>{tr("btn_test_voice")}</span>
        </button>

        <button
          class="btn btn-ghost"
          id="btnAiSettings"
          title={tr("btn_ai_title")}
          onClick={() => {
            aiModalOpen.value = true;
          }}
        >
          <span class={aiDotCls} />
          <span>{tr("btn_ai")}</span>
        </button>

        <a
          class="btn btn-ghost btn-overlay-link"
          href="/overlay?preview=augments"
          target="_blank"
          rel="noopener noreferrer"
          title={tr("btn_overlay_title")}
        >
          {tr("btn_overlay")}
        </a>

        <div class="segmented lang-switch" id="langSwitch" title="Switch UI Language / 切换界面语言">
          <button
            type="button"
            class={lang === "zh" ? "active" : ""}
            onClick={() => void switchLanguage("zh")}
          >
            中文
          </button>
          <button
            type="button"
            class={lang === "en" ? "active" : ""}
            onClick={() => void switchLanguage("en")}
          >
            EN
          </button>
        </div>

        <button
          class="btn btn-ghost"
          id="btnSyncData"
          title={tr("btn_sync_title")}
          disabled={syncBusy}
          onClick={(e) => void syncData(Boolean(e.shiftKey))}
        >
          {syncLabel}
        </button>

        <button class="btn btn-ghost" id="btnScanNow" title={tr("btn_scan_title")} onClick={() => void scanScreenNow()}>
          {tr("btn_scan")}
        </button>

        <label class="btn btn-ghost" for="fileUploadInput" title={tr("btn_upload_title")}>
          {tr("btn_upload")}
        </label>
        <input
          type="file"
          id="fileUploadInput"
          accept="image/*"
          hidden
          onChange={(e) => {
            const inp = e.currentTarget;
            if (inp.files?.[0]) void uploadScreenshotFile(inp.files[0]);
            inp.value = "";
          }}
        />
      </div>
    </header>
  );
}
