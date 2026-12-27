import type { components } from "./schema";

export type UpdateStateRequest = components["schemas"]["UpdateStateRequest"];
export type BuildVoicePackRequest = components["schemas"]["BuildVoicePackRequest"];
export type PickAugmentRequest = components["schemas"]["PickAugmentRequest"];
export type SyncDataRequest = components["schemas"]["SyncDataRequest"];
export type AIConfigUpdateRequest = components["schemas"]["AIConfigUpdateRequest"];
export type AITestRequest = components["schemas"]["AITestRequest"];
export type AIAnalyzeRequest = components["schemas"]["AIAnalyzeRequest"];
export type ErrorResponse = components["schemas"]["ErrorResponse"];
export type HealthResponse = components["schemas"]["HealthResponse"];
export type DiagnosticsResponse = components["schemas"]["DiagnosticsResponse"];
export type AIPublicConfig = components["schemas"]["AIPublicConfigModel"];
export type AIUsage = components["schemas"]["AIUsageModel"];
export type AIMonthlyUsage = components["schemas"]["AIMonthlyUsageModel"];
export type AISlotState = components["schemas"]["AISlotStateModel"];
export type AIAdviceSnapshot = components["schemas"]["AIAdviceSnapshotModel"];
export type AITestResponse = components["schemas"]["AITestResponse"];
export type OllamaModelsResponse = components["schemas"]["OllamaModelsResponse"];
export type StateSnapshotResponse = components["schemas"]["StateSnapshotResponse"];
export type StateUnchangedResponse = components["schemas"]["StateUnchangedResponse"];

export interface StateEventPayload {
  event: string;
  version: number;
  announce_seq: number;
  selection_active: boolean;
  phase: string;
  ts: number;
  snapshot?: StateSnapshot | null;
}

export interface HeroEntry {
  id: string;
  alias?: string;
  name_en: string;
  name_cn: string;
  name_my?: string;
  name_tw?: string;
  title_cn?: string;
  icon: string;
  damage_type: "AD" | "AP" | "Mixed" | string;
  is_tank?: boolean;
  is_squishy?: boolean;
  win_rate?: number;
  band_win_rate?: number;
  band_used?: string;
  band_games?: number;
  band_rank?: number;
  keywords?: string;
  fit_notes?: string[];
}

export interface AugmentCatalogItem {
  id: string;
  name_en: string;
  name_cn: string;
  name_my?: string;
  name_tw?: string;
  rarity: "silver" | "gold" | "prismatic" | string;
  icon: string;
  fallback_icon?: string;
  tag_labels?: string[];
  tag_labels_en?: string[];
  in_current_stats: boolean;
}

export interface MonitorEntry {
  index: number;
  label: string;
}

export interface CatalogResponse {
  catalog_version: number;
  heroes: HeroEntry[];
  augments: AugmentCatalogItem[];
  monitors: MonitorEntry[];
}

export interface CardReason {
  delta: number;
  text: string;
}

export interface AugmentCard {
  id: string;
  slot_index: number;
  slot_number: number;
  slot_label: string;
  slot_voice?: string;
  slot_rerolled: boolean;
  can_reroll_slot?: boolean;
  action: "PICK" | "BACKUP" | "REROLL" | "HOLD" | "SKIP" | string;
  action_label: string;
  tier: string;
  rarity: "silver" | "gold" | "prismatic" | string;
  name_en: string;
  name_cn: string;
  name_my?: string;
  display_name?: string;
  sub_name?: string;
  desc_en?: string;
  desc_cn?: string;
  icon?: string;
  fallback_icon?: string;
  final_score: number;
  base_score: number;
  modifier: number;
  rank_in_rarity: number;
  pool_size: number;
  top_percent: number;
  games: number;
  low_sample?: boolean;
  unseen?: boolean;
  prob_beat_best?: number;
  prob_upgrade: number;
  reasons?: CardReason[];
  tag_labels?: string[];
}

export interface DiagnosticBadge {
  kind?: string;
  tone?: "good" | "warn" | "danger" | string;
  title: string;
  detail?: string;
}

export interface PickedAugment {
  id: string;
  name_en: string;
  name_cn: string;
  name_my?: string;
}

export interface VoiceParts {
  action_text?: string;
  augment_id?: string | null;
  augment_name?: string | null;
}

export interface EvaluationPayload {
  hero?: HeroEntry;
  rerolls_left?: number;
  slot_rerolled?: boolean[];
  tactical_summary?: string;
  voice_cue?: string;
  styled_voice_cue?: string;
  voice_parts?: VoiceParts;
  cards?: AugmentCard[];
  comp?: {
    diagnostics?: DiagnosticBadge[];
    team_damage?: {
      ad_share?: number;
      ap_share?: number;
      frontline_count?: number;
    };
    allies?: HeroEntry[];
    enemies?: HeroEntry[];
    picked_augments?: PickedAugment[];
  };
  core_builds?: CoreBuildRoute[];
  top_augments_by_rarity?: Record<string, TopPoolEntry[]>;
}

