import { render } from "preact";
import { beforeEach, describe, expect, it } from "vitest";
import type { AugmentCard, StateSnapshot } from "../api/types";
import { AugmentArena } from "../dashboard/components/AugmentArena";
import { OverlayView } from "../overlay/OverlayApp";

function makeCard(slotIdx: number, id: string, name: string, action: string, tier: string): AugmentCard {
  return {
    id,
    slot_index: slotIdx,
    slot_number: slotIdx + 1,
    slot_label: ["LEFT", "MID", "RIGHT"][slotIdx] || `#${slotIdx + 1}`,
    slot_rerolled: false,
    action,
    action_label: action,
    tier,
    rarity: "gold",
    name_en: name,
    name_cn: name,
    display_name: name,
    final_score: 0.56,
    base_score: 0.53,
    modifier: 0.03,
    rank_in_rarity: 3,
    pool_size: 40,
    top_percent: 8,
    games: 12000,
    prob_beat_best: 0.04,
    prob_upgrade: 0.12,
    reasons: [{ delta: 0.03, text: "Anti-Tank" }],
  };
}

function makeSnapshot(overrides: Partial<StateSnapshot> = {}): StateSnapshot {
  return {
    version: 1,
    announce_seq: 1,
    round_state: {
      selection_active: false,
      round_number: 1,
      slot_rerolled: [false, false, false],
      last_auto_picked_id: null,
      last_auto_pick_method: "",
    },
    settings: {
      band: "all",
      client_locale: "zh_MY",
      ui_lang: "en",
      rerolls_left: 3,
      auto_sync_game: true,
      auto_ocr: true,
      auto_record_pick: true,
      scan_monitor_fallback: false,
      monitor_index: 1,
      voice_id: "browser",
      voice_speed: 1,
      live_tts_fallback: false,
    },
    voice_status: { voices: [] },
    dataset: {
      patch: "25.01",
      seq: 1,
      matches: 1000000,
      snapshot_at: "2026-12-27T00:00:00Z",
      ddragon_version: "15.1.1",
      catalog_version: 1,
      syncing: false,
      last_checked_at: 0,
      last_updated_at: 0,
      last_check_result: "ok",
      last_summary: "",
      last_error: "",
      auto_interval_hours: 6,
      patch_gap: {},
    },
    game_status: {
      connected: true,
      phase: "InGame",
      source: "LiveClient:2999",
      active_player: "Me#NA1",
    },
    ocr_status: {
      window_found: true,
      last_mode: "fast_boxes",
      last_raw_texts: [],
      last_detected_at: 0,
      source: "league_window",
    },
    ai_advice: {
      enabled: false,
      ready: false,
      provider: "gemini",
      model: "gemini-3.5-flash-lite",
      augment_auto_mode: "smart",
      has_api_key: false,
      item: { status: "idle", fingerprint: "", updated_at: 0, latency_ms: 0, model: "", error: "" },
      augment: { status: "idle", fingerprint: "", updated_at: 0, latency_ms: 0, model: "", error: "" },
    },
    state: {
      my_hero_id: "222",
      ally_ids: [],
      enemy_ids: [],
      choice_augment_ids: ["1", "2", "3"],
      picked_augment_ids: [],
    },
    evaluation: {
      tactical_summary: "Pick #1 Giant Slayer",
      cards: [
        makeCard(0, "1", "Giant Slayer", "PICK", "S+"),
        makeCard(1, "2", "Glass Cannon", "HOLD", "B"),
        makeCard(2, "3", "Outlaw", "HOLD", "C"),
      ],
    },
    bench_ranked: [
      { id: "222", name_en: "Jinx", name_cn: "金克丝", icon: "", damage_type: "AD", win_rate: 0.54 },
    ],
    item_advice: {
      mode: "live",
      current_gold: 3100,
      self_status: { is_dead: false },
      next_primary: { id: "3036", display_name: "Lord Dominik's", reasons: ["Armor Pen"] },
    },
    overlay_geometry: { window_rect: null, card_boxes: [] },
    ...overrides,
  };
}

describe("Preact components", () => {
  beforeEach(() => {
    document.body.innerHTML = "";
  });

  it("renders 3 augment cards with tier badges and AI notes in AugmentArena", () => {
    const container = document.createElement("div");
    document.body.appendChild(container);
    const cards = makeSnapshot().evaluation.cards ?? [];
    render(
      <AugmentArena
        cardsOverride={cards}
        langOverride="en"
        aiNoteMapOverride={{
          "1": { augment_id: "1", badge: "Synergy", tone: "good", note: "Strong vs 4 tanks" },
        }}
      />,
      container,
    );
    expect(container.querySelectorAll(".aug-card").length).toBe(3);
    expect(container.textContent).toContain("S+");
    expect(container.textContent).toContain("Strong vs 4 tanks");
  });

  it("toggles OverlayView panels strictly by game state", () => {
    const container = document.createElement("div");
    document.body.appendChild(container);

    // Idle in-game fighting -> 0 panels shown
    render(<OverlayView snap={makeSnapshot()} preview="none" langOverride="en" />, container);
    expect(container.querySelector('[data-testid="overlay-augments"]')).toBeNull();
    expect(container.querySelector('[data-testid="overlay-bench"]')).toBeNull();
    expect(container.querySelector('[data-testid="overlay-items"]')).toBeNull();

    // Augment selection active -> shows augment HUD
    const pickingSnap = makeSnapshot({
      round_state: {
        selection_active: true,
        round_number: 2,
        slot_rerolled: [false, false, false],
        last_auto_picked_id: null,
        last_auto_pick_method: "",
      },
    });
    render(<OverlayView snap={pickingSnap} preview="none" langOverride="en" />, container);
    expect(container.querySelector('[data-testid="overlay-augments"]')).not.toBeNull();
    expect(container.querySelectorAll(".ov-card-badge").length).toBe(3);

    // ChampSelect -> shows bench HUD
    const champSnap = makeSnapshot({
      game_status: { connected: true, phase: "ChampSelect", source: "LCU", active_player: "Me#NA1" },
    });
    render(<OverlayView snap={champSnap} preview="none" langOverride="en" />, container);
    expect(container.querySelector('[data-testid="overlay-bench"]')).not.toBeNull();

    // Dead in fountain -> shows shop HUD
    const deadSnap = makeSnapshot({
      item_advice: {
        mode: "live",
        current_gold: 3100,
        self_status: { is_dead: true },
        next_primary: { id: "3036", display_name: "Lord Dominik's", reasons: ["Armor Pen"] },
      },
    });
    render(<OverlayView snap={deadSnap} preview="none" langOverride="en" />, container);
    expect(container.querySelector('[data-testid="overlay-items"]')).not.toBeNull();
    expect(container.textContent).toContain("3,100g");
  });
});
