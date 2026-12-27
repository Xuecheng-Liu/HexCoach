import { useEffect, useState } from "preact/hooks";
import { apiGet } from "../api/client";
import { StateStreamClient } from "../api/stream";
import type {
  AIAugmentAdviceData,
  AIAugmentNote,
  AIItemOverrideData,
  AugmentCard,
  StateSnapshot,
} from "../api/types";
import { pct, signedPct } from "../lib/format";
import { type UiLang, t } from "../lib/i18n";

export type OverlayPreviewMode = "none" | "augments" | "bench" | "items" | "all" | "idle";

function readInitialPreview(): OverlayPreviewMode {
  if (typeof window === "undefined") return "none";
  const raw = new URLSearchParams(window.location.search).get("preview");
  if (raw === "augments" || raw === "bench" || raw === "items" || raw === "all" || raw === "idle") {
    return raw;
  }
  return "none";
}

function readLangOverride(): UiLang | null {
  if (typeof window === "undefined") return null;
  const raw = new URLSearchParams(window.location.search).get("lang");
  return raw === "en" || raw === "zh" ? raw : null;
}

export function OverlayView({
  snap,
  preview,
  langOverride,
  onSelectPreview,
}: {
  snap: StateSnapshot | null;
  preview: OverlayPreviewMode;
  langOverride?: UiLang | null;
  onSelectPreview?: (mode: OverlayPreviewMode) => void;
}) {
  if (!snap) return null;

  const lang: UiLang = langOverride ?? (snap.settings?.ui_lang === "en" ? "en" : "zh");
  const ev = snap.evaluation;
  const cards = ev?.cards || [];
  const bench = snap.bench_ranked || [];
  const ia = snap.item_advice;
  const aiAug = snap.ai_advice?.augment;
  const aiItem = snap.ai_advice?.item;
  const aiAugData = aiAug?.status === "ready" ? (aiAug.data as AIAugmentAdviceData | null) : null;
  const aiItemData = aiItem?.status === "ready" ? (aiItem.data as AIItemOverrideData | null) : null;

  const aiNoteByAug: Record<string, AIAugmentNote> = {};
  for (const n of aiAugData?.card_notes || []) {
    if (n?.augment_id) aiNoteByAug[String(n.augment_id)] = n;
  }

  const showAugments =
    preview === "augments" || preview === "all" || (preview === "none" && Boolean(snap.round_state?.selection_active));
  const showBench =
    preview === "bench" ||
    preview === "all" ||
    (preview === "none" && snap.game_status?.phase === "ChampSelect" && bench.length > 0);
  const showItems =
    preview === "items" ||
    preview === "all" ||
    (preview === "none" && ia?.mode === "live" && Boolean(ia.self_status?.is_dead));

  const boxes = snap.overlay_geometry?.card_boxes || [];
  const canAnchor = preview === "none" && boxes.length === cards.length && cards.length >= 2;

  const renderCardBadge = (c: AugmentCard, anchoredStyle?: Record<string, string>) => {
    const primaryName = lang === "en" ? c.name_en || c.display_name : c.display_name || c.name_my || c.name_cn;
    const aiNote = aiNoteByAug[String(c.id)];
    return (
      <div
        key={`${c.slot_index}-${c.id}`}
        class={`ov-card-badge action-${c.action} ${anchoredStyle ? "ov-card-anchored" : ""}`}
        style={anchoredStyle}
      >
        <div class="ov-card-head">
          <span class={`ov-action-pill pill-${c.action}`}>{c.action_label}</span>
          <span class="ov-tier">{c.tier}</span>
        </div>
        <div class="ov-card-name">
          #{c.slot_number} {primaryName}
        </div>
        <div class="ov-card-metrics">
          <span>
            <strong>{pct(c.final_score)}</strong>
          </span>
          <span>
            #{c.rank_in_rarity}/{c.pool_size}
          </span>
          <span>Top {c.top_percent}%</span>
        </div>
        {(c.reasons || []).length > 0 ? (
          <div class="ov-reasons">
            {c.reasons?.slice(0, 2).map((r, i) => (
              <span key={i} class={`ov-reason-chip ${r.delta >= 0 ? "pos" : "neg"}`}>
                {signedPct(r.delta)} {r.text}
              </span>
            ))}
          </div>
        ) : null}
        {aiNote ? (
          <div class="ov-ai-note">
            🤖 {aiNote.badge || t(lang, "overlay_ai_tag")}: {aiNote.note}
          </div>
        ) : null}
      </div>
    );
  };

  const hasPick = cards.some((c) => c.action === "PICK");
  const hasReroll = cards.some((c) => c.action === "REROLL");
  const summaryIcon = hasPick ? "🟢" : hasReroll ? "🎲" : "🎯";

  const previewModes: Array<[OverlayPreviewMode, string]> = [
    ["augments", t(lang, "overlay_preview_augments")],
    ["bench", t(lang, "overlay_preview_bench")],
    ["items", t(lang, "overlay_preview_items")],
    ["all", t(lang, "overlay_preview_all")],
    ["idle", t(lang, "overlay_preview_idle")],
  ];

  return (
    <div class="ov-root">
      {showAugments && cards.length > 0 ? (
        <>
          <div class="ov-summary-bar" data-testid="overlay-augments">
            <div class="ov-summary-main">
              <span>{summaryIcon}</span>
              <span>{ev?.tactical_summary || ev?.voice_cue || ""}</span>
            </div>
            {aiAugData?.summary ? <div class="ov-ai-summary">🤖 {aiAugData.summary}</div> : null}
          </div>

          {canAnchor ? (
            cards.map((c, idx) => {
              const box = boxes[idx];
              const cx = ((box[0] + box[2]) / 2) * 100;
              const yTop = Math.max(12, box[1] * 100 - 2.2);
              const wPct = Math.max(14, (box[2] - box[0]) * 100 + 2);
              return renderCardBadge(c, {
                left: `${cx}%`,
                top: `${yTop}%`,
                width: `${wPct}%`,
              });
            })
          ) : (
            <div class="ov-cards-strip">{cards.map((c) => renderCardBadge(c))}</div>
          )}
        </>
      ) : null}

      {showBench ? (
        <div class="ov-bench-hud" data-testid="overlay-bench">
          <div class="ov-panel-title">
            <span>🎯 {t(lang, "overlay_bench_title")}</span>
          </div>
          {(bench.length ? bench : ev?.hero ? [ev.hero] : []).slice(0, 3).map((h, i) => (
            <div key={h.id} class="ov-bench-row">
              <img src={h.icon} alt={h.name_en} />
              <div class="ov-bench-meta">
                <div class="ov-bench-name">
                  #{i + 1} {lang === "en" ? h.name_en : `${h.name_cn} (${h.name_en})`}
                </div>
                <div class="ov-bench-sub">
                  WR {pct(h.win_rate ?? h.band_win_rate)}
                  {h.fit_notes?.length ? ` · ${h.fit_notes.join("/")}` : ""}
                </div>
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {showItems && ia ? (
        <div class="ov-shop-hud" data-testid="overlay-items">
          <div class="ov-panel-title">
            <span>⚔️ {t(lang, "overlay_shop_title")}</span>
            {ia.current_gold !== null && ia.current_gold !== undefined ? (
              <span class="ov-gold-pill">💰 {Number(ia.current_gold).toLocaleString()}g</span>
            ) : null}
          </div>

          {aiItemData?.headline ? (
            <div class="ov-ai-box">
              🤖 <strong>{aiItemData.headline}</strong>
              {aiItemData.macro_plan ? <div>{aiItemData.macro_plan}</div> : null}
            </div>
          ) : null}

          {ia.next_primary ? (
            <div class="ov-item-row primary">
              <img src={ia.next_primary.icon || ia.next_primary.fallback_icon || ""} alt="" />
              <div class="ov-item-info">
                <div class="ov-item-name">{ia.next_primary.display_name}</div>
                <div class="ov-item-sub">{(ia.next_primary.reasons || []).slice(0, 2).join(" · ")}</div>
                {ia.next_primary.gold?.gold_hint ? (
                  <div class="ov-item-gold">{ia.next_primary.gold.gold_hint}</div>
                ) : null}
              </div>
            </div>
          ) : null}

          {ia.boots?.item ? (
            <div class="ov-item-row">
              <img src={ia.boots.item.icon || ia.boots.item.fallback_icon || ""} alt="" />
              <div class="ov-item-info">
                <div class="ov-item-name">{ia.boots.item.display_name}</div>
                <div class="ov-item-sub">{ia.boots.reason || ""}</div>
              </div>
            </div>
          ) : null}

          {(ia.situational || []).slice(0, 1).map((alt) => (
            <div key={alt.id} class="ov-item-row">
              <img src={alt.icon || alt.fallback_icon || ""} alt="" />
              <div class="ov-item-info">
                <div class="ov-item-name">{alt.display_name}</div>
                <div class="ov-item-sub">{(alt.reasons || []).slice(0, 2).join(" · ")}</div>
                {alt.gold?.gold_hint ? <div class="ov-item-gold">{alt.gold.gold_hint}</div> : null}
              </div>
            </div>
          ))}
        </div>
      ) : null}

      {preview !== "none" && onSelectPreview ? (
        <div class="ov-preview-bar">
          {previewModes.map(([mode, label]) => (
            <button
              key={mode}
              type="button"
              class={preview === mode ? "active" : ""}
              onClick={() => onSelectPreview(mode)}
            >
              {label}
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

export function OverlayApp() {
  const [snap, setSnap] = useState<StateSnapshot | null>(null);
  const [preview, setPreview] = useState<OverlayPreviewMode>(() => readInitialPreview());
  const langOverride = readLangOverride();

  useEffect(() => {
    if (preview !== "none") {
      document.body.classList.add("ov-preview-bg");
    } else {
      document.body.classList.remove("ov-preview-bg");
    }
  }, [preview]);

  useEffect(() => {
    let version = 0;
    let active = true;

    void apiGet<StateSnapshot>("/api/state")
      .then((initial) => {
        if (!active) return;
        version = initial.version || 0;
        setSnap(initial);
      })
      .catch(() => {
        // SSE will retry
      });

    const stream = new StateStreamClient({
      getVersion: () => version,
      onSnapshot: (next) => {
        if (!active) return;
        version = next.version || version;
        setSnap(next);
      },
      onModeChange: () => {
        // overlay stays unobtrusive regardless of connection state
      },
    });
    stream.start();

    return () => {
      active = false;
      stream.close();
    };
  }, []);

  return (
    <OverlayView
      snap={snap}
      preview={preview}
      langOverride={langOverride}
      onSelectPreview={(mode) => setPreview(mode)}
    />
  );
}
