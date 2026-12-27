import type { VoiceInfo } from "../api/types";
import type { UiLang } from "./i18n";

export function pct(val: number | undefined | null, digits = 1): string {
  return `${(Number(val ?? 0) * 100).toFixed(digits)}%`;
}

export function signedPct(val: number | undefined | null, digits = 1): string {
  const n = Number(val ?? 0) * 100;
  return `${n >= 0 ? "+" : ""}${n.toFixed(digits)}%`;
}

export function formatUsd(val: number | undefined | null): string {
  const n = Number(val ?? 0);
  return n < 0.01 ? n.toFixed(4) : n.toFixed(3);
}

export function formatSnapshotDate(lang: UiLang, isoStr: string | undefined | null): string {
  if (!isoStr) return "";
  const m = String(isoStr).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return "";
  return lang === "en" ? ` · ${m[2]}-${m[3]} snapshot` : ` · ${m[2]}-${m[3]} 快照`;
}

export function formatRelativeTime(lang: UiLang, epochSec: number | undefined | null): string {
  const ts = Number(epochSec ?? 0);
  if (!ts || ts <= 0) return lang === "en" ? "auto on start" : "启动后自动巡检";
  const diff = Math.max(0, Date.now() / 1000 - ts);
  if (lang === "en") {
    if (diff < 60) return "just now";
    if (diff < 3600) return `${Math.floor(diff / 60)}m ago`;
    if (diff < 86400) return `${Math.floor(diff / 3600)}h ago`;
    return `${Math.floor(diff / 86400)}d ago`;
  }
  if (diff < 60) return "刚刚";
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  return `${Math.floor(diff / 86400)} 天前`;
}

export function formatVoiceCoverage(lang: UiLang, v: VoiceInfo | undefined): string {
  if (!v || v.id === "browser") return "";
  if (!v.ready) {
    return lang === "en" ? " (not built)" : " (未生成)";
  }
  return lang === "en"
    ? ` (${v.actions_ready}+${v.augments_ready})`
    : ` (${v.actions_ready}词+${v.augments_ready}卡)`;
}
