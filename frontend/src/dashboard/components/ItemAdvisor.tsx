import { useEffect, useState } from "preact/hooks";
import type { AIItemOverrideData, CoreBuildRoute } from "../../api/types";
import { pct } from "../../lib/format";
import { flashItemTick, snapshot, tr, triggerAiAnalyze, uiLang } from "../../state/store";
import { ItemIcon } from "./Common";

function CoreBuildsList({ builds }: { builds: CoreBuildRoute[] }) {
  if (!builds.length) {
    return <div class="sub-hint">{tr("no_builds")}</div>;
  }
  return (
    <div class="builds-list">
      {builds.map((b, idx) => (
        <div key={idx} class={`build-row ${b.is_locked ? "locked-route" : ""}`}>
          <div class="build-items">
            {(b.items || []).map((it, i) => (
              <>
                {i > 0 ? (
                  <span key={`arr-${i}`} style={{ color: "var(--text-muted)" }}>
                    →
                  </span>
                ) : null}
                <ItemIcon key={`it-${i}-${it.id}`} item={it} className="item-icon-sm" />
              </>
            ))}
            {b.is_locked ? <span class="rec-tag tag-locked">{tr("item_locked")}</span> : null}
          </div>
          <div style={{ textAlign: "right" }}>
            <div style={{ fontWeight: 800, color: "#34d399", fontSize: "13px" }}>
              {pct(b.win_rate)} {tr("item_wr_suffix")}
            </div>
            <div style={{ fontSize: "11px", color: "var(--text-muted)" }}>
              {b.style_label || ""} · {tr("item_pick_prefix")} {pct(b.pick_rate)}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

export function ItemAdvisor() {
  const snap = snapshot.value;
  const lang = uiLang.value;
  const hero = snap?.evaluation?.hero;
  const ia = snap?.item_advice;
  const aiItem = snap?.ai_advice?.item;
  const fallbackBuilds = snap?.evaluation?.core_builds || [];

  const [flashing, setFlashing] = useState(false);
  const tick = flashItemTick.value;
  useEffect(() => {
    if (tick === 0) return;
    setFlashing(true);
    const id = setTimeout(() => setFlashing(false), 1450);
    return () => clearTimeout(id);
  }, [tick]);

  const bandLabel =
    hero?.band_used === "high"
      ? tr("band_high_short")
      : hero?.band_used === "mid"
      ? tr("band_mid_short")
      : tr("band_all_short");
  const heroHint = hero
    ? lang === "en"
      ? `${hero.name_en} · ${bandLabel}`
      : `${hero.name_en} (${hero.name_cn}) · ${bandLabel}`
    : "";

  const isLive = ia?.mode === "live";
  const tp = ia?.threat_profile;
  const aiData = aiItem?.status === "ready" ? (aiItem.data as AIItemOverrideData | null) : null;
  const aiRecId = aiData?.recommended_item_id ? String(aiData.recommended_item_id) : "";

  return (
    <aside class="cockpit-right">
      <div class={`ref-card builds-card ${flashing ? "buy-alert-flash" : ""}`} id="itemAdvisorCard">
        <div class="section-head advisor-head">
          <div class="advisor-title-group">
            <h2>{tr("item_advisor_head")}</h2>
            <span class={isLive ? "advisor-mode-pill live" : "advisor-mode-pill"}>
              {isLive ? tr("item_mode_live") : tr("item_mode_offline")}
            </span>
            {ia?.locked_style ? (
              <span class="advisor-style-pill">
                {tr("style_prefix")} {ia.locked_style}
              </span>
            ) : null}
          </div>
          <div class="advisor-head-actions">
            <button
              type="button"
              class="btn-chip"
              title={tr("btn_ai_items_title")}
              onClick={() => void triggerAiAnalyze("items")}
            >
              {tr("btn_ai_items")}
            </button>
            <span class="sub-hint">{heroHint}</span>
          </div>
        </div>

        {ia ? (
          <>
            <div class="diag-tray item-diags">
              <span class="diag-badge threat-chip">
                AD {pct(tp?.enemy_ad_share ?? 0.5, 0)} / AP {pct(tp?.enemy_ap_share ?? 0.5, 0)}
              </span>
              {(ia.diagnostics || []).map((d, idx) => (
                <span key={idx} class={`diag-badge diag-${d.tone || "warn"}`} title={d.detail || ""}>
                  {d.title}
                </span>
              ))}
            </div>

            {aiItem?.status === "loading" ? (
              <div class="ai-callout loading">{tr("ai_review_loading", { m: aiItem.model || "" })}</div>
            ) : aiData ? (
              <div class="ai-callout ready">
                <div class="ai-callout-head">
                  <span>
                    🤖 <strong>{aiData.headline || tr("ai_review_title")}</strong>{" "}
                    {aiData.override_statistical && aiData.recommended_item_id ? (
                      aiData.recommended_item?.display_name ? (
                        <span class="ai-override-chip">
                          <ItemIcon item={aiData.recommended_item} className="item-icon-xs" />
                          <span>
                            {tr("ai_override_pick")} {aiData.recommended_item.display_name}
                          </span>
                          {aiData.recommended_item.gold_hint ? (
                            <span
                              class={`ai-override-gold ${aiData.recommended_item.affordable_now ? "" : "need"}`}
                            >
                              {aiData.recommended_item.gold_hint}
                            </span>
                          ) : null}
                        </span>
                      ) : (
                        <span class="ai-override-pill">
                          {tr("ai_override_fmt", { id: aiData.recommended_item_id })}
                        </span>
                      )
                    ) : null}
                  </span>
                  <span class="ai-meta">
                    {aiItem?.model || ""} · {aiItem?.latency_ms || 0}ms
                  </span>
                </div>
                <div class="ai-callout-text">{aiData.reasoning || ""}</div>
                {aiData.macro_plan ? (
                  <div class="ai-callout-macro">
                    {tr("ai_review_macro")}
                    {aiData.macro_plan}
                  </div>
                ) : null}
              </div>
            ) : aiItem?.status === "error" && aiItem.error ? (
              <div class="ai-callout error">
                {tr("ai_review_err")}
                {aiItem.error}
              </div>
            ) : null}

            {isLive || (ia.current_gold !== null && ia.current_gold !== undefined) ? (
              <div class="inventory-bar">
                <div class="inv-items">
                  {(ia.inventory || []).length ? (
                    ia.inventory?.map((it, i) => (
                      <ItemIcon key={`${it.id}-${i}`} item={it} className="item-icon-sm" />
                    ))
                  ) : (
                    <span class="sub-hint">{tr("no_items_yet")}</span>
                  )}
                </div>
                <div class="inv-gold">
                  {ia.current_gold !== null && ia.current_gold !== undefined
                    ? `💰 ${Number(ia.current_gold).toLocaleString()}g`
                    : ""}
                  {ia.self_status?.is_dead ? (
                    <span class="sub-hint">
                      {tr("dead_timer", { s: Math.ceil(ia.self_status.respawn_timer || 0) })}
                    </span>
                  ) : null}
                </div>
              </div>
            ) : null}

            <div class="item-rec-body">
              {ia.boots?.item ? (
                <div class="item-rec-row boots-row">
                  <ItemIcon item={ia.boots.item} />
                  <div class="item-rec-info">
                    <div class="item-rec-title">
                      <span class="rec-tag tag-boots">{ia.boots.owned ? tr("boot_owned") : tr("boot_rec")}</span>
                      <strong>{ia.boots.item.display_name}</strong>
                      {ia.boots.item.price_total ? (
                        <span class="item-price">{ia.boots.item.price_total}g</span>
                      ) : null}
                    </div>
                    <div class="item-rec-sub">{ia.boots.reason || ""}</div>
                  </div>
                </div>
              ) : null}

              {ia.next_primary ? (
                <div class={`item-rec-row primary-row ${ia.next_primary.is_destiny ? "destiny-glow" : ""}`}>
                  <ItemIcon item={ia.next_primary} />
                  <div class="item-rec-info">
                    <div class="item-rec-title">
                      <span class="rec-tag tag-primary">{tr("item_next_primary")}</span>
                      <strong>{ia.next_primary.display_name}</strong>
                      {ia.next_primary.is_destiny ? (
                        <span class="rec-tag tag-destiny">
                          {tr("item_destiny")} +{((ia.next_primary.destiny_lift || 0) * 100).toFixed(1)}%
                        </span>
                      ) : null}
                      {aiRecId && aiRecId === String(ia.next_primary.id) ? (
                        <span class="rec-tag tag-ai">{tr("item_ai_agree")}</span>
                      ) : null}
                      {ia.next_primary.win_rate ? (
                        <span class="pos-text" style={{ fontSize: "11.5px", fontWeight: 700 }}>
                          {pct(ia.next_primary.win_rate)}
                        </span>
                      ) : null}
                    </div>
                    <div class="item-rec-sub">{(ia.next_primary.reasons || []).join(" · ")}</div>
                    {ia.next_primary.gold?.gold_hint ? (
                      <div class={`item-gold-hint ${ia.next_primary.gold.affordable_now ? "pos-text" : ""}`}>
                        {ia.next_primary.gold.gold_hint}
                      </div>
                    ) : null}
                  </div>
                </div>
              ) : null}

              {(ia.situational || []).map((alt) => (
                <div key={alt.id} class={`item-rec-row alt-row ${alt.is_destiny ? "destiny-glow" : ""}`}>
                  <ItemIcon item={alt} />
                  <div class="item-rec-info">
                    <div class="item-rec-title">
                      <span class="rec-tag tag-alt">{tr("item_alt")}</span>
                      <strong>{alt.display_name}</strong>
                      {alt.is_destiny ? <span class="rec-tag tag-destiny">{tr("item_destiny")}</span> : null}
                      {aiRecId && aiRecId === String(alt.id) ? (
                        <span class="rec-tag tag-ai">{tr("item_ai_pick")}</span>
                      ) : null}
                      {alt.win_rate ? (
                        <span style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                          {pct(alt.win_rate)}
                        </span>
                      ) : null}
                    </div>
                    <div class="item-rec-sub">{(alt.reasons || []).join(" · ")}</div>
                    {alt.gold?.gold_hint ? <div class="item-gold-hint">{alt.gold.gold_hint}</div> : null}
                  </div>
                </div>
              ))}
            </div>
          </>
        ) : null}

        <div class="core-routes-section">
          <div class="core-routes-label">{tr("core_routes_label")}</div>
          <CoreBuildsList builds={ia?.core_routes || fallbackBuilds} />
        </div>
      </div>
    </aside>
  );
}
