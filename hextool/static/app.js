/* HexCoach Second-Monitor Zero-Touch Automated Frontend (ZH / EN Bilingual) */

const state = {
  catalog: { heroes: [], augments: [], monitors: [] },
  catalogVersion: 0,
  heroById: {},
  augById: {},
  snapshot: null,
  version: 0,
  uiLang: "zh",
  lastAnnouncedSeq: -1,
  voiceEnabled: true,
  voiceId: "browser",
  voiceSpeed: 1.0,
  liveTtsFallback: false,
  currentAudio: null,
  currentAudioUrl: null,
  audioAbort: null,
  wasBuildRunning: false,
  audioUnlocked: false,
  manualSyncInFlight: false,
  pickerMode: null,
  aiConfig: null,
  clearKeyOnSave: false,
  lastBuyAlertKey: "",
  lastAiOverrideFp: "",
};

const I18N = {
  zh: {
    page_title: "HexCoach · 美服海克斯大乱斗全自动副屏战术台",
    brand_sub: "NA ARAM: MAYHEM 全自动副屏战术台",
    meta_loading: "正在加载统计数据...",
    game_pill_title: "通过本地只读接口 127.0.0.1:2999 与 LCU 全自动同步双方10人阵容",
    game_detecting: "检测客户端中...",
    ocr_pill_title: "0.45s 低负载自动监控游戏窗口海克斯三选一与单卡重随",
    ocr_idle: "OCR 待命",
    btn_test_voice: "🔊 试听/激活语音",
    btn_test_voice_title: "点击一次解锁浏览器自动语音播报并试听当前指令",
    btn_ai: "🤖 AI 参谋",
    btn_ai_title: "配置本地 Ollama 或可选云端模型异步参谋",
    btn_sync: "🔄 检查更新",
    btn_sync_title: "极速检查上游最新统计快照与多语种词库（按住 Shift 点击可强制全量重下）",
    btn_scan: "📷 立即扫屏",
    btn_scan_title: "立即截取主屏识别三选一",
    btn_upload: "🖼️ 上传/Ctrl+V",
    btn_upload_title: "也可以直接按 Ctrl+V 粘贴截图测试识别",
    auto_badge: "全自动托管",
    voice_tts: "🔊 自动语音播报",
    voice_tts_title: "三选一弹出或刷卡更新时，耳机直接语音告诉你选哪张、刷哪张",
    sel_voice_title: "选择播报声线（打游戏时直接播放本地预生成音频，0% 显存占用）",
    voice_browser: "🌐 浏览器默认",
    sel_speed_title: "实时调节播报语速（保音调，无需重新生成语音包）",
    speed_085: "0.85x 慢速",
    speed_095: "0.95x 舒缓",
    speed_100: "1.0x 标准",
    speed_110: "1.1x 偏快",
    btn_build_pack: "🎙️ 生成全量语音包",
    btn_build_pack_title: "使用本地 RTX 4070 一次性生成当前主播全套海克斯离线语音包（打游戏时 0 显存占用）",
    live_tts: "缺词现合",
    live_tts_title: "遇到未预生成的冷门新卡时，临时唤醒 4070 现场合成并永久缓存（空闲120秒自动释放显存）",
    auto_sync: "自动读阵容",
    auto_sync_title: "对局开始时自动同步双方 10 人英雄",
    auto_ocr: "自动认卡&跟刷",
    auto_ocr_title: "自动检测游戏窗口弹出的海克斯三选一及每次单卡刷新",
    auto_record: "选完自动记牌",
    auto_record_title: "选牌界面关闭后，自动把本轮推荐首选记入已拿海克斯，无需动手点击",
    monitor_fb: "全屏兜底:",
    monitor_fb_title: "找不到游戏窗口时，回退扫描选定的显示器全屏",
    round_slots: "本轮卡槽刷新",
    slot_btns_title: "游戏内单卡刷新会被自动识别；模拟时也可手动点击切换",
    btn_reset_slots: "重置卡槽",
    btn_reset_slots_title: "重置本轮三个卡槽为未刷新",
    band_label: "分段",
    band_all: "全体",
    band_high: "前 5%",
    band_mid: "中分",
    presets_label: "演示",
    preset_jinx: "金克丝 vs 4重坦",
    preset_kat: "卡特 vs 强控链",
    preset_bad: "残局搏最后一刷",
    bench_head: "🎯 选英雄阶段自动推荐（当前英雄 + 替补席胜率 & 阵容缺口排序）",
    aug_arena_head: "◆ 海克斯三选一",
    sel_idle: "待命",
    btn_ai_aug: "🤖 AI 复核海克斯",
    btn_ai_aug_title: "用 AI 参谋复核当前三张卡的机制联动与新卡价值",
    btn_edit_choices: "✏️ 手动换卡",
    ally_badge: "己方阵容 MY TEAM",
    btn_clear_picked: "重置已拿海克斯",
    btn_clear_picked_title: "清空本局已记录的海克斯",
    picked_label: "本局已拿海克斯 (自动记录 & 算协同):",
    btn_add_picked: "+ 手动补录",
    enemy_badge: "敌方阵容 ENEMY TEAM",
    enemy_hint: "进游戏自动同步，点击头像也可手动调整",
    btn_clear_enemies: "清空敌方",
    item_advisor_head: "⚔️ 实时动态出装顾问",
    item_mode_offline: "离线推演",
    item_mode_live: "🟢 局内实时 2999",
    btn_ai_items: "🤖 AI 复核",
    btn_ai_items_title: "立即调用 AI 参谋复核当前局势与出装",
    core_routes_label: "主流核心三件套骨架",
    pools_head: "🏆 本英雄在当前阵容下的最强海克斯池（免费刷卡追梦目标）",
    pools_hint: "已计入当前双方 10 人阵容修正分",
    picker_select: "选择",
    picker_placeholder: "输入英文或中文搜索（如 Jinx / 金克丝 / Giant Slayer / 巨人）...",
    rarity_all: "全部",
    rarity_silver: "白银 Silver",
    rarity_gold: "黄金 Gold",
    rarity_prismatic: "棱彩 Prismatic",
    ai_modal_title: "🤖 AI 战术参谋设置（本地 Ollama / 云端 API）",
    ai_modal_intro:
      "统计引擎永远作为第一响应主干。开启后，AI 模型（支持本地 Ollama 离线免 Key 或云端 API）仅在<strong>开局 / 拿新海克斯 / 冷却≥90s且成装变化时阵亡 / 新卡或低样本海克斯</strong>时异步介入（已剔除金币抖动重复请求）。",
    ai_enable_label: "启用 AI 异步战术参谋",
    ai_provider_label: "接口协议 (Provider)",
    ai_provider_ollama: "本地 Ollama (离线免 Key · 本地显存推理)",
    ai_provider_gemini: "Google Gemini (Interactions API)",
    ai_provider_openai: "OpenAI 兼容 (DeepSeek / OpenAI / 中转)",
    ai_local_no_key: "本地 Ollama 模式无需 API Key（费用 $0）",
    ai_preset_label: "推荐模型预设",
    ai_model_label: "模型 ID (Model)",
    ai_base_url_label: "Base URL（留空使用官方默认）",
    ai_aug_mode_label: "海克斯 AI 自动触发策略",
    ai_aug_mode_smart: "智能省流：仅新卡/低样本或已有海克斯看联动时自动（推荐）",
    ai_aug_mode_once: "每轮一次：防抖后自动 1 次（换卡不重调）",
    ai_aug_mode_manual: "纯手动：仅点击「AI 复核海克斯」时调用（最省流量）",
    ai_usage_line: "本次运行：{req} 次 · 缓存命中 {hits} 次 · {tin} in / {tout} out tokens · 约 ${usd}",
    ai_usage_month_line: "本月累计 ({m})：{req} 次 · 缓存 {hits} 次 · 约 ${usd} / $10.00",
    ai_key_label: "API Key（仅保存在本地 <code>data_cache/ai_config.json</code>，已加入 .gitignore）",
    ai_key_placeholder: "粘贴你的 API Key（留空则保留已保存的 Key）",
    ai_clear_key: "清除 Key",
    ai_no_key: "未配置 Key",
    ai_btn_test: "⚡ 测试连通性",
    ai_btn_save: "💾 保存配置",
    voice_ready_phrase: "全自动语音播报已激活",
    voice_on_phrase: "语音播报已开启",
    band_all_short: "全体",
    band_high_short: "前5%",
    band_mid_short: "中分",
    slot_used: "已刷过",
    slot_avail: "本槽可刷",
    low_sample: "(少样本)",
    wr_total: "综合推荐胜率",
    wr_base: "基线",
    rank_in_tier: "同阶池排名",
    top_pct_fmt: "前 {p}% · {g} 局",
    beat_best_prob: "单槽超越最高概率",
    upgrade_prob_fmt: "比本卡变好 {p}",
    no_desc: "暂无描述",
    btn_mark_picked: "✓ 改记我选了这张",
    btn_sim_swap: "🔄 模拟换卡",
    wait_aug_msg: "等待对局中弹出海克斯三选一画面（0.45 秒自动捕获），或点击下方手动模拟：",
    btn_pick_aug_manual: "+ 手动选择海克斯卡片",
    picked_empty: "本局暂未选牌（选牌关闭瞬间会自动按鼠标落点记录你点的是哪张卡）",
    comp_balanced: "✓ 双方阵容相对均衡，以本英雄海克斯基础强度为主",
    no_builds: "暂无三件套统计数据",
    no_items_yet: "暂无装备",
    boot_owned: "已购鞋子",
    boot_rec: "动态鞋子",
    item_next_primary: "下一件主推",
    item_alt: "针对备选",
    item_destiny: "✨ 天命",
    item_ai_agree: "🤖 AI认同",
    item_ai_pick: "🤖 AI推荐",
    item_locked: "当前锁定",
    item_wr_suffix: "胜率",
    item_pick_prefix: "选取",
    style_prefix: "流派:",
    ai_review_loading: "⏳ AI 参谋（{m}）正在复核实时战局...",
    ai_review_title: "AI 战术复核",
    ai_review_macro: "路线思路：",
    ai_review_err: "⚠️ AI 暂未响应（已自动回落纯统计引擎）：",
    ai_override_fmt: "建议调整为主推 ID {id}",
    ai_override_pick: "建议改出",
    ai_testing: "⏳ 正在测试模型连通性...",
    ai_test_ok: "✅ 连接成功！{m} · 延迟 {ms}ms · {msg}",
    ai_test_err: "❌ {msg}",
    ai_saved_on: "🤖 AI 参谋已保存并启用！",
    ai_saved: "AI 参谋配置已保存",
    ai_submitted: "🤖 已提交 AI 异步分析，稍候 1~3 秒刷新结果",
    pool_pris: "棱彩 Prismatic Top 5",
    pool_gold: "黄金 Gold Top 5",
    pool_silv: "白银 Silver Top 5",
    games_unit: "局",
    my_hero_sub: "胜率 {wr}",
    ally_slot_empty: "+ 队友 #{n}",
    enemy_slot_empty: "+ 敌方 #{n}",
    role_tank: "前排坦克",
    role_squishy: "脆皮",
    role_bruiser: "战士",
    dead_timer: " · 阵亡读秒 {s}s",
    sync_checking: "⏳ 检查中...",
    sync_btn_label: "🔄 检查更新",
    sync_syncing: "⏳ 同步中...",
  },
  en: {
    page_title: "HexCoach · ARAM: Mayhem Auto Tactical Assistant",
    brand_sub: "NA ARAM: MAYHEM AUTO DASHBOARD",
    meta_loading: "Loading stats...",
    game_pill_title: "Auto-syncs 10 champions via read-only 127.0.0.1:2999 & LCU API",
    game_detecting: "Detecting client...",
    ocr_pill_title: "0.45s lightweight OCR watcher for augment cards & rerolls",
    ocr_idle: "OCR Ready",
    btn_test_voice: "🔊 Test Voice",
    btn_test_voice_title: "Click once to unlock browser voice callouts and test current cue",
    btn_ai: "🤖 AI Advisor",
    btn_ai_title: "Configure local Ollama or optional Cloud LLM tactical advisor",
    btn_sync: "🔄 Check Updates",
    btn_sync_title: "Incrementally check latest stats & i18n data (Shift+click for force sync)",
    btn_scan: "📷 Scan Screen",
    btn_scan_title: "Capture primary screen now for augment cards",
    btn_upload: "🖼️ Upload/Ctrl+V",
    btn_upload_title: "You can also press Ctrl+V to paste a screenshot",
    auto_badge: "FULL AUTO",
    voice_tts: "🔊 Auto Voice",
    voice_tts_title: "Speaks pick/reroll instructions on popup & rerolls",
    sel_voice_title: "Select voice (offline packs use 0% GPU VRAM)",
    voice_browser: "🌐 Browser Default",
    sel_speed_title: "Adjust playback speed (pitch preserved)",
    speed_085: "0.85x Slow",
    speed_095: "0.95x Calm",
    speed_100: "1.0x Normal",
    speed_110: "1.1x Fast",
    btn_build_pack: "🎙️ Build Voice Pack",
    btn_build_pack_title: "Pre-synthesize local offline VTuber voice pack (CN packs)",
    live_tts: "Live Fallback",
    live_tts_title: "On-demand synthesis for missing clips (auto-unloads after 120s idle)",
    auto_sync: "Auto Comp",
    auto_sync_title: "Auto-sync all 10 champions when a game starts",
    auto_ocr: "Auto OCR",
    auto_ocr_title: "Auto-detect augment selections and per-slot rerolls",
    auto_record: "Auto Track Pick",
    auto_record_title: "Automatically records which augment you clicked when selection closes",
    monitor_fb: "Full-Screen Fallback:",
    monitor_fb_title: "Fall back to scanning selected monitor if game window isn't found",
    round_slots: "Round Slots",
    slot_btns_title: "Live rerolls auto-detect; click to toggle manually in sim mode",
    btn_reset_slots: "Reset Slots",
    btn_reset_slots_title: "Reset all slots to unrolled",
    band_label: "Rank",
    band_all: "All",
    band_high: "Top 5%",
    band_mid: "Mid",
    presets_label: "Demo",
    preset_jinx: "Jinx vs 4 Tanks",
    preset_kat: "Kat vs Heavy CC",
    preset_bad: "Last-Roll Gamble",
    bench_head: "🎯 Champ Select Recommendations (Current + Bench WR & Comp Fit)",
    aug_arena_head: "◆ Augment Selection",
    sel_idle: "Standby",
    btn_ai_aug: "🤖 AI Check Augments",
    btn_ai_aug_title: "Ask AI advisor to spot hidden synergies & Day-1 new augment value",
    btn_edit_choices: "✏️ Swap Card",
    ally_badge: "MY TEAM",
    btn_clear_picked: "Reset Augments",
    btn_clear_picked_title: "Clear recorded augments for this match",
    picked_label: "Picked Augments (Auto-tracked & Synergies):",
    btn_add_picked: "+ Add Manually",
    enemy_badge: "ENEMY TEAM",
    enemy_hint: "Auto-synced in-game; click any slot to override",
    btn_clear_enemies: "Clear Enemies",
    item_advisor_head: "⚔️ Dynamic Item Advisor",
    item_mode_offline: "Offline Sim",
    item_mode_live: "🟢 Live 2999",
    btn_ai_items: "🤖 AI Review",
    btn_ai_items_title: "Ask AI advisor to review live threats & item build",
    core_routes_label: "Core 3-Item Routes",
    pools_head: "🏆 Top Augments Pool for Current Matchup (Reroll Targets)",
    pools_hint: "Includes 5v5 team-comp modifiers",
    picker_select: "Select",
    picker_placeholder: "Search by English or Chinese name (e.g. Jinx, Giant Slayer)...",
    rarity_all: "All",
    rarity_silver: "Silver",
    rarity_gold: "Gold",
    rarity_prismatic: "Prismatic",
    ai_modal_title: "🤖 AI Tactical Advisor Settings (Local Ollama / Cloud API)",
    ai_modal_intro:
      "The statistical engine always responds first. When enabled, the AI model (local Ollama with no API key or cloud API) asynchronously runs on <strong>game start / new augment / death (≥90s cooldown + completed item change) / new or low-sample augments</strong>.",
    ai_enable_label: "Enable AI Async Tactical Advisor",
    ai_provider_label: "Provider",
    ai_provider_ollama: "Local Ollama (Offline · No API Key · Local VRAM)",
    ai_provider_gemini: "Google Gemini (Interactions API)",
    ai_provider_openai: "OpenAI-Compatible (DeepSeek / OpenAI / Proxy)",
    ai_local_no_key: "Local Ollama does not require an API Key ($0 cost)",
    ai_preset_label: "Model Preset",
    ai_model_label: "Model ID",
    ai_base_url_label: "Base URL (leave blank for default)",
    ai_aug_mode_label: "Augment AI Auto-Trigger Mode",
    ai_aug_mode_smart: "Smart: auto only on new/low-sample cards or synergy checks (Recommended)",
    ai_aug_mode_once: "Once per round: single debounced call (skip rerolls)",
    ai_aug_mode_manual: "Manual only: click 'AI Check Augments' button (Lowest cost)",
    ai_usage_line: "Session: {req} reqs · {hits} cache hits · {tin} in / {tout} out tokens · est. ${usd}",
    ai_usage_month_line: "Month ({m}): {req} reqs · {hits} hits · est. ${usd} / $10.00",
    ai_key_label: "API Key (stored locally in <code>data_cache/ai_config.json</code>, gitignored)",
    ai_key_placeholder: "Paste your API Key (blank keeps existing key)",
    ai_clear_key: "Clear Key",
    ai_no_key: "No API Key saved",
    ai_btn_test: "⚡ Test Connection",
    ai_btn_save: "💾 Save",
    voice_ready_phrase: "Voice callouts activated",
    voice_on_phrase: "Voice callouts enabled",
    band_all_short: "All",
    band_high_short: "Top 5%",
    band_mid_short: "Mid",
    slot_used: "Rolled",
    slot_avail: "Can Roll",
    low_sample: "(Low n)",
    wr_total: "Adjusted WR",
    wr_base: "Base",
    rank_in_tier: "Tier Rank",
    top_pct_fmt: "Top {p}% · {g} games",
    beat_best_prob: "Beat Best Odds",
    upgrade_prob_fmt: "Upgrade {p}",
    no_desc: "No description available",
    btn_mark_picked: "✓ Mark Picked",
    btn_sim_swap: "🔄 Swap Card",
    wait_aug_msg: "Waiting for augment selection screen (0.45s auto-capture), or pick manually:",
    btn_pick_aug_manual: "+ Pick Augment Manually",
    picked_empty: "No augments picked yet (auto-tracked when selection closes)",
    comp_balanced: "✓ Balanced matchup — baseline augment strength leads",
    no_builds: "No core build stats available",
    no_items_yet: "No items yet",
    boot_owned: "Boots Owned",
    boot_rec: "Boots",
    item_next_primary: "Next Core",
    item_alt: "Situational",
    item_destiny: "✨ Destiny",
    item_ai_agree: "🤖 AI Agrees",
    item_ai_pick: "🤖 AI Pick",
    item_locked: "Locked",
    item_wr_suffix: "WR",
    item_pick_prefix: "Pick",
    style_prefix: "Style:",
    ai_review_loading: "⏳ AI advisor ({m}) is reviewing live matchup...",
    ai_review_title: "AI Tactical Review",
    ai_review_macro: "Plan: ",
    ai_review_err: "⚠️ AI unavailable (using statistical engine): ",
    ai_override_fmt: "Suggests item ID {id}",
    ai_override_pick: "Switch to",
    ai_testing: "⏳ Testing model connection...",
    ai_test_ok: "✅ Connected! {m} · {ms}ms · {msg}",
    ai_test_err: "❌ {msg}",
    ai_saved_on: "🤖 AI Advisor saved & enabled!",
    ai_saved: "AI Advisor settings saved",
    ai_submitted: "🤖 AI analysis queued (~1–3s)",
    pool_pris: "Prismatic Top 5",
    pool_gold: "Gold Top 5",
    pool_silv: "Silver Top 5",
    games_unit: "g",
    my_hero_sub: "WR {wr}",
    ally_slot_empty: "+ Ally #{n}",
    enemy_slot_empty: "+ Enemy #{n}",
    role_tank: "Tank",
    role_squishy: "Squishy",
    role_bruiser: "Bruiser",
    dead_timer: " · Respawn {s}s",
    sync_checking: "⏳ Checking...",
    sync_btn_label: "🔄 Check Updates",
    sync_syncing: "⏳ Syncing...",
  },
};

