/* HexCoach Second-Monitor Zero-Touch Automated Frontend */

const state = {
  catalog: { heroes: [], augments: [], monitors: [] },
  catalogVersion: 0,
  heroById: {},
  augById: {},
  snapshot: null,
  version: 0,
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
};

const RARITY_LABELS = {
  silver: "白银 Silver",
  gold: "黄金 Gold",
  prismatic: "棱彩 Prismatic",
};

const SLOT_SHORT_NAMES = ["左槽", "中槽", "右槽", "四槽"];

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
  return ` · ${m[2]}-${m[3]} 快照`;
}

function formatRelativeTime(epochSec) {
  const ts = Number(epochSec || 0);
  if (!ts || ts <= 0) return "启动后自动巡检";
  const diff = Math.max(0, Date.now() / 1000 - ts);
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
    utter.lang = "zh-CN";
    utter.rate = Math.min(1.5, Math.max(0.7, (state.voiceSpeed || 1.0) * 1.05));
    utter.pitch = 1.02;
    const voices = window.speechSynthesis.getVoices() || [];
    const zhVoice = voices.find((v) => v.lang && v.lang.toLowerCase().startsWith("zh"));
    if (zhVoice) utter.voice = zhVoice;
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
  if (vid === "browser") {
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

  const sel = document.getElementById("selVoice");
  if (sel) {
    const voices = vs.voices || [];
    const signature = voices
      .map((v) => `${v.id}:${v.actions_ready}/${v.augments_ready}`)
      .join("|");
    if (sel.dataset.sig !== signature) {
      sel.dataset.sig = signature;
      sel.innerHTML = voices
        .map((v) => {
          const cov =
            v.id === "browser"
              ? ""
              : v.ready
              ? ` (${v.actions_ready}词+${v.augments_ready}卡)`
              : " (未生成)";
          return `<option value="${escapeHtml(v.id)}">${escapeHtml(v.badge || "")} ${escapeHtml(v.name)}${cov}</option>`;
        })
        .join("");
    }
    sel.value = state.voiceId;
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
        btn.textContent = "未装本地TTS";
      } else if (state.voiceId === "browser") {
        btn.textContent = "🎙️ 选择主播后生成";
      } else if (curVoice && curVoice.augments_total > 0 && curVoice.augments_ready >= curVoice.augments_total && curVoice.actions_ready >= curVoice.actions_total) {
        btn.textContent = "✅ 语音包已满配";
      } else {
        btn.textContent = "🎙️ 生成全量语音包";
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

  const matchesM = ds.matches ? (ds.matches / 1e6).toFixed(1) : "?";
  const snapDateTxt = formatSnapshotDate(ds.snapshot_at);
  const checkedTxt = formatRelativeTime(ds.last_checked_at);
  const intervalHrs = ds.auto_interval_hours || 6;
  const syncTail = ds.syncing
    ? " · ⏳ 正在后台同步新数据..."
    : ds.last_check_result === "error"
    ? " · ⚠️ 上次检查网络失败(使用本地缓存)"
    : ` · 检查于 ${checkedTxt} (闲时每${intervalHrs}h热更)`;
  document.getElementById("datasetMeta").textContent =
    `版本 ${ds.patch || "?"} (#${ds.seq || "?"}) · ${matchesM}M 对局样本${snapDateTxt}${syncTail}`;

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
    syncBtn.textContent = ds.syncing ? "⏳ 同步中..." : "🔄 检查更新";
  }

  // Status pills
  const gs = snap.game_status || {};
  const gDot = document.getElementById("gameStatusDot");
  const gTxt = document.getElementById("gameStatusText");
  const locTag = gs.locale ? ` · ${gs.region || ""}/${gs.locale}` : "";
  if (gs.connected && gs.phase === "InGame") {
    gDot.className = "dot live";
    gTxt.textContent = `对局实时同步中 (${gs.source}${locTag})`;
  } else if (gs.connected && gs.phase === "ChampSelect") {
    gDot.className = "dot warn";
    gTxt.textContent = `选英雄阶段 (LCU${locTag})`;
  } else if (gs.connected) {
    gDot.className = "dot warn";
    gTxt.textContent = `客户端在线 (${gs.phase}${locTag})`;
  } else {
    gDot.className = "dot";
    gTxt.textContent = `等待游戏开局 (开局自动接管)`;
  }

  const os = snap.ocr_status || {};
  const oDot = document.getElementById("ocrStatusDot");
  const oTxt = document.getElementById("ocrStatusText");
  if (os.last_mode === "black_fullscreen") {
    oDot.className = "dot warn";
    oTxt.textContent = `⚠️ 截到黑屏：请在游戏视频设置改为无边框(Borderless)`;
  } else if (os.window_found) {
    oDot.className = "dot live";
    oTxt.textContent = `主屏已锁定 0.45s 跟刷 (${os.last_mode || "监控中"})`;
  } else if (snap.settings?.scan_monitor_fallback) {
    oDot.className = "dot warn";
    oTxt.textContent = `全屏兜底监控 #${snap.settings.monitor_index}`;
  } else {
    oDot.className = "dot";
    oTxt.textContent = os.last_raw_texts?.length
      ? `最近识别: ${os.last_raw_texts.slice(0, 3).join(" / ")}`
      : "游戏启动后自动认牌";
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
  document.getElementById("roundBadgeText").textContent = `第 ${rs.round_number || 1} 轮卡槽`;
  document.getElementById("slotRerollButtons").innerHTML = slotUsed
    .map(
      (used, idx) => `
      <button class="${used ? "" : "active"}" onclick="toggleSlotRerolled(${idx})" title="点击模拟切换该卡槽是否已刷过">
        ${SLOT_SHORT_NAMES[idx] || "#" + (idx + 1)}: ${used ? "已刷" : "可刷"}
      </button>`
    )
    .join("");

  // Live selection badge
  const selBadge = document.getElementById("liveSelectionBadge");
  if (rs.selection_active) {
    selBadge.textContent = `🟢 正在选牌 · 第 ${rs.round_number || 1} 轮`;
    selBadge.className = "live-sel-pill active-now";
  } else {
    selBadge.textContent = `待命 / 上轮快照 (弹出自动刷新)`;
    selBadge.className = "live-sel-pill";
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
            <div class="hero-name-cn">${escapeHtml(h.name_cn)} · 胜率 ${pct(h.win_rate)} ${h.fit_notes?.length ? "· " + escapeHtml(h.fit_notes.join("/")) : ""}</div>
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
  document.getElementById("voiceCuePreview").textContent = displayCue ? `🔊 播报指令：「${displayCue}」` : "";
  if (typeof snap.announce_seq === "number" && snap.announce_seq !== state.lastAnnouncedSeq) {
    state.lastAnnouncedSeq = snap.announce_seq;
    if (!isInitialLoad && ev.voice_cue) {
      const banner = document.getElementById("tacticalBanner");
      banner.classList.remove("flash-alert");
      void banner.offsetWidth;
      banner.classList.add("flash-alert");
      speakCue(ev.voice_cue, false, ev.voice_parts || null);
    }
  }

  // Tactical Summary
  document.getElementById("tacticalSummaryText").textContent = ev.tactical_summary || "";
  const hasPick = (ev.cards || []).some((c) => c.action === "PICK");
  const hasReroll = (ev.cards || []).some((c) => c.action === "REROLL");
  document.getElementById("tacticalIcon").textContent = hasPick ? "🟢" : hasReroll ? "🎲" : "🎯";

  // Augment Cards Arena (Eye-level!)
  renderAugmentCards(ev.cards || []);

  // Render My Hero + Allies
  const myHero = ev.hero;
  document.getElementById("myHeroSlot").innerHTML = renderHeroSlotHtml(myHero, "我的英雄 (点击切换)", true);
  document.getElementById("myHeroSlot").onclick = () => openPicker("my_hero", 0);

  const td = ev.comp?.team_damage || {};
  document.getElementById("allyDamageSummary").textContent =
    `物理 AD ${pct(td.ad_share || 0, 0)} / 魔法 AP ${pct(td.ap_share || 0, 0)} · 前排 ${td.frontline_count || 0} 人`;

  const allies = ev.comp?.allies || [];
  const allyHtml = [];
  for (let i = 0; i < 4; i++) {
    const h = allies[i];
    if (h) {
      allyHtml.push(
        `<div class="hero-slot" onclick="openPicker('ally', ${i})" oncontextmenu="removeTeamSlot('ally', ${i}); return false;" title="左键更换 / 右键移除">
          ${renderHeroSlotHtml(h)}
        </div>`
      );
    } else {
      allyHtml.push(`<div class="hero-slot empty-slot" onclick="openPicker('ally', ${i})">+ 队友 #${i + 2}</div>`);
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
        `<div class="hero-slot" onclick="openPicker('enemy', ${i})" oncontextmenu="removeTeamSlot('enemy', ${i}); return false;" title="左键更换 / 右键移除">
          ${renderHeroSlotHtml(h)}
        </div>`
      );
    } else {
      enemyHtml.push(`<div class="hero-slot empty-slot" onclick="openPicker('enemy', ${i})">+ 敌方 #${i + 1}</div>`);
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
            tag = rs.last_auto_pick_method === "cursor" ? " · 鼠标识别" : " · 推荐兜底";
          }
          const disp = a.name_my || a.name_cn || a.name_en;
          return `
        <span class="picked-chip">
          <span>${escapeHtml(disp)}${tag}</span>
          <button onclick="removePicked('${a.id}')" title="移除">✕</button>
        </span>`;
        })
        .join("")
    : `<span class="sub-hint">本局暂未选牌（选牌关闭瞬间会自动按鼠标落点记录你点的是哪张卡）</span>`;

  // Diagnostics
  const diags = ev.comp?.diagnostics || [];
  document.getElementById("diagnosticsList").innerHTML = diags.length
    ? diags
        .map(
          (d) =>
            `<span class="diag-badge diag-${d.tone || "warn"}" title="${escapeHtml(d.detail)}">⚡ ${escapeHtml(d.title)}：${escapeHtml(d.detail)}</span>`
        )
        .join("")
    : `<span class="diag-badge diag-good">✓ 双方阵容相对均衡，以本英雄海克斯基础强度为主</span>`;

  // Bottom reference
  renderTopPools(ev.top_augments_by_rarity || {});
  renderCoreBuilds(ev.core_builds || [], myHero);
}

function renderHeroSlotHtml(h, subtitleOverride = "", isMain = false) {
  return `
    <img class="hero-avatar" src="${escapeHtml(h.icon)}" alt="${escapeHtml(h.name_en)}" />
    <div class="hero-meta">
      <div class="hero-name-en">
        ${escapeHtml(h.name_en)}
        <span class="dmg-pill dmg-${h.damage_type}">${h.damage_type}</span>
      </div>
      <div class="hero-name-cn">
        ${escapeHtml(h.name_cn)} · ${isMain ? `胜率 ${pct(h.band_win_rate || h.win_rate)}` : subtitleOverride || (h.is_tank ? "前排坦克" : h.is_squishy ? "脆皮" : "战士")}
      </div>
    </div>
  `;
}

function renderAugmentCards(cards) {
  const arena = document.getElementById("cardsArena");
  if (!cards.length) {
    arena.innerHTML = `
      <div class="ref-card" style="text-align:center; padding: 28px;">
        <p style="color: var(--text-muted); margin-bottom: 10px;">等待对局中弹出海克斯三选一画面（0.45 秒自动捕获），或点击下方手动模拟：</p>
        <button class="btn btn-cyan" onclick="openPicker('choice_slot', 0)">+ 手动选择海克斯卡片</button>
      </div>`;
    return;
  }

  arena.innerHTML = cards
    .map((c) => {
      const tierCls = c.tier === "S+" ? "tier-Splus" : `tier-${c.tier}`;
      const modClass = c.modifier > 0.001 ? "pos-text" : c.modifier < -0.001 ? "neg-text" : "";
      const slotStateBadge = c.slot_rerolled ? "已刷过" : "本槽可刷";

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
        ? `<div class="tag-row">${c.tag_labels.map((t) => `<span class="mini-tag">${escapeHtml(t)}</span>`).join("")}</div>`
        : "";

      const iconSrc = c.icon || c.fallback_icon || "";
      const fbSrc = c.fallback_icon || "";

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
              <div class="aug-name-en">${escapeHtml(c.display_name || c.name_my || c.name_cn)}</div>
              <div class="aug-name-cn">${escapeHtml(c.sub_name || c.name_en)} · ${RARITY_LABELS[c.rarity] || c.rarity} ${c.low_sample ? '<span class="warn-text" style="font-size:11px">(少样本)</span>' : ""}</div>
            </div>
            <div class="tier-badge ${tierCls}">${escapeHtml(c.tier)}</div>
          </div>

          <div class="metrics-grid">
            <div class="metric-cell">
              <span class="metric-label">综合推荐胜率</span>
              <span class="metric-val">${pct(c.final_score)}</span>
              <span class="metric-sub">基线 ${pct(c.base_score)} <span class="${modClass}">${c.modifier ? signedPct(c.modifier) : ""}</span></span>
            </div>

            <div class="metric-cell">
              <span class="metric-label">同阶池排名</span>
              <span class="metric-val">#${c.rank_in_rarity} <span style="font-size:12px;font-weight:500;color:var(--text-muted)">/ ${c.pool_size}</span></span>
              <span class="metric-sub">前 ${c.top_percent}% · ${(c.games || 0).toLocaleString()} 局</span>
            </div>

            <div class="metric-cell">
              <span class="metric-label">单槽超越最高概率</span>
              <span class="metric-val ${c.prob_beat_best >= 0.12 ? "warn-text" : "pos-text"}">${pct(c.prob_beat_best || 0, 0)}</span>
              <span class="metric-sub">比本卡变好 ${pct(c.prob_upgrade, 0)}</span>
            </div>
          </div>

          ${reasonsHtml}

          <div class="aug-desc">
            <div>${escapeHtml(c.desc_cn || c.desc_en || "暂无描述")}</div>
            ${tagsHtml}
          </div>

          <div class="card-footer">
            <button class="btn btn-cyan btn-sm" onclick="markCardPicked('${c.id}')">✓ 改记我选了这张</button>
            <button class="btn btn-sm" onclick="openPicker('choice_slot', ${c.slot_index})">🔄 模拟换卡</button>
          </div>
        </article>
      `;
    })
    .join("");
}

function renderTopPools(pools) {
  const order = [
    ["prismatic", "棱彩 Prismatic Top 5", "var(--rarity-prismatic)"],
    ["gold", "黄金 Gold Top 5", "var(--rarity-gold)"],
    ["silver", "白银 Silver Top 5", "var(--rarity-silver)"],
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
                <span><strong>#${idx + 1}</strong> ${escapeHtml(x.display_name || x.name_cn)} <span style="color:var(--text-muted)">(${escapeHtml(x.name_cn !== x.display_name ? x.name_cn : x.name_en)})</span></span>
                <span class="${x.modifier > 0 ? "pos-text" : ""}" style="font-weight:700">${pct(x.final_score)}</span>
              </div>`
            )
            .join("")}
        </div>`;
    })
    .join("");
}

function renderCoreBuilds(builds, hero) {
  document.getElementById("heroBaseStatsHint").textContent =
    `${hero.name_en} (${hero.name_cn}) · 口径: ${hero.band_used === "high" ? "前5%高分" : hero.band_used === "mid" ? "中分" : "全体"}`;

  const container = document.getElementById("coreBuildsList");
  if (!builds.length) {
    container.innerHTML = `<div class="sub-hint">暂无三件套统计数据</div>`;
    return;
  }
  container.innerHTML = builds
    .map(
      (b) => `
      <div class="build-row">
        <div class="build-items">
          ${b.items
            .map(
              (it) =>
                `<img class="item-icon" src="${escapeHtml(it.icon)}" title="${escapeHtml(it.name_cn)}" alt="${escapeHtml(it.name_cn)}" />`
            )
            .join('<span style="color:var(--text-muted)">→</span>')}
        </div>
        <div style="text-align:right">
          <div style="font-weight:800; color:#34d399; font-size:14px">${pct(b.win_rate)} 胜率</div>
          <div style="font-size:11px; color:var(--text-muted)">选取 ${pct(b.pick_rate)} · ${(b.games || 0).toLocaleString()} 局</div>
        </div>
      </div>`
    )
    .join("");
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
  titleEl.textContent =
    kind === "my_hero"
      ? "选择你的英雄 (My Champion)"
      : kind === "ally"
      ? `选择己方队友 #${slotIndex + 2}`
      : kind === "enemy"
      ? `选择敌方英雄 #${slotIndex + 1}`
      : kind === "picked"
      ? "手动补录本局已拿海克斯"
      : `选择候选海克斯卡槽 #${slotIndex + 1}`;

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
            <div style="font-size:11.5px; color:var(--text-muted)">${escapeHtml(h.name_cn)} · ${pct(h.win_rate)}</div>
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
        (a.tag_labels || []).some((t) => t.includes(q))
      );
    });
    grid.innerHTML = items
      .slice(0, 180)
      .map(
        (a) => `
        <button class="picker-item" onclick="onPickItem('${a.id}')">
          <img src="${escapeHtml(a.icon || a.fallback_icon)}" onerror="this.style.display='none'" alt="" loading="lazy" />
          <div>
            <div style="font-weight:700; font-size:13px">${escapeHtml(a.name_my || a.name_cn)} ${a.name_my && a.name_my !== a.name_cn ? `<span style="color:var(--text-muted);font-weight:400">(国服: ${escapeHtml(a.name_cn)})</span>` : ""}</div>
            <div style="font-size:11.5px; color:var(--text-muted)">${escapeHtml(a.name_en)} · ${RARITY_LABELS[a.rarity] || a.rarity}</div>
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
  renderSnapshot(await stResp.json());

  // Voice TTS toggle, VTuber voice selector, live fallback & offline pack builder
  document.getElementById("chkVoiceTts").addEventListener("change", (e) => {
    state.voiceEnabled = e.target.checked;
    if (state.voiceEnabled) {
      speakCue("语音播报已开启", true, { action_text: "语音播报已开启" });
    } else {
      stopCurrentSpeech();
    }
  });

  document.getElementById("selVoice").addEventListener("change", async (e) => {
    const nextVid = e.target.value;
    state.audioUnlocked = true;
    await updateBackendState({ voice_id: nextVid });
    const vObj = (state.snapshot?.voice_status?.voices || []).find((v) => v.id === nextVid);
    const cue = state.snapshot?.evaluation?.voice_cue || vObj?.preview_text || "全自动语音播报已激活";
    const parts = state.snapshot?.evaluation?.voice_parts || null;
    speakCue(cue, true, parts);
    showToast(`已切换声线：${vObj ? vObj.badge + " " + vObj.name : nextVid}`);
  });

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
    if (e.key === "Escape") closePicker();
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
