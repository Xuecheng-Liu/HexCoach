import { signal } from "@preact/signals";
import { apiGet, apiPost, apiUploadFile } from "../api/client";
import { type ConnectionMode, StateStreamClient } from "../api/stream";
import type {
  AIAnalyzePayload,
  AugmentCatalogItem,
  CatalogResponse,
  DataSyncPayload,
  HeroEntry,
  StateSnapshot,
  UpdateStateRequest,
  VisionScanPayload,
  VoiceBuildPayload,
  VoiceStatus,
} from "../api/types";
import { playChime, speakCue, stopCurrentSpeech } from "../lib/audio";
import { type I18nKey, type UiLang, t } from "../lib/i18n";

export interface PickerMode {
  kind: "my_hero" | "ally" | "enemy" | "picked" | "choice_slot";
  slotIndex: number;
  rarity: string;
}

export const catalog = signal<CatalogResponse>({ heroes: [], augments: [], monitors: [], catalog_version: 0 });
export const heroById = signal<Record<string, HeroEntry>>({});
export const augById = signal<Record<string, AugmentCatalogItem>>({});
export const snapshot = signal<StateSnapshot | null>(null);
export const uiLang = signal<UiLang>("zh");
export const connectionMode = signal<ConnectionMode>("connecting");
export const voiceEnabled = signal<boolean>(true);
export const audioUnlocked = signal<boolean>(false);
export const toastMessage = signal<string | null>(null);
export const pickerMode = signal<PickerMode | null>(null);
export const aiModalOpen = signal<boolean>(false);
export const manualSyncInFlight = signal<boolean>(false);
export const flashCardsTick = signal<number>(0);
export const flashItemTick = signal<number>(0);

let currentVersion = 0;
let catalogVersion = 0;
let lastAnnouncedSeq = -1;
let wasBuildRunning = false;
let lastBuyAlertKey = "";
let lastAiOverrideFp = "";
let toastTimer: ReturnType<typeof setTimeout> | null = null;
let buildPollTimer: ReturnType<typeof setTimeout> | null = null;
let streamClient: StateStreamClient | null = null;

export function tr(key: I18nKey, vars?: Record<string, string | number>): string {
  return t(uiLang.value, key, vars);
}

export function showToast(msg: string, ms = 2600): void {
  toastMessage.value = msg;
  if (toastTimer !== null) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastMessage.value = null;
  }, ms);
}

export function syncDocumentLang(lang: UiLang): void {
  uiLang.value = lang;
  document.documentElement.lang = lang === "en" ? "en" : "zh-CN";
  document.title = t(lang, "page_title");
}

function stopVoiceBuildPoller(): void {
  if (buildPollTimer !== null) {
    clearTimeout(buildPollTimer);
    buildPollTimer = null;
  }
}

function ensureVoiceBuildPoller(): void {
  if (buildPollTimer !== null) return;
  const tick = async () => {
    buildPollTimer = null;
    const running = Boolean(snapshot.value?.voice_status?.build_job?.running);
    if (!running) return;
    try {
      const vs = await apiGet<VoiceStatus>("/api/voices");
      if (snapshot.value) {
        applySnapshot({ ...snapshot.value, voice_status: vs }, true);
      }
    } catch {
      // ignore transient error while polling build job
    }
    if (snapshot.value?.voice_status?.build_job?.running) {
      buildPollTimer = setTimeout(tick, 1000);
    }
  };
  buildPollTimer = setTimeout(tick, 1000);
}

export async function refreshCatalog(): Promise<void> {
  try {
    const cat = await apiGet<CatalogResponse>("/api/catalog");
    catalog.value = cat;
    catalogVersion = cat.catalog_version || catalogVersion;
    heroById.value = Object.fromEntries((cat.heroes || []).map((h) => [h.id, h]));
    augById.value = Object.fromEntries((cat.augments || []).map((a) => [a.id, a]));
  } catch {
    // ignore transient catalog fetch error
  }
}

