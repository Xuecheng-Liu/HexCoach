import { useEffect, useState } from "preact/hooks";
import { apiGet, apiPost } from "../../api/client";
import type { AIConfigUpdatePayload, AIPublicConfig, AITestResponse, OllamaModelsResponse } from "../../api/types";
import { formatUsd } from "../../lib/format";
import { aiModalOpen, applySnapshot, showToast, snapshot, tr, uiLang } from "../../state/store";

const FALLBACK_PRESETS: Record<string, string[]> = {
  ollama: ["qwen3:8b", "qwen3.5:9b", "qwen2.5:7b"],
  gemini: [
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
    "gemini-3.8-flash",
    "gemini-2.5-flash-lite",
    "gemini-4-hydrogen",
    "gemini-4-neon",
  ],
  openai_compatible: ["deepseek-chat", "gpt-4o-mini"],
};

export function AiSettingsModal() {
  const open = aiModalOpen.value;
  const lang = uiLang.value;
  const [cfg, setCfg] = useState<AIPublicConfig | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [provider, setProvider] = useState("gemini");
  const [model, setModel] = useState("gemini-3.5-flash-lite");
  const [baseUrl, setBaseUrl] = useState("");
  const [augMode, setAugMode] = useState("smart");
  const [apiKey, setApiKey] = useState("");
  const [clearKey, setClearKey] = useState(false);
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [testState, setTestState] = useState<{ kind: "loading" | "ok" | "err"; text: string } | null>(null);

  const fetchOllama = async (urlOverride: string) => {
    try {
      const qs = urlOverride.trim() ? `?base_url=${encodeURIComponent(urlOverride.trim())}` : "";
      const res = await apiGet<OllamaModelsResponse>(`/api/ai/ollama/models${qs}`);
      if (Array.isArray(res.models)) {
        setOllamaModels(res.models);
      }
    } catch {
      // ignore unreachable local Ollama
    }
  };

  useEffect(() => {
    if (!open) return;
    setClearKey(false);
    setApiKey("");
    setTestState(null);
    setOllamaModels([]);
    void apiGet<AIPublicConfig>("/api/ai/config")
      .then((loaded) => {
        setCfg(loaded);
        const prov = loaded.provider || "gemini";
        setEnabled(Boolean(loaded.enabled));
        setProvider(prov);
        setModel(loaded.model || (prov === "ollama" ? "qwen3:8b" : "gemini-3.5-flash-lite"));
        setBaseUrl(loaded.base_url || "");
        setAugMode(loaded.augment_auto_mode || "smart");
        if (prov === "ollama") {
          void fetchOllama(loaded.base_url || "");
        }
      })
      .catch((err: Error) => {
        showToast(err.message);
      });
  }, [open]);

  if (!open) return null;

  const close = () => {
    aiModalOpen.value = false;
  };

  const presetsMap = cfg?.presets || FALLBACK_PRESETS;
  const basePresets = presetsMap[provider] || FALLBACK_PRESETS[provider] || FALLBACK_PRESETS.gemini;
  const presetOptions =
    provider === "ollama" && ollamaModels.length > 0
      ? [...ollamaModels, ...basePresets.filter((m) => !ollamaModels.includes(m))]
      : basePresets;

  const isOllama = provider === "ollama";
  const basePlaceholder =
    provider === "ollama"
      ? tr("ai_base_placeholder_ollama")
      : provider === "gemini"
      ? tr("ai_base_placeholder_gemini")
      : tr("ai_base_placeholder_openai");

  const keyHint = isOllama
    ? tr("ai_local_no_key")
    : clearKey
    ? tr("ai_clear_key_pending")
    : cfg?.has_api_key
    ? tr("ai_saved_key", { masked: cfg.api_key_masked })
    : tr("ai_no_key");

  const liveUsage = snapshot.value?.ai_advice?.usage || cfg?.usage;
  const liveMonthly = snapshot.value?.ai_advice?.monthly_usage || cfg?.monthly_usage;

  const handleTest = async () => {
    setTestState({ kind: "loading", text: tr("ai_testing") });
    try {
      const payload: Record<string, unknown> = {
        provider,
        model: model.trim(),
        base_url: baseUrl.trim(),
      };
      if (apiKey.trim()) payload.api_key = apiKey.trim();
      const res = await apiPost<AITestResponse>("/api/ai/test", payload);
      if (res.ok) {
        setTestState({
          kind: "ok",
          text: tr("ai_test_ok", { m: res.model, ms: res.latency_ms, msg: res.message }),
        });
      } else {
        setTestState({ kind: "err", text: tr("ai_test_err", { msg: res.message || "Failed" }) });
      }
    } catch (err) {
      setTestState({ kind: "err", text: tr("ai_test_err", { msg: (err as Error).message }) });
    }
  };

  const handleSave = async () => {
    try {
      const payload: Record<string, unknown> = {
        enabled,
        provider,
        model: model.trim(),
        base_url: baseUrl.trim(),
        augment_auto_mode: augMode,
        clear_api_key: clearKey,
      };
      if (apiKey.trim()) payload.api_key = apiKey.trim();
      const res = await apiPost<AIConfigUpdatePayload>("/api/ai/config", payload);
      setCfg(res.config);
      setClearKey(false);
      applySnapshot(res.snapshot);
      close();
      showToast(res.config.ready ? tr("ai_saved_on") : tr("ai_saved"));
    } catch (err) {
      showToast((err as Error).message);
    }
  };

  return (
    <div
      class="modal-backdrop"
      id="aiModal"
      onClick={(e) => {
        if (e.target === e.currentTarget) close();
      }}
    >
      <div class="modal-box ai-modal-box">
        <div class="modal-header">
          <h3>{tr("ai_modal_title")}</h3>
          <button type="button" class="modal-close" onClick={close}>
            ✕
          </button>
        </div>
        <div class="ai-modal-body">
          <p class="ai-modal-intro">
            {lang === "en" ? (
              <>
                The statistical engine always responds first. When enabled, the AI model (local Ollama with no API key
                or cloud API) asynchronously runs on{" "}
                <strong>
                  game start / new augment / death (≥90s cooldown + completed item change) / new or low-sample augments
                </strong>
                .
              </>
            ) : (
              <>
                统计引擎永远作为第一响应主干。开启后，AI 模型（支持本地 Ollama 离线免 Key 或云端 API）仅在
                <strong>开局 / 拿新海克斯 / 冷却≥90s且成装变化时阵亡 / 新卡或低样本海克斯</strong>
                时异步介入（已剔除金币抖动重复请求）。
              </>
            )}
          </p>

          <label class="ai-switch-row">
            <input
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.currentTarget.checked)}
            />
            <span>{tr("ai_enable_label")}</span>
          </label>

          <div class="ai-form-grid">
            <label class="ai-field">
              <span>{tr("ai_provider_label")}</span>
              <select
                class="search-input"
                value={provider}
                onChange={(e) => {
                  const next = e.currentTarget.value;
                  setProvider(next);
                  const nextBase = next === cfg?.provider ? cfg.base_url || "" : "";
                  setBaseUrl(nextBase);
                  const nextList = presetsMap[next] || FALLBACK_PRESETS[next] || [];
                  if (nextList[0]) setModel(nextList[0]);
                  if (next === "ollama") {
                    void fetchOllama(nextBase);
                  } else {
                    setOllamaModels([]);
                  }
                }}
              >
                <option value="ollama">{tr("ai_provider_ollama")}</option>
                <option value="gemini">{tr("ai_provider_gemini")}</option>
                <option value="openai_compatible">{tr("ai_provider_openai")}</option>
              </select>
            </label>

            <label class="ai-field">
              <span>{tr("ai_preset_label")}</span>
              <select
                class="search-input"
                value={presetOptions.includes(model) ? model : ""}
                onChange={(e) => {
                  if (e.currentTarget.value) setModel(e.currentTarget.value);
                }}
              >
                {presetOptions.map((m) => (
                  <option key={m} value={m}>
                    {m}
                    {provider === "ollama" && ollamaModels.includes(m) ? " (installed)" : ""}
                  </option>
                ))}
              </select>
            </label>

            <label class="ai-field">
              <span>{tr("ai_model_label")}</span>
              <input
                type="text"
                class="search-input"
                value={model}
                placeholder="gemini-3.5-flash-lite"
                autocomplete="off"
                onInput={(e) => setModel(e.currentTarget.value)}
              />
            </label>

            <label class="ai-field">
              <span>{tr("ai_base_url_label")}</span>
              <input
                type="text"
                class="search-input"
                value={baseUrl}
                placeholder={basePlaceholder}
                autocomplete="off"
                onInput={(e) => setBaseUrl(e.currentTarget.value)}
              />
            </label>
          </div>

          <label class="ai-field">
            <span>{tr("ai_aug_mode_label")}</span>
            <select class="search-input" value={augMode} onChange={(e) => setAugMode(e.currentTarget.value)}>
              <option value="smart">{tr("ai_aug_mode_smart")}</option>
              <option value="once_per_round">{tr("ai_aug_mode_once")}</option>
              <option value="manual">{tr("ai_aug_mode_manual")}</option>
            </select>
          </label>

          <label class="ai-field" style={{ opacity: isOllama ? "0.55" : undefined }}>
            <span>
              {lang === "en" ? (
                <>
                  API Key (stored locally in <code class="ai-inline-code">data_cache/ai_config.json</code>, gitignored)
                </>
              ) : (
                <>
                  API Key（仅保存在本地 <code class="ai-inline-code">data_cache/ai_config.json</code>，已加入 .gitignore）
                </>
              )}
            </span>
            <div class="ai-key-row">
              <input
                type="password"
                class="search-input"
                disabled={isOllama}
                placeholder={tr("ai_key_placeholder")}
                autocomplete="new-password"
                value={apiKey}
                onInput={(e) => {
                  const val = e.currentTarget.value;
                  setApiKey(val);
                  if (val.trim()) setEnabled(true);
                }}
              />
              <button
                type="button"
                class="btn btn-sm"
                disabled={isOllama}
                onClick={() => {
                  setClearKey(true);
                  setApiKey("");
                }}
              >
                {tr("ai_clear_key")}
              </button>
            </div>
            <span class="sub-hint">{keyHint}</span>
          </label>

          {liveUsage ? (
            <div class="sub-hint" id="aiUsageStats">
              {tr("ai_usage_line", {
                req: Number(liveUsage.requests || 0).toLocaleString(),
                hits: Number(liveUsage.cache_hits || 0).toLocaleString(),
                tin: Number(liveUsage.input_tokens || 0).toLocaleString(),
                tout: Number(liveUsage.output_tokens || 0).toLocaleString(),
                usd: formatUsd(liveUsage.estimated_usd),
              })}
              {liveMonthly?.month
                ? `\n${tr("ai_usage_month_line", {
                    m: liveMonthly.month,
                    req: Number(liveMonthly.requests || 0).toLocaleString(),
                    hits: Number(liveMonthly.cache_hits || 0).toLocaleString(),
                    usd: formatUsd(liveMonthly.estimated_usd),
                  })}`
                : ""}
            </div>
          ) : null}

          {testState ? <div class={`ai-test-result ${testState.kind}`}>{testState.text}</div> : null}

          <div class="ai-modal-footer">
            <button type="button" class="btn" onClick={() => void handleTest()}>
              {tr("ai_btn_test")}
            </button>
            <button type="button" class="btn btn-cyan" onClick={() => void handleSave()}>
              {tr("ai_btn_save")}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
