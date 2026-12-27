import { useEffect, useRef, useState } from "preact/hooks";
import { pct } from "../../lib/format";
import { getRarityLabel } from "../../lib/i18n";
import {
  catalog,
  pickAugment,
  pickerMode,
  snapshot,
  tr,
  uiLang,
  updateBackendState,
} from "../../state/store";

export function PickerModal() {
  const mode = pickerMode.value;
  const lang = uiLang.value;
  const [query, setQuery] = useState("");
  const [rarity, setRarity] = useState("all");
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!mode) return;
    setQuery("");
    setRarity(mode.rarity || "all");
    const timer = setTimeout(() => inputRef.current?.focus(), 30);
    return () => clearTimeout(timer);
  }, [mode]);

  if (!mode) return null;

  const isHero = mode.kind === "my_hero" || mode.kind === "ally" || mode.kind === "enemy";
  const q = query.trim().toLowerCase();

  const title =
    mode.kind === "my_hero"
      ? tr("picker_my_hero")
      : mode.kind === "ally"
      ? tr("picker_ally", { n: mode.slotIndex + 2 })
      : mode.kind === "enemy"
      ? tr("picker_enemy", { n: mode.slotIndex + 1 })
      : mode.kind === "picked"
      ? tr("picker_picked")
      : tr("picker_choice_slot", { n: mode.slotIndex + 1 });

  const close = () => {
    pickerMode.value = null;
  };

  const handlePick = async (id: string) => {
    const cur = snapshot.value?.state;
    close();
    if (mode.kind === "my_hero") {
      await updateBackendState({ my_hero_id: id });
    } else if (mode.kind === "ally") {
      const next = [...(cur?.ally_ids || [])];
      if (mode.slotIndex < next.length) next[mode.slotIndex] = id;
      else next.push(id);
      await updateBackendState({ ally_ids: next });
    } else if (mode.kind === "enemy") {
      const next = [...(cur?.enemy_ids || [])];
      if (mode.slotIndex < next.length) next[mode.slotIndex] = id;
      else next.push(id);
      await updateBackendState({ enemy_ids: next });
    } else if (mode.kind === "picked") {
      await pickAugment(id);
    } else if (mode.kind === "choice_slot") {
      const next = [...(cur?.choice_augment_ids || [])];
      const curRolled = [...(snapshot.value?.round_state?.slot_rerolled || [false, false, false])];
      while (next.length < 3 && mode.slotIndex >= next.length) {
        next.push(id);
      }
      next[mode.slotIndex] = id;
      await updateBackendState({ choice_augment_ids: next, slot_rerolled: curRolled });
    }
  };

  const heroItems = isHero
    ? (catalog.value.heroes || []).filter((h) => {
        if (!q) return true;
        return (
          h.name_en.toLowerCase().includes(q) ||
          (h.alias || "").toLowerCase().includes(q) ||
          h.name_cn.includes(q) ||
          (h.keywords || "").toLowerCase().includes(q)
        );
      })
    : [];

  const augItems = !isHero
    ? (catalog.value.augments || [])
        .filter((a) => {
          if (rarity !== "all" && a.rarity !== rarity) return false;
          if (!q) return a.in_current_stats;
          return (
            a.name_en.toLowerCase().includes(q) ||
            a.name_cn.includes(q) ||
            (a.name_my || "").toLowerCase().includes(q) ||
            (a.name_tw || "").toLowerCase().includes(q) ||
            (a.tag_labels || []).some((tl) => tl.includes(q)) ||
            (a.tag_labels_en || []).some((tl) => tl.toLowerCase().includes(q))
          );
        })
        .slice(0, 180)
    : [];

  return (
    <div
      class="modal-backdrop"
      id="pickerModal"
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div class="modal-box">
        <div class="modal-header">
          <h3>{title}</h3>
          <button type="button" class="modal-close" onClick={close}>
            ✕
          </button>
        </div>
        <div class="modal-toolbar">
          <input
            ref={inputRef}
            type="text"
            class="search-input"
            placeholder={tr("picker_placeholder")}
            value={query}
            onInput={(e) => setQuery(e.currentTarget.value)}
            autocomplete="off"
          />
          {!isHero ? (
            <div class="rarity-filters">
              {(["all", "silver", "gold", "prismatic"] as const).map((r) => (
                <button
                  key={r}
                  type="button"
                  class={rarity === r ? "active" : ""}
                  onClick={() => setRarity(r)}
                >
                  {r === "all"
                    ? tr("rarity_all")
                    : r === "silver"
                    ? tr("rarity_silver")
                    : r === "gold"
                    ? tr("rarity_gold")
                    : tr("rarity_prismatic")}
                </button>
              ))}
            </div>
          ) : null}
        </div>
        <div class="picker-grid">
          {isHero
            ? heroItems.map((h) => (
                <button key={h.id} type="button" class="picker-item" onClick={() => void handlePick(h.id)}>
                  <img src={h.icon} alt="" loading="lazy" />
                  <div>
                    <div style={{ fontWeight: 700, fontSize: "13px" }}>
                      {h.name_en} <span class={`dmg-pill dmg-${h.damage_type}`}>{h.damage_type}</span>
                    </div>
                    <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                      {lang === "en" ? `WR ${pct(h.win_rate)}` : `${h.name_cn} · ${pct(h.win_rate)}`}
                    </div>
                  </div>
                </button>
              ))
            : augItems.map((a) => (
                <button key={a.id} type="button" class="picker-item" onClick={() => void handlePick(a.id)}>
                  <img
                    src={a.icon || a.fallback_icon || ""}
                    alt=""
                    loading="lazy"
                    onError={(e) => {
                      e.currentTarget.style.display = "none";
                    }}
                  />
                  <div>
                    <div style={{ fontWeight: 700, fontSize: "13px" }}>
                      {lang === "en" ? a.name_en : a.name_my || a.name_cn}{" "}
                      {lang !== "en" && a.name_my && a.name_my !== a.name_cn ? (
                        <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>
                          {tr("picker_cn_alias", { name: a.name_cn })}
                        </span>
                      ) : null}
                    </div>
                    <div style={{ fontSize: "11.5px", color: "var(--text-muted)" }}>
                      {lang === "en"
                        ? getRarityLabel(lang, a.rarity)
                        : `${a.name_en} · ${getRarityLabel(lang, a.rarity)}`}
                    </div>
                  </div>
                </button>
              ))}
        </div>
      </div>
    </div>
  );
}