export function applySnapshot(snap: StateSnapshot | null | undefined, fromBuildPoll = false): void {
  if (!snap || (snap as { unchanged?: boolean }).unchanged) return;
  const isInitialLoad = lastAnnouncedSeq === -1;
  snapshot.value = snap;
  currentVersion = snap.version || currentVersion;

  const ds = snap.dataset;
  if (ds?.catalog_version && catalogVersion && ds.catalog_version !== catalogVersion) {
    catalogVersion = ds.catalog_version;
    void refreshCatalog();
  } else if (ds?.catalog_version && !catalogVersion) {
    catalogVersion = ds.catalog_version;
  }

  const nextLang: UiLang = snap.settings?.ui_lang === "en" ? "en" : "zh";
  if (nextLang !== uiLang.value) {
    syncDocumentLang(nextLang);
  }

  // Voice build completion transitions
  const job = snap.voice_status?.build_job;
  const isRunning = Boolean(job?.running);
  if (wasBuildRunning && !isRunning) {
    if (job?.stage === "done") {
      showToast(tr("toast_pack_done"), 4500);
    } else if (job?.stage === "error") {
      showToast(tr("toast_pack_error", { err: job.error || "build.log" }), 5000);
    } else if (job?.stage === "stopped") {
      showToast(tr("toast_pack_stopped"), 3500);
    }
  }
  wasBuildRunning = isRunning;
  if (isRunning) {
    ensureVoiceBuildPoller();
  } else if (!fromBuildPoll) {
    stopVoiceBuildPoller();
  }

  // Announce new augment selection or mid-round reroll
  const ev = snap.evaluation;
  if (typeof snap.announce_seq === "number" && snap.announce_seq !== lastAnnouncedSeq) {
    lastAnnouncedSeq = snap.announce_seq;
    if (!isInitialLoad && ev?.voice_cue) {
      flashCardsTick.value += 1;
      void speakCue({
        text: ev.voice_cue,
        force: false,
        voiceEnabled: voiceEnabled.value,
        voiceId: snap.settings?.voice_id || "browser",
        voiceSpeed: snap.settings?.voice_speed || 1.0,
        liveTtsFallback: Boolean(snap.settings?.live_tts_fallback),
        lang: uiLang.value,
        voiceParts: ev.voice_parts ?? null,
      });
    }
  }

  // Fountain buy-ready / AI override alert
  const ia = snap.item_advice;
  const aiItem = snap.ai_advice?.item;
  let shouldFlashItem = false;
  if (ia?.mode === "live" && ia.self_status?.is_dead && ia.next_primary?.gold?.affordable_now) {
    const buyKey = `buy:${ia.next_primary.id}:${ia.self_status.scores?.deaths || 0}`;
    if (buyKey !== lastBuyAlertKey) {
      lastBuyAlertKey = buyKey;
      shouldFlashItem = true;
    }
  }
  if (
    aiItem?.status === "ready" &&
    aiItem.data &&
    Boolean((aiItem.data as { override_statistical?: boolean }).override_statistical) &&
    aiItem.fingerprint &&
    aiItem.fingerprint !== lastAiOverrideFp
  ) {
    if (lastAiOverrideFp !== "") {
      shouldFlashItem = true;
    }
    lastAiOverrideFp = aiItem.fingerprint;
  }
  if (shouldFlashItem) {
    flashItemTick.value += 1;
    if (voiceEnabled.value && audioUnlocked.value) {
      playChime();
    }
  }
}

export async function initDashboard(): Promise<void> {
  await refreshCatalog();
  let initialSnap = await apiGet<StateSnapshot>("/api/state");

  const urlLang = new URLSearchParams(window.location.search).get("lang");
  if (urlLang === "en" || urlLang === "zh") {
    syncDocumentLang(urlLang);
    if (initialSnap.settings?.ui_lang !== urlLang) {
      try {
        initialSnap = await apiPost<StateSnapshot>("/api/state", { ui_lang: urlLang });
      } catch {
        // ignore
      }
    }
  } else {
    syncDocumentLang(initialSnap.settings?.ui_lang === "en" ? "en" : "zh");
  }

  applySnapshot(initialSnap);

  if (streamClient) streamClient.close();
  streamClient = new StateStreamClient({
    getVersion: () => currentVersion,
    onSnapshot: (snap) => applySnapshot(snap),
    onModeChange: (mode) => {
      connectionMode.value = mode;
    },
  });
  streamClient.start();
}

export function disposeDashboard(): void {
  stopVoiceBuildPoller();
  if (toastTimer !== null) {
    clearTimeout(toastTimer);
    toastTimer = null;
  }
  if (streamClient) {
    streamClient.close();
    streamClient = null;
  }
  stopCurrentSpeech();
}

export async function updateBackendState(patch: UpdateStateRequest): Promise<StateSnapshot | null> {
  try {
    const snap = await apiPost<StateSnapshot>("/api/state", patch);
    applySnapshot(snap);
    return snap;
  } catch (err) {
    showToast(tr("toast_update_err", { err: (err as Error).message }));
    return null;
  }
}

export async function switchLanguage(nextLang: UiLang): Promise<void> {
  syncDocumentLang(nextLang);
  await updateBackendState({ ui_lang: nextLang });
  showToast(t(nextLang, "toast_lang_switched"));
}

export async function pickAugment(augId: string): Promise<void> {
  try {
    const snap = await apiPost<StateSnapshot>("/api/pick", { augment_id: augId, clear_choices: false });
    applySnapshot(snap);
    const aug = augById.value[augId];
    const disp = aug ? (uiLang.value === "en" ? aug.name_en : aug.name_my || aug.name_cn || aug.name_en) : augId;
    showToast(tr("toast_pick_ok", { name: disp }));
  } catch (err) {
    showToast(tr("toast_pick_err", { err: (err as Error).message }));
  }
}