function t(key, vars = null) {
  const dict = I18N[state.uiLang] || I18N.zh;
  let str = dict[key] ?? I18N.zh[key] ?? key;
  if (vars) {
    for (const [k, v] of Object.entries(vars)) {
      str = str.replaceAll(`{${k}}`, String(v));
    }
  }
  return str;
}

function applyStaticI18n(lang) {
  state.uiLang = lang === "en" ? "en" : "zh";
  document.documentElement.lang = state.uiLang === "en" ? "en" : "zh-CN";
  document.title = t("page_title");
  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = t(key);
  });
  document.querySelectorAll("[data-i18n-html]").forEach((el) => {
    const key = el.getAttribute("data-i18n-html");
    if (key) el.innerHTML = t(key);
  });
  document.querySelectorAll("[data-i18n-title]").forEach((el) => {
    const key = el.getAttribute("data-i18n-title");
    if (key) el.title = t(key);
  });
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.placeholder = t(key);
  });
  document.querySelectorAll("#langSwitch button").forEach((b) => {
    b.classList.toggle("active", b.dataset.lang === state.uiLang);
  });
}

function getRarityLabel(r) {
  if (state.uiLang === "en") {
    return { silver: "Silver", gold: "Gold", prismatic: "Prismatic" }[r] || r;
  }
  return { silver: "白银 Silver", gold: "黄金 Gold", prismatic: "棱彩 Prismatic" }[r] || r;
}

function getSlotShortName(idx) {
  if (state.uiLang === "en") {
    return ["L", "M", "R", "4th"][idx] || `#${idx + 1}`;
  }
  return ["左槽", "中槽", "右槽", "四槽"][idx] || `#${idx + 1}`;
}

function showToast(msg, ms = 2600) {
  const el = document.getElementById("toastBox");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), ms);
}

async function apiPost(url, body) {
  const resp = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  if (!resp.ok) {
    const err = await resp.text();
    throw new Error(err || resp.statusText);
  }
  return resp.json();
}

function pct(val, digits = 1) {
  return `${(Number(val || 0) * 100).toFixed(digits)}%`;
}

function signedPct(val, digits = 1) {
  const n = Number(val || 0) * 100;
  return `${n >= 0 ? "+" : ""}${n.toFixed(digits)}%`;
}