export interface TopPoolEntry {
  id: string;
  display_name?: string;
  name_en: string;
  name_cn: string;
  final_score: number;
  modifier: number;
  games?: number;
}

export interface ItemIconMeta {
  id: string;
  display_name?: string;
  name_cn?: string;
  icon?: string;
  fallback_icon?: string;
  price_total?: number;
}

export interface ItemGoldHint {
  gold_hint?: string;
  affordable_now?: boolean;
}

export interface ItemRecommendationEntry extends ItemIconMeta {
  win_rate?: number;
  is_destiny?: boolean;
  destiny_lift?: number;
  reasons?: string[];
  gold?: ItemGoldHint;
}

export interface CoreBuildRoute {
  items?: ItemIconMeta[];
  win_rate: number;
  pick_rate: number;
  games?: number;
  style_label?: string;
  is_locked?: boolean;
}

export interface ItemAdvice {
  mode?: "live" | "offline_sim" | string;
  locked_style?: string;
  current_gold?: number | null;
  self_status?: {
    is_dead?: boolean;
    respawn_timer?: number;
    scores?: { kills?: number; deaths?: number; assists?: number };
  };
  threat_profile?: {
    enemy_ad_share?: number;
    enemy_ap_share?: number;
  };
  diagnostics?: DiagnosticBadge[];
  inventory?: ItemIconMeta[];
  boots?: {
    item?: ItemIconMeta;
    owned?: boolean;
    reason?: string;
  };
  next_primary?: ItemRecommendationEntry | null;
  situational?: ItemRecommendationEntry[];
  core_routes?: CoreBuildRoute[];
}

export interface AIItemOverrideData {
  recommended_item_id?: string | null;
  override_statistical?: boolean;
  headline?: string;
  reasoning?: string;
  macro_plan?: string;
  recommended_item?: ItemIconMeta & {
    gold_hint?: string;
    affordable_now?: boolean;
  };
}

export interface AIAugmentNote {
  augment_id: string;
  badge?: string;
  tone?: "good" | "warn" | "danger" | string;
  note?: string;
}

export interface AIAugmentAdviceData {
  summary?: string;
  card_notes?: AIAugmentNote[];
}

export interface VoiceInfo {
  id: string;
  name: string;
  badge?: string;
  avatar?: string;
  preview_text?: string;
  ready?: boolean;
  actions_ready: number;
  actions_total: number;
  augments_ready: number;
  augments_total: number;
}

export interface VoiceBuildJob {
  running?: boolean;
  stage?: string;
  completed?: number;
  total?: number;
  current_text?: string;
  error?: string;
}

export interface VoiceStatus {
  voice_id?: string;
  voice_speed?: number;
  live_tts_fallback?: boolean;
  engine_installed?: boolean;
  voices?: VoiceInfo[];
  build_job?: VoiceBuildJob;
}

export interface OverlayGeometry {
  window_rect?: {
    left: number;
    top: number;
    width: number;
    height: number;
  } | null;
  card_boxes?: number[][];
}

export interface PatchGapInfo {
  active?: boolean;
  note?: string;
}

export interface StateSnapshot {
  version: number;
  announce_seq: number;
  round_state: components["schemas"]["RoundStateModel"];
  settings: components["schemas"]["SettingsModel"];
  voice_status: VoiceStatus;
  dataset: components["schemas"]["DatasetStatusModel"];
  game_status: components["schemas"]["GameStatusModel"];
  ocr_status: components["schemas"]["OcrStatusModel"];
  ai_advice: AIAdviceSnapshot;
  state: components["schemas"]["ControlStateModel"];
  evaluation: EvaluationPayload;
  bench_ranked: HeroEntry[];
  item_advice: ItemAdvice;
  overlay_geometry: OverlayGeometry;
}

export interface VisionScanPayload {
  scan: {
    matched_ids?: string[];
    raw_texts?: string[];
    mode?: string;
  };
  snapshot: StateSnapshot;
}

export interface VoiceBuildPayload {
  job: VoiceBuildJob;
  snapshot: StateSnapshot;
}

export interface DataSyncPayload {
  sync: {
    changed?: boolean;
    summary?: string;
  };
  snapshot: StateSnapshot;
}

export interface AIConfigUpdatePayload {
  config: AIPublicConfig;
  snapshot: StateSnapshot;
}

export interface AIAnalyzePayload {
  submitted: Record<string, boolean>;
  snapshot: StateSnapshot;
}
