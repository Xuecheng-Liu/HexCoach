import { useEffect, useState } from "preact/hooks";
import type { AIAugmentAdviceData, AIAugmentNote, AugmentCard } from "../../api/types";
import { pct, signedPct } from "../../lib/format";
import { getRarityLabel, type UiLang, t } from "../../lib/i18n";
import {
  flashCardsTick,
  pickAugment,
  pickerMode,
  snapshot,
  tr,
  triggerAiAnalyze,
  uiLang,
} from "../../state/store";

export function AugmentArena({
  cardsOverride,
  aiNoteMapOverride,
  langOverride,
}: {
  cardsOverride?: AugmentCard[];
  aiNoteMapOverride?: Record<string, AIAugmentNote>;
  langOverride?: UiLang;
} = {}) {
  const snap = snapshot.value;
  const lang = langOverride ?? uiLang.value;
  const rs = snap?.round_state;
  const ai = snap?.ai_advice;
  const cards = cardsOverride ?? snap?.evaluation?.cards ?? [];

  const [flashing, setFlashing] = useState(false);
  const tick = flashCardsTick.value;

  useEffect(() => {
    if (tick === 0) return;
    setFlashing(true);
    const id = setTimeout(() => setFlashing(false), 1150);
    return () => clearTimeout(id);
  }, [tick]);

  const aiNoteByAug: Record<string, AIAugmentNote> = aiNoteMapOverride ?? {};
  if (!aiNoteMapOverride && ai?.augment?.status === "ready" && ai.augment.data) {
    const data = ai.augment.data as AIAugmentAdviceData;
    for (const n of data.card_notes || []) {
      if (n?.augment_id) aiNoteByAug[String(n.augment_id)] = n;
    }
  }

  return (
    <>
      <div class="aug-arena-head">
        <div class="aug-arena-title">
          <h2>{t(lang, "aug_arena_head")}</h2>
          <span class={`live-sel-pill ${rs?.selection_active ? "active-now" : ""}`}>
            {rs?.selection_active
              ? t(lang, "sel_picking", { n: rs.round_number || 1 })
              : t(lang, "sel_idle")}
          </span>
        </div>
        <div class="aug-arena-actions">
          {ai?.ready ? (
            <button
              type="button"
              class="btn-chip"
              title={t(lang, "btn_ai_aug_title")}
              onClick={() => void triggerAiAnalyze("augments")}
            >
              {t(lang, "btn_ai_aug")}
            </button>
          ) : null}
          <button
            type="button"
            class="btn-chip"
            onClick={() => {
              pickerMode.value = { kind: "choice_slot", slotIndex: 0, rarity: "all" };
            }}
          >
            {t(lang, "btn_edit_choices")}
          </button>
        </div>
      </div>

      <main class={`cards-arena ${flashing ? "flash-alert" : ""}`} id="cardsArena">
        {!cards.length ? (
          <div class="ref-card" style={{ textAlign: "center", padding: "28px" }}>
            <p style={{ color: "var(--text-muted)", marginBottom: "10px" }}>{t(lang, "wait_aug_msg")}</p>
            <button
              type="button"
              class="btn btn-cyan"
              onClick={() => {
                pickerMode.value = { kind: "choice_slot", slotIndex: 0, rarity: "all" };
              }}
            >
              {t(lang, "btn_pick_aug_manual")}
            </button>
          </div>
        ) : (
          cards.map((c) => {
            const tierCls = c.tier === "S+" ? "tier-Splus" : `tier-${c.tier}`;
            const modClass = c.modifier > 0.001 ? "pos-text" : c.modifier < -0.001 ? "neg-text" : "";
            const slotStateBadge = c.slot_rerolled ? t(lang, "slot_used") : t(lang, "slot_avail");
            const aiNote = aiNoteByAug[String(c.id)];
            const iconSrc = c.icon || c.fallback_icon || "";
            const fbSrc = c.fallback_icon || "";
            const primaryName =
              lang === "en" ? c.name_en || c.display_name : c.display_name || c.name_my || c.name_cn;
            const secondaryName =
              lang === "en"
                ? getRarityLabel(lang, c.rarity)
                : `${c.sub_name || c.name_en} · ${getRarityLabel(lang, c.rarity)}`;
            const descText =
              lang === "en"
                ? c.desc_en || c.desc_cn || t(lang, "no_desc")
                : c.desc_cn || c.desc_en || t(lang, "no_desc");

            return (
              <article key={`${c.slot_index}-${c.id}`} class={`aug-card action-${c.action} rarity-${c.rarity}`}>
                <div class="card-top-bar">
                  <span class="slot-tag">
                    #{c.slot_number} {c.slot_label} · {slotStateBadge}
                  </span>
                  <span class={`action-pill pill-${c.action}`}>{c.action_label}</span>
                </div>

                <div class="card-title-row">
                  <div class="aug-icon-wrap">
                    {iconSrc ? (
                      <img
                        class="aug-icon"
                        src={iconSrc}
                        alt=""
                        onError={(e) => {
                          const img = e.currentTarget;
                          if (fbSrc && img.src !== fbSrc) {
                            img.src = fbSrc;
                          } else {
                            img.style.display = "none";
                          }
                        }}
                      />
                    ) : (
                      <span>◆</span>
                    )}
                  </div>
                  <div class="aug-names">
                    <div class="aug-name-en">{primaryName}</div>
                    <div class="aug-name-cn">
                      {secondaryName}{" "}
                      {c.low_sample ? (
                        <span class="warn-text" style={{ fontSize: "11px" }}>
                          {t(lang, "low_sample")}
                        </span>
                      ) : null}
                    </div>
                  </div>
                  <div class={`tier-badge ${tierCls}`}>{c.tier}</div>
                </div>

                <div class="metrics-grid">
                  <div class="metric-cell">
                    <span class="metric-label">{t(lang, "wr_total")}</span>
                    <span class="metric-val">{pct(c.final_score)}</span>
                    <span class="metric-sub">
                      {t(lang, "wr_base")} {pct(c.base_score)}{" "}
                      <span class={modClass}>{c.modifier ? signedPct(c.modifier) : ""}</span>
                    </span>
                  </div>

                  <div class="metric-cell">
                    <span class="metric-label">{t(lang, "rank_in_tier")}</span>
                    <span class="metric-val">
                      #{c.rank_in_rarity}{" "}
                      <span style={{ fontSize: "12px", fontWeight: 500, color: "var(--text-muted)" }}>
                        / {c.pool_size}
                      </span>
                    </span>
                    <span class="metric-sub">
                      {t(lang, "top_pct_fmt", { p: c.top_percent, g: (c.games || 0).toLocaleString() })}
                    </span>
                  </div>

                  <div class="metric-cell">
                    <span class="metric-label">{t(lang, "beat_best_prob")}</span>
                    <span class={`metric-val ${(c.prob_beat_best || 0) >= 0.12 ? "warn-text" : "pos-text"}`}>
                      {pct(c.prob_beat_best || 0, 0)}
                    </span>
                    <span class="metric-sub">
                      {t(lang, "upgrade_prob_fmt", { p: pct(c.prob_upgrade, 0) })}
                    </span>
                  </div>
                </div>

                {(c.reasons || []).length > 0 ? (
                  <div class="reasons-list">
                    {c.reasons?.map((r, i) => (
                      <span key={i} class={`reason-pill ${r.delta >= 0 ? "reason-pos" : "reason-neg"}`}>
                        {signedPct(r.delta)} {r.text}
                      </span>
                    ))}
                  </div>
                ) : null}

                {aiNote ? (
                  <div class={`ai-aug-note ai-tone-${aiNote.tone || "warn"}`}>
                    <span class="ai-aug-badge">🤖 {aiNote.badge || "AI"}</span>
                    <span>{aiNote.note || ""}</span>
                  </div>
                ) : null}

                <div class="aug-desc">
                  <div>{descText}</div>
                  {(c.tag_labels || []).length > 0 ? (
                    <div class="tag-row">
                      {c.tag_labels?.map((tl) => (
                        <span key={tl} class="mini-tag">
                          {tl}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </div>

                <div class="card-footer">
                  <button type="button" class="btn btn-cyan btn-sm" onClick={() => void pickAugment(c.id)}>
                    {tr("btn_mark_picked")}
                  </button>
                  <button
                    type="button"
                    class="btn btn-sm"
                    onClick={() => {
                      pickerMode.value = { kind: "choice_slot", slotIndex: c.slot_index, rarity: "all" };
                    }}
                  >
                    {t(lang, "btn_sim_swap")}
                  </button>
                </div>
              </article>
            );
          })
        )}
      </main>
    </>
  );
}
