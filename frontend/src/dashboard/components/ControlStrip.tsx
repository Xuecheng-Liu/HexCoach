import { useEffect, useRef, useState } from "preact/hooks";
import { speakCue, stopCurrentSpeech } from "../../lib/audio";
import { formatVoiceCoverage } from "../../lib/format";
import { getSlotShortName } from "../../lib/i18n";
import {
  applyPreset,
  audioUnlocked,
  buildOrStopVoicePack,
  catalog,
  showToast,
  snapshot,
  tr,
  uiLang,
  updateBackendState,
  voiceEnabled,
} from "../../state/store";
import { VoiceAvatar } from "./Common";

export function ControlStrip() {
  const snap = snapshot.value;
  const lang = uiLang.value;
  const st = snap?.settings;
  const rs = snap?.round_state;
  const vs = snap?.voice_status;
  const monitors = catalog.value.monitors || [];

  const [menuOpen, setMenuOpen] = useState(false);
  const pickerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onDocClick = (e: MouseEvent) => {
      if (pickerRef.current && !pickerRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMenuOpen(false);
    };
    document.addEventListener("click", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("click", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, []);

  const voices = vs?.voices || [];
  const voiceId = vs?.voice_id || "browser";
  const voiceSpeed = Number(vs?.voice_speed || 1.0);
  const activeVoice = voices.find((v) => v.id === voiceId) ||
    voices[0] || {
      id: "browser",
      name: tr("voice_browser"),
      badge: "🌐",
      actions_ready: 0,
      actions_total: 0,
      augments_ready: 0,
      augments_total: 0,
    };

  const job = vs?.build_job;
  const isRunning = Boolean(job?.running);
  let buildLabel = tr("btn_build_pack");
  let buildDisabled = false;
  if (isRunning) {
    const lbl = job?.stage === "loading_model" ? tr("btn_build_loading") : `${job?.completed || 0}/${job?.total || 0}`;
    buildLabel = tr("btn_build_stop", { label: lbl });
  } else {
    buildDisabled = voiceId === "browser" || !vs?.engine_installed;
    if (!vs?.engine_installed) {
      buildLabel = tr("btn_build_no_tts");
    } else if (voiceId === "browser") {
      buildLabel = tr("btn_build_pick_voice");
    } else if (
      activeVoice.augments_total > 0 &&
      activeVoice.augments_ready >= activeVoice.augments_total &&
      activeVoice.actions_ready >= activeVoice.actions_total
    ) {
      buildLabel = tr("btn_build_ready");
    }
  }

  const slotUsed = rs?.slot_rerolled || [];

  const handleToggleSlot = (idx: number) => {
    const next = [...slotUsed];
    if (idx < next.length) {
      next[idx] = !next[idx];
      void updateBackendState({ slot_rerolled: next });
    }
  };

  const handleSelectVoice = async (nextVid: string) => {
    setMenuOpen(false);
    audioUnlocked.value = true;
    const updated = await updateBackendState({ voice_id: nextVid });
    const vObj = (updated?.voice_status?.voices || voices).find((v) => v.id === nextVid);
    const cue = updated?.evaluation?.voice_cue || vObj?.preview_text || tr("voice_ready_phrase");
    void speakCue({
      text: cue,
      force: true,
      voiceEnabled: true,
      voiceId: nextVid,
      voiceSpeed,
      liveTtsFallback: Boolean(st?.live_tts_fallback),
      lang,
      voiceParts: updated?.evaluation?.voice_parts ?? null,
    });
    showToast(tr("toast_voice_switched", { name: vObj ? vObj.name : nextVid }));
  };

  return (
    <section class="control-strip">
      <div class="ctrl-group toggles-group">
        <span class="auto-badge">{tr("auto_badge")}</span>

        <label class="switch-item" title={tr("voice_tts_title")}>
          <input
            type="checkbox"
            checked={voiceEnabled.value}
            onChange={(e) => {
              const checked = e.currentTarget.checked;
              voiceEnabled.value = checked;
              if (checked) {
                const phrase = tr("voice_on_phrase");
                void speakCue({
                  text: phrase,
                  force: true,
                  voiceEnabled: true,
                  voiceId,
                  voiceSpeed,
                  liveTtsFallback: Boolean(st?.live_tts_fallback),
                  lang,
                  voiceParts: { action_text: phrase },
                });
              } else {
                stopCurrentSpeech();
              }
            }}
          />
          <span>{tr("voice_tts")}</span>
        </label>

        <div class="voice-picker" ref={pickerRef}>
          <button
            type="button"
            class="mini-select voice-select voice-picker-btn"
            aria-haspopup="listbox"
            aria-expanded={menuOpen}
            title={tr("sel_voice_title")}
            onClick={(e) => {
              e.stopPropagation();
              setMenuOpen((v) => !v);
            }}
          >
            <span class="voice-avatar-wrap">
              <VoiceAvatar voice={activeVoice} className="voice-avatar-sm" />
            </span>
            <span class="voice-picker-label">
              {activeVoice.id === "browser" ? tr("voice_browser") : activeVoice.name}
              {formatVoiceCoverage(lang, activeVoice)}
            </span>
            <span class="voice-picker-caret">▾</span>
          </button>

          {menuOpen ? (
            <div class="voice-picker-menu" role="listbox">
              {voices.map((v) => {
                const isAct = v.id === voiceId;
                const displayName = v.id === "browser" ? tr("voice_browser") : v.name;
                const covLine =
                  v.id === "browser"
                    ? tr("voice_browser_sub")
                    : formatVoiceCoverage(lang, v).replace(/^\s*\(|\)\s*$/g, "");
                return (
                  <button
                    key={v.id}
                    type="button"
                    class={`voice-option ${isAct ? "active" : ""}`}
                    role="option"
                    aria-selected={isAct}
                    onClick={() => void handleSelectVoice(v.id)}
                  >
                    <VoiceAvatar voice={v} className="voice-avatar-md" />
                    <span class="voice-opt-meta">
                      <span class="voice-opt-name">{displayName}</span>
                      {covLine ? <span class="voice-opt-cov">{covLine}</span> : null}
                    </span>
                  </button>
                );
              })}
            </div>
          ) : null}
        </div>

        <select
          class="mini-select"
          title={tr("sel_speed_title")}
          value={[0.85, 0.95, 1, 1.1].includes(voiceSpeed) ? String(voiceSpeed) : "1"}
          onChange={async (e) => {
            const spd = Number(e.currentTarget.value) || 1.0;
            audioUnlocked.value = true;
            await updateBackendState({ voice_speed: spd });
            const ev = snapshot.value?.evaluation;
            const cue = ev?.voice_cue || tr("voice_ready_phrase");
            void speakCue({
              text: cue,
              force: true,
              voiceEnabled: true,
              voiceId,
              voiceSpeed: spd,
              liveTtsFallback: Boolean(st?.live_tts_fallback),
              lang,
              voiceParts: ev?.voice_parts ?? { action_text: cue },
            });
            showToast(tr("toast_voice_speed", { spd }));
          }}
        >
          <option value="0.85">{tr("speed_085")}</option>
          <option value="0.95">{tr("speed_095")}</option>
          <option value="1">{tr("speed_100")}</option>
          <option value="1.1">{tr("speed_110")}</option>
        </select>

        <button
          type="button"
          class={`btn-chip ${isRunning ? "building" : ""}`}
          disabled={buildDisabled}
          title={tr("btn_build_pack_title")}
          onClick={() => void buildOrStopVoicePack()}
        >
          {buildLabel}
        </button>

        <label class="switch-item" title={tr("live_tts_title")}>
          <input
            type="checkbox"
            checked={Boolean(vs?.live_tts_fallback)}
            disabled={!vs?.engine_installed || voiceId === "browser"}
            onChange={(e) => void updateBackendState({ live_tts_fallback: e.currentTarget.checked })}
          />
          <span>{tr("live_tts")}</span>
        </label>

        <label class="switch-item" title={tr("auto_sync_title")}>
          <input
            type="checkbox"
            checked={Boolean(st?.auto_sync_game)}
            onChange={(e) => void updateBackendState({ auto_sync_game: e.currentTarget.checked })}
          />
          <span>{tr("auto_sync")}</span>
        </label>

        <label class="switch-item" title={tr("auto_ocr_title")}>
          <input
            type="checkbox"
            checked={Boolean(st?.auto_ocr)}
            onChange={(e) => void updateBackendState({ auto_ocr: e.currentTarget.checked })}
          />
          <span>{tr("auto_ocr")}</span>
        </label>

        <label class="switch-item" title={tr("auto_record_title")}>
          <input
            type="checkbox"
            checked={Boolean(st?.auto_record_pick)}
            onChange={(e) => void updateBackendState({ auto_record_pick: e.currentTarget.checked })}
          />
          <span>{tr("auto_record")}</span>
        </label>

        <label class="switch-item" title={tr("monitor_fb_title")}>
          <input
            type="checkbox"
            checked={Boolean(st?.scan_monitor_fallback)}
            onChange={(e) => void updateBackendState({ scan_monitor_fallback: e.currentTarget.checked })}
          />
          <span>{tr("monitor_fb")}</span>
        </label>

        <select
          class="mini-select"
          value={String(st?.monitor_index || 1)}
          onChange={(e) => void updateBackendState({ monitor_index: Number(e.currentTarget.value) })}
        >
          {monitors.map((m) => (
            <option key={m.index} value={String(m.index)}>
              {m.label}
            </option>
          ))}
        </select>
      </div>

      <div class="ctrl-group">
        <span class="ctrl-label">{tr("round_slots", { n: rs?.round_number || 1 })}</span>
        <div class="segmented" title={tr("slot_btns_title")}>
          {slotUsed.map((used, idx) => (
            <button
              key={idx}
              type="button"
              class={used ? "" : "active"}
              onClick={() => handleToggleSlot(idx)}
            >
              {getSlotShortName(lang, idx)}: {used ? tr("slot_used_short") : tr("slot_roll_short")}
            </button>
          ))}
        </div>
        <button
          type="button"
          class="btn-chip"
          title={tr("btn_reset_slots_title")}
          onClick={() => {
            const n = (snap?.state?.choice_augment_ids || []).length || 3;
            void updateBackendState({ slot_rerolled: Array(n).fill(false) as boolean[] });
          }}
        >
          {tr("btn_reset_slots")}
        </button>
      </div>

      <div class="ctrl-group">
        <span class="ctrl-label">{tr("band_label")}</span>
        <div class="segmented">
          {(["all", "high", "mid"] as const).map((band) => (
            <button
              key={band}
              type="button"
              class={st?.band === band ? "active" : ""}
              onClick={() => void updateBackendState({ band })}
            >
              {band === "all" ? tr("band_all") : band === "high" ? tr("band_high") : tr("band_mid")}
            </button>
          ))}
        </div>
      </div>

      <div class="ctrl-group presets-group">
        <span class="ctrl-label">{tr("presets_label")}</span>
        <button
          type="button"
          class="btn-chip"
          onClick={() => void applyPreset("jinx_vs_tanks", tr("preset_jinx"))}
        >
          {tr("preset_jinx")}
        </button>
        <button
          type="button"
          class="btn-chip"
          onClick={() => void applyPreset("katarina_vs_cc", tr("preset_kat"))}
        >
          {tr("preset_kat")}
        </button>
        <button
          type="button"
          class="btn-chip"
          onClick={() => void applyPreset("bad_roll_salvage", tr("preset_bad"))}
        >
          {tr("preset_bad")}
        </button>
      </div>
    </section>
  );
}