export async function applyPreset(presetKey: string, label: string): Promise<void> {
  try {
    const snap = await apiPost<StateSnapshot>(`/api/preset/${presetKey}`);
    applySnapshot(snap);
    showToast(tr("toast_preset_switched", { label }));
  } catch (err) {
    showToast(tr("toast_update_err", { err: (err as Error).message }));
  }
}

export async function syncData(force: boolean): Promise<void> {
  manualSyncInFlight.value = true;
  showToast(tr(force ? "toast_sync_force" : "toast_sync_inc"));
  try {
    const res = await apiPost<DataSyncPayload>("/api/data/sync", { force });
    if (res.sync?.changed || force) {
      await refreshCatalog();
    }
    applySnapshot(res.snapshot);
    const msg = res.sync?.summary || tr("toast_sync_done");
    showToast(res.sync?.changed ? `✅ ${msg}` : `✓ ${msg}`, 4200);
  } catch (err) {
    showToast(tr("toast_sync_err", { err: (err as Error).message }), 4200);
  } finally {
    manualSyncInFlight.value = false;
  }
}

export async function scanScreenNow(): Promise<void> {
  showToast(tr("toast_scanning"));
  try {
    const res = await apiPost<VisionScanPayload>("/api/vision/scan-now");
    applySnapshot(res.snapshot);
    const n = (res.scan?.matched_ids || []).length;
    showToast(
      n > 0
        ? tr("toast_scan_ok", { n })
        : tr("toast_scan_empty", { mode: res.scan?.mode || tr("toast_none") }),
    );
  } catch (err) {
    showToast(tr("toast_scan_err", { err: (err as Error).message }));
  }
}

export async function uploadScreenshotFile(file: File | null | undefined): Promise<void> {
  if (!file) return;
  showToast(tr("toast_ocr_uploading"));
  try {
    const res = await apiUploadFile<VisionScanPayload>("/api/vision/upload", file);
    applySnapshot(res.snapshot);
    const matched = res.scan?.matched_ids || [];
    if (matched.length > 0) {
      showToast(tr("toast_ocr_ok", { n: matched.length }));
    } else {
      const txt = (res.scan?.raw_texts || []).slice(0, 4).join(", ") || tr("toast_none");
      showToast(tr("toast_ocr_empty", { txt }), 4000);
    }
  } catch (err) {
    showToast(tr("toast_ocr_err", { err: (err as Error).message }));
  }
}

export async function buildOrStopVoicePack(): Promise<void> {
  const vs = snapshot.value?.voice_status;
  if (vs?.build_job?.running) {
    try {
      const res = await apiPost<VoiceBuildPayload>("/api/voice/stop-build", {});
      applySnapshot(res.snapshot);
    } catch (err) {
      showToast(tr("toast_pack_stop_err", { err: (err as Error).message }));
    }
    return;
  }
  const vid = vs?.voice_id || "browser";
  if (!vid || vid === "browser") {
    showToast(tr("toast_pack_select_voice"));
    return;
  }
  try {
    const res = await apiPost<VoiceBuildPayload>("/api/voice/build-pack", { voice_id: vid, mode: "full" });
    applySnapshot(res.snapshot);
    showToast(tr("toast_pack_started"), 3800);
  } catch (err) {
    showToast(tr("toast_pack_start_err", { err: (err as Error).message }), 4200);
  }
}

export async function triggerAiAnalyze(scope: "items" | "augments" | "both"): Promise<void> {
  try {
    const res = await apiPost<AIAnalyzePayload>("/api/ai/analyze", { scope, force: true });
    applySnapshot(res.snapshot);
    showToast(tr("ai_submitted"));
  } catch (err) {
    showToast((err as Error).message || tr("ai_no_key"), 3500);
    aiModalOpen.value = true;
  }
}

export function previewCurrentCue(): void {
  audioUnlocked.value = true;
  const snap = snapshot.value;
  const ev = snap?.evaluation;
  const cue = ev?.voice_cue || tr("voice_ready_phrase");
  const displayCue = ev?.styled_voice_cue || cue;
  void speakCue({
    text: cue,
    force: true,
    voiceEnabled: true,
    voiceId: snap?.settings?.voice_id || "browser",
    voiceSpeed: snap?.settings?.voice_speed || 1.0,
    liveTtsFallback: Boolean(snap?.settings?.live_tts_fallback),
    lang: uiLang.value,
    voiceParts: ev?.voice_parts ?? { action_text: cue },
  });
  showToast(tr("toast_voice_preview", { cue: displayCue }));
}
