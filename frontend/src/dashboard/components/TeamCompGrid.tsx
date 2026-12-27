import type { HeroEntry } from "../../api/types";
import { pct } from "../../lib/format";
import { pickerMode, snapshot, tr, uiLang, updateBackendState } from "../../state/store";

function HeroSlotBody({ hero, isMain = false }: { hero: HeroEntry; isMain?: boolean }) {
  const lang = uiLang.value;
  const roleTxt = hero.is_tank ? tr("role_tank") : hero.is_squishy ? tr("role_squishy") : tr("role_bruiser");
  const sub = isMain ? tr("my_hero_sub", { wr: pct(hero.band_win_rate ?? hero.win_rate) }) : roleTxt;

  return (
    <>
      <img class="hero-avatar" src={hero.icon} alt={hero.name_en} />
      <div class="hero-meta">
        <div class="hero-name-en">
          {hero.name_en}
          <span class={`dmg-pill dmg-${hero.damage_type}`}>{hero.damage_type}</span>
        </div>
        <div class="hero-name-cn">{lang === "en" ? sub : `${hero.name_cn} · ${sub}`}</div>
      </div>
    </>
  );
}

export function TeamCompGrid() {
  const snap = snapshot.value;
  const lang = uiLang.value;
  const ev = snap?.evaluation;
  const myHero = ev?.hero;
  const td = ev?.comp?.team_damage;
  const allies = ev?.comp?.allies || [];
  const enemies = ev?.comp?.enemies || [];
  const picked = ev?.comp?.picked_augments || [];
  const diags = ev?.comp?.diagnostics || [];
  const rs = snap?.round_state;

  const removeTeamSlot = (side: "ally" | "enemy", idx: number) => {
    const cur = snap?.state;
    if (!cur) return;
    if (side === "ally") {
      const next = [...(cur.ally_ids || [])];
      next.splice(idx, 1);
      void updateBackendState({ ally_ids: next });
    } else {
      const next = [...(cur.enemy_ids || [])];
      next.splice(idx, 1);
      void updateBackendState({ enemy_ids: next });
    }
  };

  const removePicked = (augId: string) => {
    const cur = snap?.state?.picked_augment_ids || [];
    void updateBackendState({ picked_augment_ids: cur.filter((x) => x !== augId) });
  };

  return (
    <section class="comp-grid">
      <div class="team-card team-ally">
        <div class="team-header">
          <div>
            <span class="team-badge ally-badge">{tr("ally_badge")}</span>
            <span class="dmg-bar-text">
              {tr("ally_dmg_summary", {
                ad: pct(td?.ad_share || 0, 0),
                ap: pct(td?.ap_share || 0, 0),
                fl: td?.frontline_count || 0,
              })}
            </span>
          </div>
          <button
            type="button"
            class="btn-link"
            title={tr("btn_clear_picked_title")}
            onClick={() => void updateBackendState({ picked_augment_ids: [] })}
          >
            {tr("btn_clear_picked")}
          </button>
        </div>

        <div class="heroes-row">
          <div
            id="myHeroSlot"
            class="hero-slot my-hero-slot"
            title={tr("my_hero_label")}
            onClick={() => {
              pickerMode.value = { kind: "my_hero", slotIndex: 0, rarity: "all" };
            }}
          >
            {myHero ? <HeroSlotBody hero={myHero} isMain /> : null}
          </div>
          <div class="ally-divider" />
          <div class="slots-group">
            {[0, 1, 2, 3].map((i) => {
              const h = allies[i];
              return h ? (
                <div
                  key={`ally-${i}-${h.id}`}
                  class="hero-slot"
                  onClick={() => {
                    pickerMode.value = { kind: "ally", slotIndex: i, rarity: "all" };
                  }}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    removeTeamSlot("ally", i);
                  }}
                >
                  <HeroSlotBody hero={h} />
                </div>
              ) : (
                <div
                  key={`ally-empty-${i}`}
                  class="hero-slot empty-slot"
                  onClick={() => {
                    pickerMode.value = { kind: "ally", slotIndex: i, rarity: "all" };
                  }}
                >
                  {tr("ally_slot_empty", { n: i + 2 })}
                </div>
              );
            })}
          </div>
        </div>

        <div class="picked-tray">
          <span class="tray-label">{tr("picked_label")}</span>
          <div class="picked-chips">
            {picked.length ? (
              picked.map((a) => {
                let tag = "";
                if (rs?.last_auto_picked_id === a.id) {
                  tag = rs.last_auto_pick_method === "cursor" ? tr("picked_tag_cursor") : tr("picked_tag_auto");
                }
                const disp = lang === "en" ? a.name_en : a.name_my || a.name_cn || a.name_en;
                return (
                  <span key={a.id} class="picked-chip">
                    <span>
                      {disp}
                      {tag}
                    </span>
                    <button type="button" onClick={() => removePicked(a.id)}>
                      ✕
                    </button>
                  </span>
                );
              })
            ) : (
              <span class="sub-hint">{tr("picked_empty")}</span>
            )}
          </div>
          <button
            type="button"
            class="btn-mini-add"
            onClick={() => {
              pickerMode.value = { kind: "picked", slotIndex: 0, rarity: "all" };
            }}
          >
            {tr("btn_add_picked")}
          </button>
        </div>
      </div>

      <div class="team-card team-enemy">
        <div class="team-header">
          <div>
            <span class="team-badge enemy-badge">{tr("enemy_badge")}</span>
            <span class="sub-hint">{tr("enemy_hint")}</span>
          </div>
          <button
            type="button"
            class="btn-link"
            onClick={() => void updateBackendState({ enemy_ids: [] })}
          >
            {tr("btn_clear_enemies")}
          </button>
        </div>

        <div class="heroes-row">
          <div class="slots-group">
            {[0, 1, 2, 3, 4].map((i) => {
              const h = enemies[i];
              return h ? (
                <div
                  key={`enemy-${i}-${h.id}`}
                  class="hero-slot"
                  onClick={() => {
                    pickerMode.value = { kind: "enemy", slotIndex: i, rarity: "all" };
                  }}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    removeTeamSlot("enemy", i);
                  }}
                >
                  <HeroSlotBody hero={h} />
                </div>
              ) : (
                <div
                  key={`enemy-empty-${i}`}
                  class="hero-slot empty-slot"
                  onClick={() => {
                    pickerMode.value = { kind: "enemy", slotIndex: i, rarity: "all" };
                  }}
                >
                  {tr("enemy_slot_empty", { n: i + 1 })}
                </div>
              );
            })}
          </div>
        </div>

        <div class="diag-tray">
          {diags.length ? (
            diags.map((d, idx) => (
              <span key={idx} class={`diag-badge diag-${d.tone || "warn"}`} title={d.detail || ""}>
                ⚡ {d.title}
                {lang === "en" ? ": " : "："}
                {d.detail}
              </span>
            ))
          ) : (
            <span class="diag-badge diag-good">{tr("comp_balanced")}</span>
          )}
        </div>
      </div>
    </section>
  );
}
