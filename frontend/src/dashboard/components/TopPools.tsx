import { pct } from "../../lib/format";
import { snapshot, tr, uiLang } from "../../state/store";

export function TopPools() {
  const pools = snapshot.value?.evaluation?.top_augments_by_rarity || {};
  const lang = uiLang.value;
  const order: Array<[string, string, string]> = [
    ["prismatic", tr("pool_pris"), "var(--rarity-prismatic)"],
    ["gold", tr("pool_gold"), "var(--rarity-gold)"],
    ["silver", tr("pool_silv"), "var(--rarity-silver)"],
  ];

  return (
    <section class="ref-card pools-section">
      <div class="section-head">
        <h2>{tr("pools_head")}</h2>
        <span class="sub-hint">{tr("pools_hint")}</span>
      </div>
      <div class="pool-columns">
        {order.map(([key, label, color]) => {
          const list = pools[key] || [];
          return (
            <div key={key} class="pool-col">
              <h4 style={{ color }}>{label}</h4>
              {list.map((x, idx) => {
                const name = lang === "en" ? x.name_en : x.display_name || x.name_cn;
                const alt = x.name_cn !== x.display_name ? x.name_cn : x.name_en;
                return (
                  <div key={x.id} class="pool-row">
                    <span>
                      <strong>#{idx + 1}</strong> {name}{" "}
                      {lang === "en" ? null : (
                        <span style={{ color: "var(--text-muted)" }}>({alt})</span>
                      )}
                    </span>
                    <span class={x.modifier > 0 ? "pos-text" : ""} style={{ fontWeight: 700 }}>
                      {pct(x.final_score)}
                    </span>
                  </div>
                );
              })}
            </div>
          );
        })}
      </div>
    </section>
  );
}
