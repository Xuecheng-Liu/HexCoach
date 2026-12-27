import type { VoiceParts } from "../api/types";
import type { UiLang } from "./i18n";

let audioCtx: AudioContext | null = null;
let currentAudio: HTMLAudioElement | null = null;
let currentAudioUrl: string | null = null;
let audioAbort: AbortController | null = null;

export function playChime(): void {
  try {
    const AudioCtor = window.AudioContext || (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtor) return;
    if (!audioCtx) audioCtx = new AudioCtor();
    if (audioCtx.state === "suspended") void audioCtx.resume();

    const now = audioCtx.currentTime;
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(587.33, now); // D5
    osc.frequency.setValueAtTime(880.0, now + 0.08); // A5
    gain.gain.setValueAtTime(0.08, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.28);
    osc.connect(gain);
    gain.connect(audioCtx.destination);
    osc.start(now);
    osc.stop(now + 0.3);
  } catch {
    // ignore autoplay restriction before user gesture
  }
}

export function stopCurrentSpeech(): void {
  if (audioAbort) {
    try {
      audioAbort.abort();
    } catch {
      // ignore
    }
    audioAbort = null;
  }
  if (currentAudio) {
    try {
      currentAudio.pause();
      currentAudio.currentTime = 0;
    } catch {
      // ignore
    }
    currentAudio = null;
  }
  if (currentAudioUrl) {
    try {
      URL.revokeObjectURL(currentAudioUrl);
    } catch {
      // ignore
    }
    currentAudioUrl = null;
  }
  try {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  } catch {
    // ignore
  }
}

export function speakBrowserFallback(text: string, lang: UiLang, voiceSpeed: number): void {
  try {
    if (!("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const wantEn = lang === "en";
    utter.lang = wantEn ? "en-US" : "zh-CN";
    utter.rate = Math.min(1.5, Math.max(0.7, (voiceSpeed || 1.0) * 1.05));
    utter.pitch = 1.02;
    const voices = window.speechSynthesis.getVoices() || [];
    const targetVoice = voices.find((v) => v.lang?.toLowerCase().startsWith(wantEn ? "en" : "zh"));
    if (targetVoice) utter.voice = targetVoice;
    window.speechSynthesis.speak(utter);
  } catch {
    // ignore browser TTS errors
  }
}

export interface SpeakCueOptions {
  text: string;
  force?: boolean;
  voiceEnabled: boolean;
  voiceId: string;
  voiceSpeed: number;
  liveTtsFallback: boolean;
  lang: UiLang;
  voiceParts?: VoiceParts | null;
}

export async function speakCue(opts: SpeakCueOptions): Promise<void> {
  if (!opts.text) return;
  if (!opts.force && !opts.voiceEnabled) return;
  stopCurrentSpeech();
  playChime();

  const vid = opts.voiceId || "browser";
  if (vid === "browser" || (opts.lang === "en" && !opts.force)) {
    speakBrowserFallback(opts.text, opts.lang, opts.voiceSpeed);
    return;
  }

  const params = new URLSearchParams({ voice_id: vid, text: opts.text });
  if (opts.voiceParts) {
    if (opts.voiceParts.action_text) params.set("action_text", opts.voiceParts.action_text);
    if (opts.voiceParts.augment_id) params.set("augment_id", opts.voiceParts.augment_id);
    if (opts.voiceParts.augment_name) params.set("augment_name", opts.voiceParts.augment_name);
  }
  if (opts.liveTtsFallback) {
    params.set("allow_live", "true");
  }

  const ac = new AbortController();
  audioAbort = ac;
  try {
    const resp = await fetch(`/api/voice/audio?${params.toString()}`, { signal: ac.signal });
    if (ac.signal.aborted) return;
    if (resp.status === 200) {
      const blob = await resp.blob();
      if (ac.signal.aborted || !blob.size) return;
      const objUrl = URL.createObjectURL(blob);
      currentAudioUrl = objUrl;
      const audio = new Audio(objUrl);
      audio.playbackRate = opts.voiceSpeed || 1.0;
      (audio as HTMLAudioElement & { preservesPitch?: boolean }).preservesPitch = true;
      currentAudio = audio;
      audio.onended = () => {
        if (currentAudioUrl === objUrl) {
          URL.revokeObjectURL(objUrl);
          currentAudioUrl = null;
          currentAudio = null;
        }
      };
      await audio.play();
      return;
    }
  } catch (err) {
    if (err && (err as { name?: string }).name === "AbortError") return;
  }
  speakBrowserFallback(opts.text, opts.lang, opts.voiceSpeed);
}