function escapeHtml(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatSnapshotDate(isoStr) {
  if (!isoStr) return "";
  const m = String(isoStr).match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return "";
  return state.uiLang === "en" ? ` · ${m[2]}-${m[3]} snapshot` : ` · ${m[2]}-${m[3]} 快照`;
}

function formatRelativeTime(epochSec) {
  const ts = Number(epochSec || 0);
  if (!ts || ts <= 0) return state.uiLang === "en" ? "auto on start" : "启动后自动巡检";
  const diff = Math.max(0, Date.now() / 1000 - ts);
  if (state.uiLang === "en") {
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

async function refreshCatalog() {
  try {
    const catResp = await fetch("/api/catalog");
    if (!catResp.ok) return;
    const cat = await catResp.json();
    state.catalog = cat;
    state.catalogVersion = cat.catalog_version || state.catalogVersion;
    state.heroById = Object.fromEntries((cat.heroes || []).map((h) => [h.id, h]));
    state.augById = Object.fromEntries((cat.augments || []).map((a) => [a.id, a]));
    if (state.pickerMode) renderPickerItems();
  } catch (_) {
    // ignore transient refresh failure
  }
}

/* ---------------- Audio Chime & TTS Voice Callout ---------------- */

function playChime() {
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    if (!playChime._ctx) playChime._ctx = new AudioCtx();
    const ctx = playChime._ctx;
    if (ctx.state === "suspended") ctx.resume();

    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    osc.type = "triangle";
    osc.frequency.setValueAtTime(587.33, now); // D5
    osc.frequency.setValueAtTime(880.0, now + 0.08); // A5
    gain.gain.setValueAtTime(0.08, now);
    gain.gain.exponentialRampToValueAtTime(0.001, now + 0.28);
    osc.connect(gain);
    gain.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.3);
  } catch (_) {
    // ignore audio restrictions before user gesture
  }
}

function stopCurrentSpeech() {
  if (state.audioAbort) {
    try { state.audioAbort.abort(); } catch (_) {}
    state.audioAbort = null;
  }
  if (state.currentAudio) {
    try {
      state.currentAudio.pause();
      state.currentAudio.currentTime = 0;
    } catch (_) {}
    state.currentAudio = null;
  }
  if (state.currentAudioUrl) {
    try { URL.revokeObjectURL(state.currentAudioUrl); } catch (_) {}
    state.currentAudioUrl = null;
  }
  try {
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
  } catch (_) {}
}

function speakBrowserFallback(text) {
  try {
    if (!("speechSynthesis" in window)) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    const wantEn = state.uiLang === "en";
    utter.lang = wantEn ? "en-US" : "zh-CN";
    utter.rate = Math.min(1.5, Math.max(0.7, (state.voiceSpeed || 1.0) * 1.05));
    utter.pitch = 1.02;
    const voices = window.speechSynthesis.getVoices() || [];
    const targetVoice = voices.find(
      (v) => v.lang && v.lang.toLowerCase().startsWith(wantEn ? "en" : "zh")
    );
    if (targetVoice) utter.voice = targetVoice;
    window.speechSynthesis.speak(utter);
  } catch (_) {
    // ignore TTS errors
  }
}

async function speakCue(text, force = false, voiceParts = null) {
  if (!text) return;
  if (!force && !state.voiceEnabled) return;
  stopCurrentSpeech();
  playChime();

  const vid = state.voiceId || "browser";
  if (vid === "browser" || (state.uiLang === "en" && !force)) {
    speakBrowserFallback(text);
    return;
  }

  const params = new URLSearchParams({ voice_id: vid, text });
  if (voiceParts && typeof voiceParts === "object") {
    if (voiceParts.action_text) params.set("action_text", voiceParts.action_text);
    if (voiceParts.augment_id) params.set("augment_id", voiceParts.augment_id);
    if (voiceParts.augment_name) params.set("augment_name", voiceParts.augment_name);
  }
  if (state.liveTtsFallback) {
    params.set("allow_live", "true");
  }

  const ac = new AbortController();
  state.audioAbort = ac;
  try {
    const resp = await fetch(`/api/voice/audio?${params.toString()}`, { signal: ac.signal });
    if (ac.signal.aborted) return;
    if (resp.status === 200) {
      const blob = await resp.blob();
      if (ac.signal.aborted || !blob.size) return;
      const objUrl = URL.createObjectURL(blob);
      state.currentAudioUrl = objUrl;
      const audio = new Audio(objUrl);
      audio.playbackRate = state.voiceSpeed || 1.0;
      audio.preservesPitch = true;
      state.currentAudio = audio;
      audio.onended = () => {
        if (state.currentAudioUrl === objUrl) {
          URL.revokeObjectURL(objUrl);
          state.currentAudioUrl = null;
          state.currentAudio = null;
        }
      };
      await audio.play();
      return;
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
  }
  // Transparent fallback if pack clip isn't generated yet or browser blocks autoplay
  speakBrowserFallback(text);
}

function renderVoiceAvatar(voice, cls = "voice-avatar-sm") {
  if (voice && voice.avatar) {
    return `<img class="${cls}" src="${escapeHtml(voice.avatar)}" alt="${escapeHtml(voice.name || "")}" loading="lazy" />`;
  }
  const fallback = (voice && voice.badge) || "🌐";
  return `<span class="${cls} voice-avatar-fallback">${escapeHtml(fallback)}</span>`;
}

function formatVoiceCoverage(v) {
  if (!v || v.id === "browser") return "";
  if (!v.ready) {
    return state.uiLang === "en" ? " (not built)" : " (未生成)";
  }
  return state.uiLang === "en"
    ? ` (${v.actions_ready}+${v.augments_ready})`
    : ` (${v.actions_ready}词+${v.augments_ready}卡)`;
}

function closeVoicePicker() {
  const menu = document.getElementById("voicePickerMenu");
  const btn = document.getElementById("btnVoicePicker");
  if (menu) menu.classList.add("hidden");
  if (btn) btn.setAttribute("aria-expanded", "false");
}

function renderVoiceControls(vs) {
  if (!vs) return;
  state.voiceId = vs.voice_id || "browser";
  state.voiceSpeed = Number(vs.voice_speed || 1.0);
  state.liveTtsFallback = Boolean(vs.live_tts_fallback);

  const speedSel = document.getElementById("selVoiceSpeed");
  if (speedSel) {
    const valStr = String(state.voiceSpeed);
    const hasOpt = [...speedSel.options].some((o) => Number(o.value) === state.voiceSpeed);
    speedSel.value = hasOpt ? String(Number(valStr)) : "1";
  }

  const voices = vs.voices || [];
  const activeVoice = voices.find((v) => v.id === state.voiceId) || voices[0] || {
    id: "browser",
    name: t("voice_browser"),
    badge: "🌐",
    avatar: "",
  };

  const pickerAvatarEl = document.getElementById("voicePickerAvatar");
  const pickerLabelEl = document.getElementById("voicePickerLabel");
  if (pickerAvatarEl) {
    pickerAvatarEl.innerHTML = renderVoiceAvatar(activeVoice, "voice-avatar-sm");
  }
  if (pickerLabelEl) {
    const labelName = activeVoice.id === "browser" ? t("voice_browser") : activeVoice.name;
    pickerLabelEl.textContent = `${labelName}${formatVoiceCoverage(activeVoice)}`;
  }

  const testAvatarEl = document.getElementById("btnTestVoiceAvatar");
  if (testAvatarEl) {
    testAvatarEl.innerHTML = activeVoice.avatar ? renderVoiceAvatar(activeVoice, "voice-avatar-btn") : "";
  }

  const menuEl = document.getElementById("voicePickerMenu");
  if (menuEl) {
    const signature =
      `${state.uiLang}|${state.voiceId}|` +
      voices
        .map((v) => `${v.id}:${v.avatar || ""}:${v.actions_ready}/${v.augments_ready}`)
        .join("|");
    if (menuEl.dataset.sig !== signature) {
      menuEl.dataset.sig = signature;
      menuEl.innerHTML = voices
        .map((v) => {
          const isAct = v.id === state.voiceId;
          const displayName = v.id === "browser" ? t("voice_browser") : v.name;
          const covText = formatVoiceCoverage(v).replace(/^\s*\(|\)\s*$/g, "");
          const covLine = v.id === "browser"
            ? (state.uiLang === "en" ? "Built-in browser TTS" : "浏览器内置语音")
            : (covText || "");
          return `
            <button type="button" class="voice-option ${isAct ? "active" : ""}" role="option" aria-selected="${isAct}" data-voice-id="${escapeHtml(v.id)}">
              ${renderVoiceAvatar(v, "voice-avatar-md")}
              <span class="voice-opt-meta">
                <span class="voice-opt-name">${escapeHtml(displayName)}</span>
                ${covLine ? `<span class="voice-opt-cov">${escapeHtml(covLine)}</span>` : ""}
              </span>
            </button>`;
        })
        .join("");
    }
  }

  const chkLive = document.getElementById("chkLiveTts");
  if (chkLive) {
    chkLive.checked = state.liveTtsFallback;
    chkLive.disabled = !vs.engine_installed || state.voiceId === "browser";
  }

  const btn = document.getElementById("btnBuildVoicePack");
  const job = vs.build_job || {};
  if (btn) {
    const isRunning = Boolean(job.running);
    if (isRunning) {
      btn.classList.add("building");
      btn.disabled = false;
      const done = job.completed || 0;
      const tot = job.total || 0;
      const label = job.stage === "loading_model" ? "加载模型..." : `${done}/${tot}`;
      btn.textContent = `⏹ 停止 (${label})`;
      btn.title = job.current_text ? `正在合成：${job.current_text}` : "点击停止生成";
    } else {
      btn.classList.remove("building");
      btn.disabled = state.voiceId === "browser" || !vs.engine_installed;
      const curVoice = (vs.voices || []).find((v) => v.id === state.voiceId);
      if (!vs.engine_installed) {
        btn.textContent = state.uiLang === "en" ? "No Local TTS" : "未装本地TTS";
      } else if (state.voiceId === "browser") {
        btn.textContent = state.uiLang === "en" ? "🎙️ Pick Voice" : "🎙️ 选择主播后生成";
      } else if (curVoice && curVoice.augments_total > 0 && curVoice.augments_ready >= curVoice.augments_total && curVoice.actions_ready >= curVoice.actions_total) {
        btn.textContent = state.uiLang === "en" ? "✅ Pack Ready" : "✅ 语音包已满配";
      } else {
        btn.textContent = t("btn_build_pack");
      }
      btn.title = "使用本地 RTX 4070 一次性合成该主播全套离线语音包（打游戏时 0 显存占用）";
    }

    if (state.wasBuildRunning && !isRunning) {
      if (job.stage === "done") {
        showToast("✅ 离线语音包生成完成！打游戏全程 0 显存秒播", 4500);
      } else if (job.stage === "error") {
        showToast(`❌ 语音包生成失败: ${job.error || "请查看 build.log"}`, 5000);
      } else if (job.stage === "stopped") {
        showToast("已停止生成（已完成音频已保留，可随时续传）", 3500);
      }
    }
    state.wasBuildRunning = isRunning;
  }
}

/* ---------------- Rendering ---------------- */

function renderSnapshot(snap) {
  if (!snap || snap.unchanged) return;
  const isInitialLoad = state.lastAnnouncedSeq === -1;
  state.snapshot = snap;
  state.version = snap.version || 0;

  const ds = snap.dataset || {};
  if (ds.catalog_version && state.catalogVersion && ds.catalog_version !== state.catalogVersion) {
    state.catalogVersion = ds.catalog_version;
    refreshCatalog();
  } else if (ds.catalog_version && !state.catalogVersion) {
    state.catalogVersion = ds.catalog_version;
  }

  const nextLang = snap.settings?.ui_lang === "en" ? "en" : "zh";
  if (nextLang !== state.uiLang) {
    applyStaticI18n(nextLang);
  }

  const matchesM = ds.matches ? (ds.matches / 1e6).toFixed(1) : "?";
  const snapDateTxt = formatSnapshotDate(ds.snapshot_at);
  const checkedTxt = formatRelativeTime(ds.last_checked_at);
  const intervalHrs = ds.auto_interval_hours || 6;
  if (state.uiLang === "en") {
    const syncTail = ds.syncing
      ? " · ⏳ Syncing updates..."
      : ds.last_check_result === "error"
      ? " · ⚠️ Last check offline (cached)"
      : ` · checked ${checkedTxt} (auto every ${intervalHrs}h)`;
    document.getElementById("datasetMeta").textContent =
      `Patch ${ds.patch || "?"} (#${ds.seq || "?"}) · ${matchesM}M games${snapDateTxt}${syncTail}`;
  } else {
    const syncTail = ds.syncing
      ? " · ⏳ 正在后台同步新数据..."
      : ds.last_check_result === "error"
      ? " · ⚠️ 上次检查网络失败(使用本地缓存)"
      : ` · 检查于 ${checkedTxt} (闲时每${intervalHrs}h热更)`;
    document.getElementById("datasetMeta").textContent =
      `版本 ${ds.patch || "?"} (#${ds.seq || "?"}) · ${matchesM}M 对局样本${snapDateTxt}${syncTail}`;
  }

  const gapEl = document.getElementById("patchGapBanner");
  if (ds.patch_gap?.active && ds.patch_gap.note) {
    gapEl.textContent = `⚡ ${ds.patch_gap.note}`;
    gapEl.classList.remove("hidden");
  } else {
    gapEl.classList.add("hidden");
  }

  const syncBtn = document.getElementById("btnSyncData");
  if (syncBtn && !state.manualSyncInFlight) {
    syncBtn.disabled = Boolean(ds.syncing);
    syncBtn.textContent = ds.syncing ? t("sync_syncing") : t("sync_btn_label");
  }

  // Status pills
  const gs = snap.game_status || {};
  const gDot = document.getElementById("gameStatusDot");
  const gTxt = document.getElementById("gameStatusText");
  const locTag = gs.locale ? ` · ${gs.region || ""}/${gs.locale}` : "";
  if (gs.connected && gs.phase === "InGame") {
    gDot.className = "dot live";
    gTxt.textContent = state.uiLang === "en" ? `In-Game Live (${gs.source}${locTag})` : `对局实时同步中 (${gs.source}${locTag})`;
  } else if (gs.connected && gs.phase === "ChampSelect") {
    gDot.className = "dot warn";
    gTxt.textContent = state.uiLang === "en" ? `Champ Select (LCU${locTag})` : `选英雄阶段 (LCU${locTag})`;
  } else if (gs.connected) {
    gDot.className = "dot warn";
    gTxt.textContent = state.uiLang === "en" ? `Client Online (${gs.phase}${locTag})` : `客户端在线 (${gs.phase}${locTag})`;
  } else {
    gDot.className = "dot";
    gTxt.textContent = state.uiLang === "en" ? "Waiting for Game (Auto-Sync)" : "等待游戏开局 (开局自动接管)";
  }

  const os = snap.ocr_status || {};
  const oDot = document.getElementById("ocrStatusDot");
  const oTxt = document.getElementById("ocrStatusText");
  if (os.last_mode === "black_fullscreen") {
    oDot.className = "dot warn";
    oTxt.textContent =
      state.uiLang === "en"
        ? "⚠️ Black screen captured — switch game video mode to Borderless"
        : "⚠️ 截到黑屏：请在游戏视频设置改为无边框(Borderless)";
  } else if (os.window_found) {
    oDot.className = "dot live";
    oTxt.textContent =
      state.uiLang === "en"
        ? `Locked 0.45s (${os.last_mode || "watching"})`
        : `主屏已锁定 0.45s 跟刷 (${os.last_mode || "监控中"})`;
  } else if (snap.settings?.scan_monitor_fallback) {
    oDot.className = "dot warn";
    oTxt.textContent =
      state.uiLang === "en"
        ? `Full-screen fallback #${snap.settings.monitor_index}`
        : `全屏兜底监控 #${snap.settings.monitor_index}`;
  } else {
    oDot.className = "dot";
    if (os.last_raw_texts?.length) {
      oTxt.textContent =
        state.uiLang === "en"
          ? `Last OCR: ${os.last_raw_texts.slice(0, 3).join(" / ")}`
          : `最近识别: ${os.last_raw_texts.slice(0, 3).join(" / ")}`;
    } else {
      oTxt.textContent = state.uiLang === "en" ? "OCR auto-starts in-game" : "游戏启动后自动认牌";
    }
  }

  // Controls sync
  renderVoiceControls(snap.voice_status);
  const st = snap.settings || {};
  const rs = snap.round_state || {};
  document.querySelectorAll("#bandButtons button").forEach((b) => {
    b.classList.toggle("active", b.dataset.band === st.band);
  });
  document.getElementById("chkAutoSync").checked = Boolean(st.auto_sync_game);
  document.getElementById("chkAutoOcr").checked = Boolean(st.auto_ocr);
  document.getElementById("chkAutoRecordPick").checked = Boolean(st.auto_record_pick);
  document.getElementById("chkMonitorFallback").checked = Boolean(st.scan_monitor_fallback);
  if (st.monitor_index) {
    document.getElementById("selMonitor").value = String(st.monitor_index);
  }

  // Per-slot reroll tracker buttons
  const slotUsed = rs.slot_rerolled || [];
  document.getElementById("roundBadgeText").textContent =
    state.uiLang === "en" ? `R${rs.round_number || 1} Slots` : `第 ${rs.round_number || 1} 轮卡槽`;
  document.getElementById("slotRerollButtons").innerHTML = slotUsed
    .map(
      (used, idx) => `
      <button class="${used ? "" : "active"}" onclick="toggleSlotRerolled(${idx})">
        ${getSlotShortName(idx)}: ${used ? (state.uiLang === "en" ? "Used" : "已刷") : (state.uiLang === "en" ? "Roll" : "可刷")}
      </button>`
    )
    .join("");

  // Live selection badge
  const selBadge = document.getElementById("liveSelectionBadge");
  if (selBadge) {
    if (rs.selection_active) {
      selBadge.textContent =
        state.uiLang === "en"
          ? `🟢 Picking · R${rs.round_number || 1}`
          : `🟢 选牌中 · 第 ${rs.round_number || 1} 轮`;
      selBadge.className = "live-sel-pill active-now";
    } else {
      selBadge.textContent = t("sel_idle");
      selBadge.className = "live-sel-pill";
    }
  }

  // Champ Select Bench
  const benchPanel = document.getElementById("benchPanel");
  const bench = snap.bench_ranked || [];
  if (bench.length > 0) {
    benchPanel.classList.remove("hidden");
    document.getElementById("benchList").innerHTML = bench
      .map(
        (h, i) => `
        <div class="hero-slot" onclick="setMyHero('${h.id}')">
          <img class="hero-avatar" src="${escapeHtml(h.icon)}" alt="" />
          <div class="hero-meta">
            <div class="hero-name-en">#${i + 1} ${escapeHtml(h.name_en)} <span class="dmg-pill dmg-${h.damage_type}">${h.damage_type}</span></div>
            <div class="hero-name-cn">${state.uiLang === "en" ? `WR ${pct(h.win_rate)}` : `${escapeHtml(h.name_cn)} · 胜率 ${pct(h.win_rate)}`} ${h.fit_notes?.length ? "· " + escapeHtml(h.fit_notes.join("/")) : ""}</div>
          </div>
        </div>`
      )
      .join("");
  } else {
    benchPanel.classList.add("hidden");
  }

  const ev = snap.evaluation;
  if (!ev) return;

  // Voice TTS Announcement when a new round or mid-round reroll arrives!
  const displayCue = ev.styled_voice_cue || ev.voice_cue || "";
  const voicePreviewEl = document.getElementById("voiceCuePreview");
  if (voicePreviewEl) {
    voicePreviewEl.textContent = displayCue ? `🔊 播报指令：「${displayCue}」` : "";
  }
  if (typeof snap.announce_seq === "number" && snap.announce_seq !== state.lastAnnouncedSeq) {
    state.lastAnnouncedSeq = snap.announce_seq;
    if (!isInitialLoad && ev.voice_cue) {
      const pulseTarget = document.getElementById("tacticalBanner") || document.getElementById("cardsArena");
      if (pulseTarget) {
        pulseTarget.classList.remove("flash-alert");
        void pulseTarget.offsetWidth;
        pulseTarget.classList.add("flash-alert");
      }
      speakCue(ev.voice_cue, false, ev.voice_parts || null);
    }
  }

  // Tactical Summary (optional if banner removed in compact cockpit layout)
  const summaryEl = document.getElementById("tacticalSummaryText");
  if (summaryEl) summaryEl.textContent = ev.tactical_summary || "";
  const iconEl = document.getElementById("tacticalIcon");
  if (iconEl) {
    const hasPick = (ev.cards || []).some((c) => c.action === "PICK");
    const hasReroll = (ev.cards || []).some((c) => c.action === "REROLL");
    iconEl.textContent = hasPick ? "🟢" : hasReroll ? "🎲" : "🎯";
  }

  // AI Status Indicator
  const ai = snap.ai_advice || {};
  const aiDot = document.getElementById("aiStatusDot");
  if (aiDot) {
    if (ai.ready) {
      aiDot.className = "dot live";
    } else if (ai.enabled && !ai.has_api_key) {
      aiDot.className = "dot warn";
    } else {
      aiDot.className = "dot";
    }
  }
  const btnAiAug = document.getElementById("btnAiAnalyzeAugs");
  if (btnAiAug) {
    btnAiAug.classList.toggle("hidden", !ai.ready);
  }
  const aiModalEl = document.getElementById("aiModal");
  if (aiModalEl && !aiModalEl.classList.contains("hidden") && (ai.usage || ai.monthly_usage)) {
    renderAiUsageStats(ai.usage, ai.monthly_usage);
  }

  // Augment Cards Arena (Eye-level!) with optional slow-track AI notes
  renderAugmentCards(ev.cards || [], ai.augment || null);

  // Render My Hero + Allies
  const myHero = ev.hero;
  document.getElementById("myHeroSlot").innerHTML = renderHeroSlotHtml(myHero, "我的英雄 (点击切换)", true);
  document.getElementById("myHeroSlot").onclick = () => openPicker("my_hero", 0);

  const td = ev.comp?.team_damage || {};
  document.getElementById("allyDamageSummary").textContent =
    state.uiLang === "en"
      ? `AD ${pct(td.ad_share || 0, 0)} / AP ${pct(td.ap_share || 0, 0)} · Frontline ${td.frontline_count || 0}`
      : `物理 AD ${pct(td.ad_share || 0, 0)} / 魔法 AP ${pct(td.ap_share || 0, 0)} · 前排 ${td.frontline_count || 0} 人`;

  const allies = ev.comp?.allies || [];
  const allyHtml = [];
  for (let i = 0; i < 4; i++) {
    const h = allies[i];
    if (h) {
      allyHtml.push(
        `<div class="hero-slot" onclick="openPicker('ally', ${i})" oncontextmenu="removeTeamSlot('ally', ${i}); return false;">
          ${renderHeroSlotHtml(h)}
        </div>`
      );
    } else {
      allyHtml.push(`<div class="hero-slot empty-slot" onclick="openPicker('ally', ${i})">${t("ally_slot_empty", { n: i + 2 })}</div>`);
    }
  }
  document.getElementById("allySlots").innerHTML = allyHtml.join("");

  // Render Enemies
  const enemies = ev.comp?.enemies || [];
  const enemyHtml = [];
  for (let i = 0; i < 5; i++) {
    const h = enemies[i];
    if (h) {
      enemyHtml.push(
        `<div class="hero-slot" onclick="openPicker('enemy', ${i})" oncontextmenu="removeTeamSlot('enemy', ${i}); return false;">
          ${renderHeroSlotHtml(h)}
        </div>`
      );
    } else {
      enemyHtml.push(`<div class="hero-slot empty-slot" onclick="openPicker('enemy', ${i})">${t("enemy_slot_empty", { n: i + 1 })}</div>`);
    }
  }
  document.getElementById("enemySlots").innerHTML = enemyHtml.join("");

  // Picked augments
  const picked = ev.comp?.picked_augments || [];
  document.getElementById("pickedList").innerHTML = picked.length
    ? picked
        .map((a) => {
          let tag = "";
          if (rs.last_auto_picked_id === a.id) {
            if (state.uiLang === "en") {
              tag = rs.last_auto_pick_method === "cursor" ? " · cursor" : " · auto";
            } else {
              tag = rs.last_auto_pick_method === "cursor" ? " · 鼠标识别" : " · 推荐兜底";
            }
          }
          const disp = state.uiLang === "en" ? a.name_en : (a.name_my || a.name_cn || a.name_en);
          return `
        <span class="picked-chip">
          <span>${escapeHtml(disp)}${tag}</span>
          <button onclick="removePicked('${a.id}')">✕</button>
        </span>`;
        })
        .join("")
    : `<span class="sub-hint">${t("picked_empty")}</span>`;

  // Diagnostics
  const diags = ev.comp?.diagnostics || [];
  document.getElementById("diagnosticsList").innerHTML = diags.length
    ? diags
        .map(
          (d) =>
            `<span class="diag-badge diag-${d.tone || "warn"}" title="${escapeHtml(d.detail)}">⚡ ${escapeHtml(d.title)}${state.uiLang === "en" ? ": " : "："}${escapeHtml(d.detail)}</span>`
        )
        .join("")
    : `<span class="diag-badge diag-good">${t("comp_balanced")}</span>`;

  // Bottom reference
  renderTopPools(ev.top_augments_by_rarity || {});
  renderItemAdvisor(snap.item_advice || null, ev.core_builds || [], myHero, ai.item || null);
}

function renderHeroSlotHtml(h, subtitleOverride = "", isMain = false) {
  const roleTxt = h.is_tank ? t("role_tank") : h.is_squishy ? t("role_squishy") : t("role_bruiser");
  const sub = isMain
    ? t("my_hero_sub", { wr: pct(h.band_win_rate || h.win_rate) })
    : subtitleOverride || roleTxt;
  return `
    <img class="hero-avatar" src="${escapeHtml(h.icon)}" alt="${escapeHtml(h.name_en)}" />
    <div class="hero-meta">
      <div class="hero-name-en">
        ${escapeHtml(h.name_en)}
        <span class="dmg-pill dmg-${h.damage_type}">${h.damage_type}</span>
      </div>
      <div class="hero-name-cn">
        ${state.uiLang === "en" ? sub : `${escapeHtml(h.name_cn)} · ${sub}`}
      </div>
    </div>
  `;
}

function renderAugmentCards(cards, aiAugState = null) {
  const arena = document.getElementById("cardsArena");
  if (!cards.length) {
    arena.innerHTML = `
      <div class="ref-card" style="text-align:center; padding: 28px;">
        <p style="color: var(--text-muted); margin-bottom: 10px;">${t("wait_aug_msg")}</p>
        <button class="btn btn-cyan" onclick="openPicker('choice_slot', 0)">${t("btn_pick_aug_manual")}</button>
      </div>`;
    return;
  }

  const aiNoteByAug = {};
  if (aiAugState && aiAugState.status === "ready" && aiAugState.data?.card_notes) {
    for (const n of aiAugState.data.card_notes) {
      if (n && n.augment_id) aiNoteByAug[String(n.augment_id)] = n;
    }
  }

  arena.innerHTML = cards
    .map((c) => {
      const tierCls = c.tier === "S+" ? "tier-Splus" : `tier-${c.tier}`;
      const modClass = c.modifier > 0.001 ? "pos-text" : c.modifier < -0.001 ? "neg-text" : "";
      const slotStateBadge = c.slot_rerolled ? t("slot_used") : t("slot_avail");
      const aiNote = aiNoteByAug[String(c.id)];
      const aiNoteHtml = aiNote
        ? `<div class="ai-aug-note ai-tone-${escapeHtml(aiNote.tone || "warn")}">
            <span class="ai-aug-badge">🤖 ${escapeHtml(aiNote.badge || "AI")}</span>
            <span>${escapeHtml(aiNote.note || "")}</span>
          </div>`
        : "";

      const reasonsHtml = (c.reasons || []).length
        ? `<div class="reasons-list">
            ${c.reasons
              .map(
                (r) =>
                  `<span class="reason-pill ${r.delta >= 0 ? "reason-pos" : "reason-neg"}">${signedPct(r.delta)} ${escapeHtml(r.text)}</span>`
              )
              .join("")}
          </div>`
        : "";

      const tagsHtml = (c.tag_labels || []).length
        ? `<div class="tag-row">${c.tag_labels.map((tl) => `<span class="mini-tag">${escapeHtml(tl)}</span>`).join("")}</div>`
        : "";

      const iconSrc = c.icon || c.fallback_icon || "";
      const fbSrc = c.fallback_icon || "";
      const primaryName = state.uiLang === "en" ? (c.name_en || c.display_name) : (c.display_name || c.name_my || c.name_cn);
      const secondaryName = state.uiLang === "en" ? getRarityLabel(c.rarity) : `${c.sub_name || c.name_en} · ${getRarityLabel(c.rarity)}`;
      const descText = state.uiLang === "en" ? (c.desc_en || c.desc_cn || t("no_desc")) : (c.desc_cn || c.desc_en || t("no_desc"));

      return `
        <article class="aug-card action-${c.action} rarity-${c.rarity}">
          <div class="card-top-bar">
            <span class="slot-tag">#${c.slot_number} ${escapeHtml(c.slot_label)} · ${slotStateBadge}</span>
            <span class="action-pill pill-${c.action}">${escapeHtml(c.action_label)}</span>
          </div>

          <div class="card-title-row">
            <div class="aug-icon-wrap">
              ${
                iconSrc
                  ? `<img class="aug-icon" src="${escapeHtml(iconSrc)}" onerror="if(this.dataset.fb && this.src!==this.dataset.fb){this.src=this.dataset.fb;}else{this.style.display='none';}" data-fb="${escapeHtml(fbSrc)}" alt="" />`
                  : `<span>◆</span>`
              }
            </div>
            <div class="aug-names">
              <div class="aug-name-en">${escapeHtml(primaryName)}</div>
              <div class="aug-name-cn">${escapeHtml(secondaryName)} ${c.low_sample ? `<span class="warn-text" style="font-size:11px">${t("low_sample")}</span>` : ""}</div>
            </div>
            <div class="tier-badge ${tierCls}">${escapeHtml(c.tier)}</div>
          </div>

          <div class="metrics-grid">
            <div class="metric-cell">
              <span class="metric-label">${t("wr_total")}</span>
              <span class="metric-val">${pct(c.final_score)}</span>
              <span class="metric-sub">${t("wr_base")} ${pct(c.base_score)} <span class="${modClass}">${c.modifier ? signedPct(c.modifier) : ""}</span></span>
            </div>

            <div class="metric-cell">
              <span class="metric-label">${t("rank_in_tier")}</span>
              <span class="metric-val">#${c.rank_in_rarity} <span style="font-size:12px;font-weight:500;color:var(--text-muted)">/ ${c.pool_size}</span></span>
              <span class="metric-sub">${t("top_pct_fmt", { p: c.top_percent, g: (c.games || 0).toLocaleString() })}</span>
            </div>

            <div class="metric-cell">
              <span class="metric-label">${t("beat_best_prob")}</span>
              <span class="metric-val ${c.prob_beat_best >= 0.12 ? "warn-text" : "pos-text"}">${pct(c.prob_beat_best || 0, 0)}</span>
              <span class="metric-sub">${t("upgrade_prob_fmt", { p: pct(c.prob_upgrade, 0) })}</span>
            </div>
          </div>

          ${reasonsHtml}
          ${aiNoteHtml}

          <div class="aug-desc">
            <div>${escapeHtml(descText)}</div>
            ${tagsHtml}
          </div>

          <div class="card-footer">
            <button class="btn btn-cyan btn-sm" onclick="markCardPicked('${c.id}')">${t("btn_mark_picked")}</button>
            <button class="btn btn-sm" onclick="openPicker('choice_slot', ${c.slot_index})">${t("btn_sim_swap")}</button>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderTopPools(pools) {
  const order = [
    ["prismatic", t("pool_pris"), "var(--rarity-prismatic)"],
    ["gold", t("pool_gold"), "var(--rarity-gold)"],
    ["silver", t("pool_silv"), "var(--rarity-silver)"],
  ];
  document.getElementById("topPoolsGrid").innerHTML = order
    .map(([key, label, color]) => {
      const list = pools[key] || [];
      return `
        <div class="pool-col">
          <h4 style="color:${color}">${label}</h4>
          ${list
            .map(
              (x, idx) => `
              <div class="pool-row">
                <span><strong>#${idx + 1}</strong> ${escapeHtml(state.uiLang === "en" ? x.name_en : (x.display_name || x.name_cn))} ${state.uiLang === "en" ? "" : `<span style="color:var(--text-muted)">(${escapeHtml(x.name_cn !== x.display_name ? x.name_cn : x.name_en)})</span>`}</span>
                <span class="${x.modifier > 0 ? "pos-text" : ""}" style="font-weight:700">${pct(x.final_score)}</span>
              </div>`
            )
            .join("")}
        </div>`;
    })
    .join("");
}

function renderItemIcon(it, sizeClass = "item-icon") {
  const src = it.icon || it.fallback_icon || "";
  const fb = it.fallback_icon || "";
  return `<img class="${sizeClass}" src="${escapeHtml(src)}" data-fb="${escapeHtml(fb)}" onerror="if(this.dataset.fb && this.src!==this.dataset.fb){this.src=this.dataset.fb;}else{this.style.visibility='hidden';}" title="${escapeHtml(it.display_name || it.name_cn || it.id)}" alt="${escapeHtml(it.display_name || it.name_cn || "")}" />`;
}

function renderItemAdvisor(ia, fallbackBuilds, hero, aiItemState = null) {
  const bandLabel =
    hero.band_used === "high" ? t("band_high_short") : hero.band_used === "mid" ? t("band_mid_short") : t("band_all_short");
  document.getElementById("heroBaseStatsHint").textContent =
    state.uiLang === "en" ? `${hero.name_en} · ${bandLabel}` : `${hero.name_en} (${hero.name_cn}) · ${bandLabel}`;

  const modeEl = document.getElementById("itemAdvisorMode");
  const styleEl = document.getElementById("itemLockedStyle");
  const diagEl = document.getElementById("itemDiagnostics");
  const aiBoxEl = document.getElementById("itemAiBox");
  const invEl = document.getElementById("itemInventoryBar");
  const bodyEl = document.getElementById("itemRecommendBody");

  if (!ia) {
    modeEl.textContent = t("item_mode_offline");
    modeEl.className = "advisor-mode-pill";
    styleEl.textContent = "";
    diagEl.innerHTML = "";
    aiBoxEl.classList.add("hidden");
    invEl.classList.add("hidden");
    bodyEl.innerHTML = "";
    renderCoreBuilds(fallbackBuilds || [], hero);
    return;
  }

  const isLive = ia.mode === "live";
  modeEl.textContent = isLive ? t("item_mode_live") : t("item_mode_offline");
  modeEl.className = isLive ? "advisor-mode-pill live" : "advisor-mode-pill";
  styleEl.textContent = ia.locked_style ? `${t("style_prefix")} ${ia.locked_style}` : "";

  // Threat & counter diagnostics strip
  const tp = ia.threat_profile || {};
  const diagChips = [
    `<span class="diag-badge threat-chip">AD ${pct(tp.enemy_ad_share || 0.5, 0)} / AP ${pct(tp.enemy_ap_share || 0.5, 0)}</span>`,
  ];
  for (const d of ia.diagnostics || []) {
    diagChips.push(
      `<span class="diag-badge diag-${escapeHtml(d.tone || "warn")}" title="${escapeHtml(d.detail || "")}">${escapeHtml(d.title)}</span>`
    );
  }
  diagEl.innerHTML = diagChips.join("");

  // Async AI item review callout
  if (aiItemState && aiItemState.status === "loading") {
    aiBoxEl.classList.remove("hidden");
    aiBoxEl.className = "ai-callout loading";
    aiBoxEl.innerHTML = t("ai_review_loading", { m: escapeHtml(aiItemState.model || "") });
  } else if (aiItemState && aiItemState.status === "ready" && aiItemState.data) {
    const ad = aiItemState.data;
    let overrideNote = "";
    if (ad.override_statistical && ad.recommended_item_id) {
      const ri = ad.recommended_item;
      if (ri && ri.display_name) {
        const gHint = ri.gold_hint
          ? `<span class="ai-override-gold ${ri.affordable_now ? "" : "need"}">${escapeHtml(ri.gold_hint)}</span>`
          : "";
        overrideNote = `<span class="ai-override-chip">${renderItemIcon(ri, "item-icon-xs")}<span>${t("ai_override_pick")} ${escapeHtml(ri.display_name)}</span>${gHint}</span>`;
      } else {
        overrideNote = `<span class="ai-override-pill">${t("ai_override_fmt", { id: escapeHtml(ad.recommended_item_id) })}</span>`;
      }
    }
    aiBoxEl.classList.remove("hidden");
    aiBoxEl.className = "ai-callout ready";
    aiBoxEl.innerHTML = `
      <div class="ai-callout-head">
        <span>🤖 <strong>${escapeHtml(ad.headline || t("ai_review_title"))}</strong> ${overrideNote}</span>
        <span class="ai-meta">${escapeHtml(aiItemState.model || "")} · ${aiItemState.latency_ms || 0}ms</span>
      </div>
      <div class="ai-callout-text">${escapeHtml(ad.reasoning || "")}</div>
      ${ad.macro_plan ? `<div class="ai-callout-macro">${t("ai_review_macro")}${escapeHtml(ad.macro_plan)}</div>` : ""}
    `;
  } else if (aiItemState && aiItemState.status === "error" && aiItemState.error) {
    aiBoxEl.classList.remove("hidden");
    aiBoxEl.className = "ai-callout error";
    aiBoxEl.innerHTML = `${t("ai_review_err")}${escapeHtml(aiItemState.error)}`;
  } else {
    aiBoxEl.classList.add("hidden");
  }

  // Live 6-slot inventory + current gold
  const inv = ia.inventory || [];
  if (isLive || ia.current_gold !== null) {
    invEl.classList.remove("hidden");
    const goldTxt = ia.current_gold !== null ? `💰 ${Number(ia.current_gold).toLocaleString()}g` : "";
    const statusTxt = ia.self_status?.is_dead
      ? t("dead_timer", { s: Math.ceil(ia.self_status.respawn_timer || 0) })
      : "";
    invEl.innerHTML = `
      <div class="inv-items">
        ${inv.length ? inv.map((it) => renderItemIcon(it, "item-icon-sm")).join("") : `<span class="sub-hint">${t("no_items_yet")}</span>`}
      </div>
      <div class="inv-gold">${goldTxt}<span class="sub-hint">${statusTxt}</span></div>
    `;
  } else {
    invEl.classList.add("hidden");
  }

  // Boots + Next Primary + Situational alternatives
  const parts = [];
  if (ia.boots && ia.boots.item) {
    const b = ia.boots.item;
    parts.push(`
      <div class="item-rec-row boots-row">
        ${renderItemIcon(b, "item-icon")}
        <div class="item-rec-info">
          <div class="item-rec-title">
            <span class="rec-tag tag-boots">${ia.boots.owned ? t("boot_owned") : t("boot_rec")}</span>
            <strong>${escapeHtml(b.display_name)}</strong>
            ${b.price_total ? `<span class="item-price">${b.price_total}g</span>` : ""}
          </div>
          <div class="item-rec-sub">${escapeHtml(ia.boots.reason || "")}</div>
        </div>
      </div>
    `);
  }

  if (ia.next_primary) {
    const np = ia.next_primary;
    const isAiPick =
      aiItemState?.status === "ready" &&
      aiItemState?.data?.recommended_item_id &&
      String(aiItemState.data.recommended_item_id) === String(np.id);
    parts.push(`
      <div class="item-rec-row primary-row ${np.is_destiny ? "destiny-glow" : ""}">
        ${renderItemIcon(np, "item-icon")}
        <div class="item-rec-info">
          <div class="item-rec-title">
            <span class="rec-tag tag-primary">${t("item_next_primary")}</span>
            <strong>${escapeHtml(np.display_name)}</strong>
            ${np.is_destiny ? `<span class="rec-tag tag-destiny">${t("item_destiny")} +${(np.destiny_lift * 100).toFixed(1)}%</span>` : ""}
            ${isAiPick ? `<span class="rec-tag tag-ai">${t("item_ai_agree")}</span>` : ""}
            ${np.win_rate ? `<span class="pos-text" style="font-size:11.5px;font-weight:700">${pct(np.win_rate)}</span>` : ""}
          </div>
          <div class="item-rec-sub">${escapeHtml((np.reasons || []).join(" · "))}</div>
          ${np.gold?.gold_hint ? `<div class="item-gold-hint ${np.gold.affordable_now ? "pos-text" : ""}">${escapeHtml(np.gold.gold_hint)}</div>` : ""}
        </div>
      </div>
    `);
  }

  for (const alt of ia.situational || []) {
    const isAiPick =
      aiItemState?.status === "ready" &&
      aiItemState?.data?.recommended_item_id &&
      String(aiItemState.data.recommended_item_id) === String(alt.id);
    parts.push(`
      <div class="item-rec-row alt-row ${alt.is_destiny ? "destiny-glow" : ""}">
        ${renderItemIcon(alt, "item-icon")}
        <div class="item-rec-info">
          <div class="item-rec-title">
            <span class="rec-tag tag-alt">${t("item_alt")}</span>
            <strong>${escapeHtml(alt.display_name)}</strong>
            ${alt.is_destiny ? `<span class="rec-tag tag-destiny">${t("item_destiny")}</span>` : ""}
            ${isAiPick ? `<span class="rec-tag tag-ai">${t("item_ai_pick")}</span>` : ""}
            ${alt.win_rate ? `<span style="font-size:11.5px;color:var(--text-muted)">${pct(alt.win_rate)}</span>` : ""}
          </div>
          <div class="item-rec-sub">${escapeHtml((alt.reasons || []).join(" · "))}</div>
          ${alt.gold?.gold_hint ? `<div class="item-gold-hint">${escapeHtml(alt.gold.gold_hint)}</div>` : ""}
        </div>
      </div>
    `);
  }

  bodyEl.innerHTML = parts.join("");
  renderCoreBuilds(ia.core_routes || fallbackBuilds || [], hero);

  // Subtle fountain buy-ready & AI-override visual flash (+ optional chime)
  let shouldFlash = false;
  if (isLive && ia.self_status?.is_dead && ia.next_primary?.gold?.affordable_now) {
    const buyKey = `buy:${ia.next_primary.id}:${ia.self_status.scores?.deaths || 0}`;
    if (buyKey !== state.lastBuyAlertKey) {
      state.lastBuyAlertKey = buyKey;
      shouldFlash = true;
    }
  }
  if (
    aiItemState?.status === "ready" &&
    aiItemState?.data?.override_statistical &&
    aiItemState.fingerprint &&
    aiItemState.fingerprint !== state.lastAiOverrideFp
  ) {
    if (state.lastAiOverrideFp !== "") {
      shouldFlash = true;
    }
    state.lastAiOverrideFp = aiItemState.fingerprint;
  }
  if (shouldFlash) {
    triggerItemCardAlert();
  }
}

function triggerItemCardAlert() {
  const card = document.getElementById("itemAdvisorCard");
  if (card) {
    card.classList.remove("buy-alert-flash");
    void card.offsetWidth;
    card.classList.add("buy-alert-flash");
  }
  if (state.voiceEnabled && state.audioUnlocked) {
    playChime();
  }
}

function renderCoreBuilds(builds, hero) {
  const container = document.getElementById("coreBuildsList");
  if (!builds.length) {
    container.innerHTML = `<div class="sub-hint">${t("no_builds")}</div>`;
    return;
  }
  container.innerHTML = builds
    .map(
      (b) => `
      <div class="build-row ${b.is_locked ? "locked-route" : ""}">
        <div class="build-items">
          ${(b.items || [])
            .map((it) => renderItemIcon(it, "item-icon-sm"))
            .join('<span style="color:var(--text-muted)">→</span>')}
          ${b.is_locked ? `<span class="rec-tag tag-locked">${t("item_locked")}</span>` : ""}
        </div>
        <div style="text-align:right">
          <div style="font-weight:800; color:#34d399; font-size:13px">${pct(b.win_rate)} ${t("item_wr_suffix")}</div>
          <div style="font-size:11px; color:var(--text-muted)">${escapeHtml(b.style_label || "")} · ${t("item_pick_prefix")} ${pct(b.pick_rate)}</div>
        </div>
      </div>`
    )
    .join("");
}

/* ---------------- AI Settings Modal ---------------- */

function formatUsd(val) {
  const n = Number(val || 0);
  return n < 0.01 ? n.toFixed(4) : n.toFixed(3);
}

function renderAiUsageStats(usage, monthly = null) {
  const el = document.getElementById("aiUsageStats");
  if (!el || !usage) return;
  const lines = [
    t("ai_usage_line", {
      req: Number(usage.requests || 0).toLocaleString(),
      hits: Number(usage.cache_hits || 0).toLocaleString(),
      tin: Number(usage.input_tokens || 0).toLocaleString(),
      tout: Number(usage.output_tokens || 0).toLocaleString(),
      usd: formatUsd(usage.estimated_usd),
    }),
  ];
  if (monthly && monthly.month) {
    lines.push(
      t("ai_usage_month_line", {
        m: monthly.month,
        req: Number(monthly.requests || 0).toLocaleString(),
        hits: Number(monthly.cache_hits || 0).toLocaleString(),
        usd: formatUsd(monthly.estimated_usd),
      })
    );
  }
  el.textContent = lines.join("\n");
}

function updateAiKeyFieldVisibility(provider, cfg = state.aiConfig) {
  const keyField = document.getElementById("aiKeyField");
  const hintEl = document.getElementById("aiKeyStatusHint");
  const isOllama = provider === "ollama";
  if (keyField) {
    keyField.style.opacity = isOllama ? "0.55" : "";
  }
  const keyInp = document.getElementById("inpAiApiKey");
  const clearBtn = document.getElementById("btnAiClearKey");
  if (keyInp) keyInp.disabled = isOllama;
  if (clearBtn) clearBtn.disabled = isOllama;
  if (hintEl) {
    if (isOllama) {
      hintEl.textContent = t("ai_local_no_key");
    } else if (cfg?.has_api_key) {
      hintEl.textContent =
        state.uiLang === "en"
          ? `✅ Saved key: ${cfg.api_key_masked} (local only, gitignored)`
          : `✅ 已保存 Key：${cfg.api_key_masked}（仅存于本地，不上传 Git）`;
    } else {
      hintEl.textContent = t("ai_no_key");
    }
  }
}

async function refreshOllamaModels(currentModel = "") {
  const baseUrl = (document.getElementById("inpAiBaseUrl")?.value || "").trim();
  try {
    const qs = baseUrl ? `?base_url=${encodeURIComponent(baseUrl)}` : "";
    const resp = await fetch(`/api/ai/ollama/models${qs}`);
    if (!resp.ok) return;
    const data = await resp.json();
    const installed = Array.isArray(data?.models) ? data.models : [];
    if (!installed.length) return;
    if (document.getElementById("selAiProvider")?.value !== "ollama") return;
    const presets = state.aiConfig?.presets?.ollama || ["qwen3:8b", "qwen3.5:9b", "qwen2.5:7b"];
    const merged = [...installed, ...presets.filter((m) => !installed.includes(m))];
    const sel = document.getElementById("selAiModelPreset");
    if (!sel) return;
    sel.innerHTML = merged
      .map((m) => {
        const tag = installed.includes(m) ? " (installed)" : "";
        return `<option value="${escapeHtml(m)}">${escapeHtml(m + tag)}</option>`;
      })
      .join("");
    const target = currentModel || document.getElementById("inpAiModel")?.value || installed[0];
    if (merged.includes(target)) {
      sel.value = target;
    }
  } catch (_) {
    // ignore unreachable local Ollama during modal open
  }
}

function populateAiModelPresets(provider, currentModel = "") {
  const presets = state.aiConfig?.presets || {
    ollama: ["qwen3:8b", "qwen3.5:9b", "qwen2.5:7b"],
    gemini: ["gemini-3.5-flash-lite", "gemini-helium", "gemini-4-neon"],
    openai_compatible: ["deepseek-chat", "gpt-4o-mini"],
  };
  const list = presets[provider] || presets.ollama || presets.gemini || [];
  const sel = document.getElementById("selAiModelPreset");
  sel.innerHTML = list.map((m) => `<option value="${escapeHtml(m)}">${escapeHtml(m)}</option>`).join("");
  if (list.includes(currentModel)) {
    sel.value = currentModel;
  }
  const baseInp = document.getElementById("inpAiBaseUrl");
  if (provider === "ollama") {
    baseInp.placeholder = "留空默认 http://127.0.0.1:11434";
  } else if (provider === "gemini") {
    baseInp.placeholder = "留空默认 https://generativelanguage.googleapis.com/v1beta";
  } else {
    baseInp.placeholder = "例如 https://api.deepseek.com/v1 或 http://127.0.0.1:1234/v1";
  }
  updateAiKeyFieldVisibility(provider);
}

async function openAiModal() {
  state.clearKeyOnSave = false;
  document.getElementById("aiTestResult").classList.add("hidden");
  document.getElementById("inpAiApiKey").value = "";
  try {
    const resp = await fetch("/api/ai/config");
    const cfg = await resp.json();
    state.aiConfig = cfg;
    const provider = cfg.provider || "gemini";
    document.getElementById("chkAiEnabled").checked = Boolean(cfg.enabled);
    document.getElementById("selAiProvider").value = provider;
    populateAiModelPresets(provider, cfg.model || "");
    document.getElementById("inpAiModel").value = cfg.model || (provider === "ollama" ? "qwen3:8b" : "gemini-3.5-flash-lite");
    document.getElementById("inpAiBaseUrl").value = cfg.base_url || "";
    const augModeSel = document.getElementById("selAiAugmentMode");
    if (augModeSel) augModeSel.value = cfg.augment_auto_mode || "smart";
    renderAiUsageStats(cfg.usage || {}, cfg.monthly_usage || null);
    updateAiKeyFieldVisibility(provider, cfg);
    if (provider === "ollama") {
      refreshOllamaModels(cfg.model || "");
    }
  } catch (err) {
    showToast(`${err.message}`);
  }
  document.getElementById("aiModal").classList.remove("hidden");
}

function closeAiModal() {
  document.getElementById("aiModal").classList.add("hidden");
}

async function testAiConnection() {
  const resBox = document.getElementById("aiTestResult");
  resBox.classList.remove("hidden");
  resBox.className = "ai-test-result loading";
  resBox.textContent = t("ai_testing");

  const payload = {
    provider: document.getElementById("selAiProvider").value,
    model: document.getElementById("inpAiModel").value.trim(),
    base_url: document.getElementById("inpAiBaseUrl").value.trim(),
  };
  const keyVal = document.getElementById("inpAiApiKey").value.trim();
  if (keyVal) payload.api_key = keyVal;

  try {
    const res = await apiPost("/api/ai/test", payload);
    if (res.ok) {
      resBox.className = "ai-test-result ok";
      resBox.textContent = t("ai_test_ok", { m: res.model, ms: res.latency_ms, msg: res.message });
    } else {
      resBox.className = "ai-test-result err";
      resBox.textContent = t("ai_test_err", { msg: res.message || "Failed" });
    }
  } catch (err) {
    resBox.className = "ai-test-result err";
    resBox.textContent = t("ai_test_err", { msg: err.message });
  }
}

async function saveAiConfig() {
  const augModeSel = document.getElementById("selAiAugmentMode");
  const payload = {
    enabled: document.getElementById("chkAiEnabled").checked,
    provider: document.getElementById("selAiProvider").value,
    model: document.getElementById("inpAiModel").value.trim(),
    base_url: document.getElementById("inpAiBaseUrl").value.trim(),
    augment_auto_mode: augModeSel ? augModeSel.value : "smart",
    clear_api_key: state.clearKeyOnSave,
  };
  const keyVal = document.getElementById("inpAiApiKey").value.trim();
  if (keyVal) payload.api_key = keyVal;

  try {
    const res = await apiPost("/api/ai/config", payload);
    state.aiConfig = res.config;
    state.clearKeyOnSave = false;
    renderSnapshot(res.snapshot);
    closeAiModal();
    showToast(res.config.ready ? t("ai_saved_on") : t("ai_saved"));
  } catch (err) {
    showToast(`${err.message}`);
  }
}

async function triggerAiAnalyze(scope) {
  try {
    const res = await apiPost("/api/ai/analyze", { scope, force: true });
    renderSnapshot(res.snapshot);
    showToast(t("ai_submitted"));
  } catch (err) {
    showToast(err.message || t("ai_no_key"), 3500);
    openAiModal();
  }
}

/* ---------------- Actions & Modal Picker ---------------- */

async function updateBackendState(patch) {
  try {
    const snap = await apiPost("/api/state", patch);
    renderSnapshot(snap);
  } catch (err) {
    showToast(`更新失败: ${err.message}`);
  }
}

async function toggleSlotRerolled(slotIdx) {
  const cur = [...(state.snapshot?.round_state?.slot_rerolled || [])];
  if (slotIdx < cur.length) {
    cur[slotIdx] = !cur[slotIdx];
    await updateBackendState({ slot_rerolled: cur });
  }
}

async function setMyHero(heroId) {
  await updateBackendState({ my_hero_id: heroId });
}

async function removeTeamSlot(side, idx) {
  const cur = state.snapshot?.state || {};
  if (side === "ally") {
    const next = [...(cur.ally_ids || [])];
    next.splice(idx, 1);
    await updateBackendState({ ally_ids: next });
  } else {
    const next = [...(cur.enemy_ids || [])];
    next.splice(idx, 1);
    await updateBackendState({ enemy_ids: next });
  }
}

async function markCardPicked(augId) {
  try {
    const snap = await apiPost("/api/pick", { augment_id: augId, clear_choices: false });
    renderSnapshot(snap);
    const aug = state.augById[augId];
    showToast(`已记录本局海克斯: ${aug ? aug.name_en : augId}`);
  } catch (err) {
    showToast(`记录失败: ${err.message}`);
  }
}

async function removePicked(augId) {
  const cur = state.snapshot?.state?.picked_augment_ids || [];
  await updateBackendState({ picked_augment_ids: cur.filter((x) => x !== augId) });
}

function openPicker(kind, slotIndex = 0) {
  state.pickerMode = { kind, slotIndex, rarity: "all" };
  const modal = document.getElementById("pickerModal");
  const titleEl = document.getElementById("pickerTitle");
  const rarityBar = document.getElementById("pickerRarityFilters");
  const input = document.getElementById("pickerSearchInput");

  const isHero = kind === "my_hero" || kind === "ally" || kind === "enemy";
  const isEn = state.uiLang === "en";
  titleEl.textContent =
    kind === "my_hero"
      ? (isEn ? "Select Your Champion" : "选择你的英雄 (My Champion)")
      : kind === "ally"
      ? (isEn ? `Select Ally #${slotIndex + 2}` : `选择己方队友 #${slotIndex + 2}`)
      : kind === "enemy"
      ? (isEn ? `Select Enemy #${slotIndex + 1}` : `选择敌方英雄 #${slotIndex + 1}`)
      : kind === "picked"
      ? (isEn ? "Add Picked Augment" : "手动补录本局已拿海克斯")
      : (isEn ? `Swap Augment Slot #${slotIndex + 1}` : `选择候选海克斯卡槽 #${slotIndex + 1}`);

  rarityBar.classList.toggle("hidden", isHero);
  document.querySelectorAll("#pickerRarityFilters button").forEach((b) => {
    b.classList.toggle("active", b.dataset.rarity === "all");
  });

  input.value = "";
  modal.classList.remove("hidden");
  renderPickerItems();
  setTimeout(() => input.focus(), 30);
}

function closePicker() {
  document.getElementById("pickerModal").classList.add("hidden");
  state.pickerMode = null;
}

function renderPickerItems() {
  const mode = state.pickerMode;
  if (!mode) return;
  const q = document.getElementById("pickerSearchInput").value.trim().toLowerCase();
  const grid = document.getElementById("pickerGrid");
  const isHero = mode.kind === "my_hero" || mode.kind === "ally" || mode.kind === "enemy";

  if (isHero) {
    const items = state.catalog.heroes.filter((h) => {
      if (!q) return true;
      return (
        h.name_en.toLowerCase().includes(q) ||
        h.alias.toLowerCase().includes(q) ||
        h.name_cn.includes(q) ||
        (h.keywords || "").toLowerCase().includes(q)
      );
    });
    grid.innerHTML = items
      .map(
        (h) => `
        <button class="picker-item" onclick="onPickItem('${h.id}')">
          <img src="${escapeHtml(h.icon)}" alt="" loading="lazy" />
          <div>
            <div style="font-weight:700; font-size:13px">${escapeHtml(h.name_en)} <span class="dmg-pill dmg-${h.damage_type}">${h.damage_type}</span></div>
            <div style="font-size:11.5px; color:var(--text-muted)">${state.uiLang === "en" ? `WR ${pct(h.win_rate)}` : `${escapeHtml(h.name_cn)} · ${pct(h.win_rate)}`}</div>
          </div>
        </button>`
      )
      .join("");
  } else {
    const items = state.catalog.augments.filter((a) => {
      if (mode.rarity !== "all" && a.rarity !== mode.rarity) return false;
      if (!q) return a.in_current_stats;
      return (
        a.name_en.toLowerCase().includes(q) ||
        a.name_cn.toLowerCase().includes(q) ||
        (a.name_my || "").toLowerCase().includes(q) ||
        (a.name_tw || "").toLowerCase().includes(q) ||
        (a.tag_labels || []).some((t) => t.includes(q)) ||
        (a.tag_labels_en || []).some((t) => t.toLowerCase().includes(q))
      );
    });
    grid.innerHTML = items
      .slice(0, 180)
      .map(
        (a) => `
        <button class="picker-item" onclick="onPickItem('${a.id}')">
          <img src="${escapeHtml(a.icon || a.fallback_icon)}" onerror="this.style.display='none'" alt="" loading="lazy" />
          <div>
            <div style="font-weight:700; font-size:13px">${escapeHtml(state.uiLang === "en" ? a.name_en : (a.name_my || a.name_cn))} ${state.uiLang !== "en" && a.name_my && a.name_my !== a.name_cn ? `<span style="color:var(--text-muted);font-weight:400">(国服: ${escapeHtml(a.name_cn)})</span>` : ""}</div>
            <div style="font-size:11.5px; color:var(--text-muted)">${state.uiLang === "en" ? getRarityLabel(a.rarity) : `${escapeHtml(a.name_en)} · ${getRarityLabel(a.rarity)}`}</div>
          </div>
        </button>`
      )
      .join("");
  }
}

async function onPickItem(id) {
  const mode = state.pickerMode;
  if (!mode) return;
  const cur = state.snapshot?.state || {};
  closePicker();

  if (mode.kind === "my_hero") {
    await updateBackendState({ my_hero_id: id });
  } else if (mode.kind === "ally") {
    const next = [...(cur.ally_ids || [])];
    if (mode.slotIndex < next.length) next[mode.slotIndex] = id;
    else next.push(id);
    await updateBackendState({ ally_ids: next });
  } else if (mode.kind === "enemy") {
    const next = [...(cur.enemy_ids || [])];
    if (mode.slotIndex < next.length) next[mode.slotIndex] = id;
    else next.push(id);
    await updateBackendState({ enemy_ids: next });
  } else if (mode.kind === "picked") {
    await markCardPicked(id);
  } else if (mode.kind === "choice_slot") {
    const next = [...(cur.choice_augment_ids || [])];
    const curRolled = [...(state.snapshot?.round_state?.slot_rerolled || [false, false, false])];
    while (next.length < 3 && mode.slotIndex >= next.length) {
      next.push(id);
    }
    next[mode.slotIndex] = id;
    // If simulating replacing one slot, keep existing slot_rerolled flags!
    await updateBackendState({ choice_augment_ids: next, slot_rerolled: curRolled });
  }
}

/* ---------------- Image Upload / Clipboard Paste / Live Poll ---------------- */

async function uploadImageFile(file) {
  if (!file) return;
  showToast("正在使用 RapidOCR 识别截图中的海克斯...");
  const fd = new FormData();
  fd.append("file", file);
  try {
    const resp = await fetch("/api/vision/upload", { method: "POST", body: fd });
    const data = await resp.json();
    renderSnapshot(data.snapshot);
    const matched = data.scan?.matched_ids || [];
    if (matched.length) {
      showToast(`识别成功：共认出 ${matched.length} 张海克斯卡片！`);
    } else {
      showToast(`未认出海克斯三选一 (读到文字: ${(data.scan?.raw_texts || []).slice(0, 4).join(", ") || "无"})`, 4000);
    }
  } catch (err) {
    showToast(`截图识别失败: ${err.message}`);
  }
}

async function init() {
  const catResp = await fetch("/api/catalog");
  state.catalog = await catResp.json();
  state.catalogVersion = state.catalog.catalog_version || 1;
  state.heroById = Object.fromEntries(state.catalog.heroes.map((h) => [h.id, h]));
  state.augById = Object.fromEntries(state.catalog.augments.map((a) => [a.id, a]));

  const monSel = document.getElementById("selMonitor");
  monSel.innerHTML = (state.catalog.monitors || [])
    .map((m) => `<option value="${m.index}">${escapeHtml(m.label)}</option>`)
    .join("");

  const stResp = await fetch("/api/state");
  let initialSnap = await stResp.json();

  // Support `?lang=en` / `?lang=zh` shareable links for US colleagues!
  const urlLang = new URLSearchParams(window.location.search).get("lang");
  if (urlLang === "en" || urlLang === "zh") {
    applyStaticI18n(urlLang);
    if (initialSnap?.settings?.ui_lang !== urlLang) {
      try {
        initialSnap = await apiPost("/api/state", { ui_lang: urlLang });
      } catch (_) {}
    }
  } else {
    applyStaticI18n(initialSnap?.settings?.ui_lang === "en" ? "en" : "zh");
  }

  renderSnapshot(initialSnap);

  document.querySelectorAll("#langSwitch button").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const nextLang = btn.dataset.lang === "en" ? "en" : "zh";
      applyStaticI18n(nextLang);
      await updateBackendState({ ui_lang: nextLang });
      showToast(nextLang === "en" ? "Switched to English UI" : "已切换为中文界面");
    });
  });

  // Voice TTS toggle, VTuber voice selector, live fallback & offline pack builder
  document.getElementById("chkVoiceTts").addEventListener("change", (e) => {
    state.voiceEnabled = e.target.checked;
    if (state.voiceEnabled) {
      speakCue("语音播报已开启", true, { action_text: "语音播报已开启" });
    } else {
      stopCurrentSpeech();
    }
  });

  const btnVoicePicker = document.getElementById("btnVoicePicker");
  const voicePickerMenu = document.getElementById("voicePickerMenu");
  if (btnVoicePicker && voicePickerMenu) {
    btnVoicePicker.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = voicePickerMenu.classList.contains("hidden");
      voicePickerMenu.classList.toggle("hidden", !willOpen);
      btnVoicePicker.setAttribute("aria-expanded", String(willOpen));
    });
    voicePickerMenu.addEventListener("click", async (e) => {
      const opt = e.target.closest(".voice-option");
      if (!opt) return;
      const nextVid = opt.dataset.voiceId;
      closeVoicePicker();
      if (!nextVid) return;
      state.audioUnlocked = true;
      await updateBackendState({ voice_id: nextVid });
      const vObj = (state.snapshot?.voice_status?.voices || []).find((v) => v.id === nextVid);
      const cue = state.snapshot?.evaluation?.voice_cue || vObj?.preview_text || "全自动语音播报已激活";
      const parts = state.snapshot?.evaluation?.voice_parts || null;
      speakCue(cue, true, parts);
      showToast(`已切换声线：${vObj ? vObj.name : nextVid}`);
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#voicePicker")) {
        closeVoicePicker();
      }
    });
  }

  document.getElementById("selVoiceSpeed").addEventListener("change", async (e) => {
    const spd = Number(e.target.value) || 1.0;
    state.voiceSpeed = spd;
    state.audioUnlocked = true;
    await updateBackendState({ voice_speed: spd });
    const ev = state.snapshot?.evaluation || {};
    const cue = ev.voice_cue || "全自动语音播报已激活";
    speakCue(cue, true, ev.voice_parts || { action_text: cue });
    showToast(`语速已调整为 ${spd}x`);
  });

  document.getElementById("chkLiveTts").addEventListener("change", (e) => {
    updateBackendState({ live_tts_fallback: e.target.checked });
  });

  document.getElementById("btnBuildVoicePack").addEventListener("click", async () => {
    const job = state.snapshot?.voice_status?.build_job || {};
    if (job.running) {
      try {
        const res = await apiPost("/api/voice/stop-build", {});
        renderSnapshot(res.snapshot);
      } catch (err) {
        showToast(`停止失败: ${err.message}`);
      }
      return;
    }
    const vid = state.voiceId;
    if (!vid || vid === "browser") {
      showToast("请先在下拉框选择一个 VTuber 声线");
      return;
    }
    try {
      const res = await apiPost("/api/voice/build-pack", { voice_id: vid, mode: "full" });
      renderSnapshot(res.snapshot);
      showToast("已启动本地 RTX 4070 离线语音包生成，可继续正常使用副屏！", 3800);
    } catch (err) {
      showToast(`启动生成失败: ${err.message}`, 4200);
    }
  });

  document.getElementById("btnTestVoice").addEventListener("click", () => {
    state.audioUnlocked = true;
    const ev = state.snapshot?.evaluation || {};
    const cue = ev.voice_cue || "全自动语音播报已激活";
    const displayCue = ev.styled_voice_cue || cue;
    speakCue(cue, true, ev.voice_parts || { action_text: cue });
    showToast(`正在语音播报：「${displayCue}」`);
  });

  document.getElementById("btnSyncData").addEventListener("click", async (e) => {
    const force = Boolean(e.shiftKey);
    const btn = document.getElementById("btnSyncData");
    state.manualSyncInFlight = true;
    btn.disabled = true;
    btn.textContent = "⏳ 检查中...";
    showToast(force ? "正在强制全量拉取上游数据..." : "正在极速增量检查最新统计与词库...");
    try {
      const res = await apiPost("/api/data/sync", { force });
      if (res.sync?.changed || force) {
        await refreshCatalog();
      }
      renderSnapshot(res.snapshot);
      const msg = res.sync?.summary || "数据检查完成";
      showToast(res.sync?.changed ? `✅ ${msg}` : `✓ ${msg}`, 4200);
    } catch (err) {
      showToast(`检查更新失败: ${err.message}`, 4200);
    } finally {
      state.manualSyncInFlight = false;
      btn.disabled = false;
      btn.textContent = "🔄 检查更新";
    }
  });

  document.getElementById("btnResetSlots").addEventListener("click", () => {
    const n = (state.snapshot?.state?.choice_augment_ids || []).length || 3;
    updateBackendState({ slot_rerolled: Array(n).fill(false) });
  });

  document.querySelectorAll("#bandButtons button").forEach((btn) => {
    btn.addEventListener("click", () => updateBackendState({ band: btn.dataset.band }));
  });
  document.getElementById("chkAutoSync").addEventListener("change", (e) => {
    updateBackendState({ auto_sync_game: e.target.checked });
  });
  document.getElementById("chkAutoOcr").addEventListener("change", (e) => {
    updateBackendState({ auto_ocr: e.target.checked });
  });
  document.getElementById("chkAutoRecordPick").addEventListener("change", (e) => {
    updateBackendState({ auto_record_pick: e.target.checked });
  });
  document.getElementById("chkMonitorFallback").addEventListener("change", (e) => {
    updateBackendState({ scan_monitor_fallback: e.target.checked });
  });
  monSel.addEventListener("change", (e) => {
    updateBackendState({ monitor_index: Number(e.target.value) });
  });

  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const snap = await apiPost(`/api/preset/${btn.dataset.preset}`);
      renderSnapshot(snap);
      showToast(`已切换至预设场景：${btn.textContent}`);
    });
  });

  document.getElementById("btnScanNow").addEventListener("click", async () => {
    showToast("正在扫描主屏...");
    try {
      const res = await apiPost("/api/vision/scan-now");
      renderSnapshot(res.snapshot);
      const n = (res.scan?.matched_ids || []).length;
      showToast(n ? `扫描成功：识别到 ${n} 张海克斯！` : `屏幕未检测到三选一 (${res.scan?.mode || "无"})`);
    } catch (err) {
      showToast(`扫屏失败: ${err.message}`);
    }
  });

  document.getElementById("fileUploadInput").addEventListener("change", (e) => {
    if (e.target.files?.[0]) uploadImageFile(e.target.files[0]);
    e.target.value = "";
  });

  window.addEventListener("paste", (e) => {
    const items = e.clipboardData?.items || [];
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        uploadImageFile(item.getAsFile());
        break;
      }
    }
  });

  document.getElementById("btnClearPicked").addEventListener("click", () => {
    updateBackendState({ picked_augment_ids: [] });
  });
  document.getElementById("btnClearEnemies").addEventListener("click", () => {
    updateBackendState({ enemy_ids: [] });
  });
  document.getElementById("btnAddPicked").addEventListener("click", () => openPicker("picked", 0));
  document.getElementById("btnEditAllChoices").addEventListener("click", () => openPicker("choice_slot", 0));

  document.getElementById("btnCloseModal").addEventListener("click", closePicker);
  document.getElementById("pickerModal").addEventListener("click", (e) => {
    if (e.target.id === "pickerModal") closePicker();
  });

  document.getElementById("btnAiSettings").addEventListener("click", openAiModal);
  document.getElementById("btnCloseAiModal").addEventListener("click", closeAiModal);
  document.getElementById("aiModal").addEventListener("click", (e) => {
    if (e.target.id === "aiModal") closeAiModal();
  });
  document.getElementById("selAiProvider").addEventListener("change", (e) => {
    const provider = e.target.value;
    populateAiModelPresets(provider, "");
    const firstPreset = document.getElementById("selAiModelPreset").value;
    if (firstPreset) document.getElementById("inpAiModel").value = firstPreset;
    if (provider === "ollama") {
      refreshOllamaModels(firstPreset || "");
    }
  });
  document.getElementById("selAiModelPreset").addEventListener("change", (e) => {
    document.getElementById("inpAiModel").value = e.target.value;
  });
  document.getElementById("inpAiApiKey").addEventListener("input", (e) => {
    if (e.target.value.trim()) {
      document.getElementById("chkAiEnabled").checked = true;
    }
  });
  document.getElementById("btnAiClearKey").addEventListener("click", () => {
    state.clearKeyOnSave = true;
    document.getElementById("inpAiApiKey").value = "";
    document.getElementById("aiKeyStatusHint").textContent = "将在保存时清除已存储的 API Key";
  });
  document.getElementById("btnAiTest").addEventListener("click", testAiConnection);
  document.getElementById("btnAiSave").addEventListener("click", saveAiConfig);
  document.getElementById("btnAiAnalyzeItems").addEventListener("click", () => triggerAiAnalyze("items"));
  document.getElementById("btnAiAnalyzeAugs").addEventListener("click", () => triggerAiAnalyze("augments"));
  document.getElementById("pickerSearchInput").addEventListener("input", renderPickerItems);
  document.querySelectorAll("#pickerRarityFilters button").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (!state.pickerMode) return;
      state.pickerMode.rarity = btn.dataset.rarity;
      document.querySelectorAll("#pickerRarityFilters button").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      renderPickerItems();
    });
  });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closePicker();
      closeAiModal();
      closeVoicePicker();
    }
  });

  // Fast 450ms lightweight version polling for instant second-monitor reaction
  setInterval(async () => {
    try {
      const building = Boolean(state.snapshot?.voice_status?.build_job?.running);
      if (building) {
        const vr = await fetch("/api/voices");
        if (vr.ok) {
          const vs = await vr.json();
          if (state.snapshot) state.snapshot.voice_status = vs;
          renderVoiceControls(vs);
        }
      }
      const r = await fetch(`/api/state?since_version=${state.version}`);
      if (r.ok) {
        const data = await r.json();
        if (!data.unchanged) renderSnapshot(data);
      }
    } catch (_) {
      // ignore transient network error
    }
  }, 450);
}

init();
