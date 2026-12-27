import { pct } from "../../lib/format";
import { snapshot, tr, uiLang, updateBackendState } from "../../state/store";

export function BenchPanel() {
  const bench = snapshot.value?.bench_ranked || [];
  if (!bench.length) return null;
  const lang = uiLang.value;

  return (
    <section class="bench-panel" id="benchPanel">
      <div class="section-head">
        <h2>{tr("bench_head")}</h2>
      </div>
      <div class="bench-list">
        {bench.map((h, i) => (
          <div
            key={h.id}
            class="hero-slot"
            onClick={() => void updateBackendState({ my_hero_id: h.id })}
          >
            <img class="hero-avatar" src={h.icon} alt={h.name_en} />
            <div class="hero-meta">
              <div class="hero-name-en">
                #{i + 1} {h.name_en} <span class={`dmg-pill dmg-${h.damage_type}`}>{h.damage_type}</span>
              </div>
              <div class="hero-name-cn">
                {lang === "en" ? tr("my_hero_sub", { wr: pct(h.win_rate) }) : `${h.name_cn} · ${tr("my_hero_sub", { wr: pct(h.win_rate) })}`}
                {h.fit_notes?.length ? ` · ${h.fit_notes.join("/")}` : ""}
              </div>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
