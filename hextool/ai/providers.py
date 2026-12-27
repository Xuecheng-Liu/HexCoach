"""Pluggable LLM HTTP provider adapters backed by pooled `httpx.Client`."""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from .guardrails import extract_json_object
from .validation import (
    DEFAULT_MODEL_BY_PROVIDER,
    DEFAULT_OPENAI_BASE,
    is_local_base_url,
    is_thinking_model,
    normalize_gemini_endpoint,
    normalize_ollama_base,
    validate_ai_base_url,
)

log = logging.getLogger(__name__)

_RETRY_STATUSES = frozenset({429, 502, 503, 504})
_RETRY_BACKOFF_SEC = (0.25, 0.6)


@dataclass(frozen=True)
class LLMRequest:
    system_instruction: str
    user_prompt: str
    schema: dict[str, Any]
    max_output_tokens: int = 1024
    thinking_level: str | None = "low"


@dataclass(frozen=True)
class LLMResponse:
    parsed: dict[str, Any]
    raw_text: str
    input_tokens: int
    output_tokens: int
    is_local: bool
    latency_ms: int


class LLMProvider(Protocol):
    name: str

    def call_json(self, client: httpx.Client, cfg: dict[str, Any], req: LLMRequest) -> LLMResponse: ...


def _parse_retry_after(header_value: str | None, fallback: float) -> float:
    if not header_value:
        return fallback
    try:
        return max(0.05, min(1.5, float(header_value.strip())))
    except ValueError:
        return fallback


def _post_with_retry(
    client: httpx.Client,
    url: str,
    *,
    json_body: dict[str, Any],
    headers: dict[str, str] | None = None,
    timeout: float,
    retry_statuses: frozenset[int] = _RETRY_STATUSES,
    max_retries: int = 2,
) -> httpx.Response:
    """POST with short bounded backoff for transient 429/502/503/504 responses only."""
    attempt = 0
    while True:
        resp = client.post(url, headers=headers, json=json_body, timeout=timeout)
        if resp.status_code not in retry_statuses or attempt >= max_retries:
            return resp
        fallback = _RETRY_BACKOFF_SEC[min(attempt, len(_RETRY_BACKOFF_SEC) - 1)]
        delay = _parse_retry_after(resp.headers.get("Retry-After"), fallback)
        log.debug("Transient HTTP %s from %s; retrying in %.2fs", resp.status_code, url, delay)
        time.sleep(delay)
        attempt += 1


def _extract_error_message(resp: httpx.Response, field: str = "error") -> str:
    err_detail = ""
    try:
        body = resp.json()
        if isinstance(body, dict):
            err_val = body.get(field)
            if isinstance(err_val, dict):
                err_detail = str(err_val.get("message") or "")
            elif isinstance(err_val, str):
                err_detail = err_val
    except Exception:
        err_detail = ""
    if not err_detail:
        err_detail = (resp.text or "")[:260]
    return err_detail


def _extract_gemini_text(payload: dict[str, Any]) -> str:
    """Extract output text from Gemini Interactions API REST response."""
    direct = payload.get("output_text")
    if isinstance(direct, str) and direct.strip():
        return direct.strip()

    steps = payload.get("steps")
    if isinstance(steps, list):
        chunks: list[str] = []
        for step in reversed(steps):
            if not isinstance(step, dict):
                continue
            if step.get("type") != "model_output":
                if chunks:
                    break
                continue
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                    chunks.append(part["text"])
            if chunks:
                break
        if chunks:
            return "".join(reversed(chunks)).strip()

    outputs = payload.get("outputs")
    if isinstance(outputs, list):
        texts = [
            str(o.get("text"))
            for o in outputs
            if isinstance(o, dict) and o.get("type") == "text" and o.get("text")
        ]
        if texts:
            return "".join(texts).strip()

    return ""


def _parse_or_raise(raw_text: str, resp_status: str = "") -> dict[str, Any]:
    parsed = extract_json_object(raw_text)
    if parsed is None:
        snippet = (raw_text or "").replace("\n", " ")[:120]
        status_part = f"status={resp_status}, " if resp_status else ""
        raise ValueError(f"模型未返回合法 JSON ({status_part}text={snippet!r})")
    return parsed


class GeminiProvider:
    """Google Gemini Interactions API adapter."""

    name = "gemini"

    def call_json(self, client: httpx.Client, cfg: dict[str, Any], req: LLMRequest) -> LLMResponse:
        api_key = str(cfg.get("api_key") or "").strip()
        if not api_key:
            raise RuntimeError("未配置 API Key")
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER["gemini"]).strip()
        timeout = max(float(cfg.get("timeout_sec") or 12.0), 10.0)
        base_url = validate_ai_base_url(str(cfg.get("base_url") or ""), "gemini")
        endpoint = normalize_gemini_endpoint(base_url)
        headers = {
            "x-goog-api-key": api_key,
            "Content-Type": "application/json",
        }
        gen_cfg: dict[str, Any] = {"max_output_tokens": req.max_output_tokens}
        if req.thinking_level:
            gen_cfg["thinking_level"] = req.thinking_level
        payload = {
            "model": model,
            "system_instruction": req.system_instruction,
            "input": req.user_prompt,
            "store": False,
            "response_format": {
                "type": "text",
                "mime_type": "application/json",
                "schema": req.schema,
            },
            "generation_config": gen_cfg,
        }
        t0 = time.perf_counter()
        resp = _post_with_retry(client, endpoint, json_body=payload, headers=headers, timeout=timeout)
        if not resp.is_success:
            err_msg = _extract_error_message(resp)
            if resp.status_code == 404:
                raise RuntimeError(f"HTTP 404 (model={model}, endpoint={endpoint}): {err_msg}")
            raise RuntimeError(f"HTTP {resp.status_code}: {err_msg}")
        body_json = resp.json()
        latency_ms = int((time.perf_counter() - t0) * 1000)

        resp_status = str(body_json.get("status") or "") if isinstance(body_json, dict) else ""
        raw_text = _extract_gemini_text(body_json) if isinstance(body_json, dict) else ""

        in_tok = 0
        out_tok = 0
        if isinstance(body_json, dict) and isinstance(body_json.get("usage"), dict):
            usage = body_json["usage"]
            in_tok = int(
                usage.get("total_input_tokens")
                or usage.get("input_tokens")
                or usage.get("prompt_token_count")
                or 0
            )
            out_raw = int(
                usage.get("total_output_tokens")
                or usage.get("output_tokens")
                or usage.get("candidates_token_count")
                or 0
            )
            thought_tok = int(
                usage.get("total_thought_tokens")
                or usage.get("thought_tokens")
                or usage.get("thoughts_token_count")
                or 0
            )
            out_tok = out_raw if usage.get("total_output_tokens") else (out_raw + thought_tok)

        parsed = _parse_or_raise(raw_text, resp_status=resp_status)
        return LLMResponse(
            parsed=parsed,
            raw_text=raw_text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            is_local=False,
            latency_ms=latency_ms,
        )


class OllamaProvider:
    """Local Ollama native `/api/chat` adapter with structured JSON schema output."""

    name = "ollama"

    def call_json(self, client: httpx.Client, cfg: dict[str, Any], req: LLMRequest) -> LLMResponse:
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER["ollama"]).strip()
        timeout = max(float(cfg.get("timeout_sec") or 12.0), 25.0)
        base_url = validate_ai_base_url(str(cfg.get("base_url") or ""), "ollama")
        endpoint = f"{normalize_ollama_base(base_url)}/api/chat"
        payload: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": req.system_instruction},
                {"role": "user", "content": req.user_prompt},
            ],
            "stream": False,
            "format": req.schema,
            "keep_alive": "15m",
            "options": {
                "num_ctx": 4096,
                "num_predict": req.max_output_tokens,
                "temperature": 0.2,
            },
        }
        if is_thinking_model(model):
            payload["think"] = False

        t0 = time.perf_counter()
        try:
            resp = _post_with_retry(client, endpoint, json_body=payload, headers=None, timeout=timeout)
            if not resp.is_success and resp.status_code == 400 and "think" in payload and "think" in (resp.text or "").lower():
                payload.pop("think", None)
                resp = client.post(endpoint, json=payload, timeout=timeout)
        except httpx.ConnectError as exc:
            raise RuntimeError(f"无法连接本地 Ollama ({endpoint})，请先启动 Ollama") from exc
        if not resp.is_success:
            if resp.status_code == 404:
                raise RuntimeError(f"本地未找到模型 {model}，请先运行 ollama pull {model}")
            raise RuntimeError(f"HTTP {resp.status_code}: {_extract_error_message(resp)}")

        body_json = resp.json()
        latency_ms = int((time.perf_counter() - t0) * 1000)
        raw_text = (
            str((((body_json or {}).get("message") or {}).get("content")) or "")
            if isinstance(body_json, dict)
            else ""
        )
        in_tok = int(body_json.get("prompt_eval_count") or 0) if isinstance(body_json, dict) else 0
        out_tok = int(body_json.get("eval_count") or 0) if isinstance(body_json, dict) else 0
        parsed = _parse_or_raise(raw_text)
        return LLMResponse(
            parsed=parsed,
            raw_text=raw_text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            is_local=True,
            latency_ms=latency_ms,
        )

    def list_models(self, client: httpx.Client, base_url: str = "") -> list[str]:
        safe_base = validate_ai_base_url(base_url, "ollama")
        endpoint = f"{normalize_ollama_base(safe_base)}/api/tags"
        try:
            resp = client.get(endpoint, timeout=1.5)
            if not resp.is_success:
                return []
            body = resp.json()
            models = body.get("models") if isinstance(body, dict) else None
            if not isinstance(models, list):
                return []
            return [str(m.get("name")).strip() for m in models if isinstance(m, dict) and m.get("name")]
        except Exception:
            return []

    def warmup(self, client: httpx.Client, base_url: str, model: str, keep_alive: str = "25m") -> None:
        safe_base = validate_ai_base_url(base_url, "ollama")
        endpoint = f"{normalize_ollama_base(safe_base)}/api/generate"
        client.post(
            endpoint,
            json={
                "model": model,
                "prompt": "",
                "stream": False,
                "keep_alive": keep_alive,
                "options": {"num_ctx": 4096},
            },
            timeout=35.0,
        )

    def unload(self, client: httpx.Client, base_url: str, model: str) -> None:
        safe_base = validate_ai_base_url(base_url, "ollama")
        endpoint = f"{normalize_ollama_base(safe_base)}/api/generate"
        client.post(
            endpoint,
            json={
                "model": model,
                "prompt": "",
                "stream": False,
                "keep_alive": 0,
            },
            timeout=10.0,
        )


class OpenAICompatProvider:
    """OpenAI-compatible `/chat/completions` adapter (DeepSeek, OpenAI, LM Studio, etc.)."""

    name = "openai_compatible"

    def call_json(self, client: httpx.Client, cfg: dict[str, Any], req: LLMRequest) -> LLMResponse:
        api_key = str(cfg.get("api_key") or "").strip()
        base_url = validate_ai_base_url(str(cfg.get("base_url") or ""), "openai_compatible")
        is_local = is_local_base_url(base_url)
        if not is_local and not api_key:
            raise RuntimeError("未配置 API Key")
        model = str(cfg.get("model") or DEFAULT_MODEL_BY_PROVIDER["openai_compatible"]).strip()
        timeout = float(cfg.get("timeout_sec") or 12.0)
        endpoint = f"{base_url or DEFAULT_OPENAI_BASE}/chat/completions"

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        schema_sys = (
            f"{req.system_instruction}\n\n"
            f"Return strictly a JSON object matching this schema:\n"
            f"{json.dumps(req.schema, ensure_ascii=False)}"
        )
        payload = {
            "model": model,
            "messages": [
                {"role": "system", "content": schema_sys},
                {"role": "user", "content": req.user_prompt},
            ],
            "response_format": {"type": "json_object"},
            "max_tokens": req.max_output_tokens,
        }
        t0 = time.perf_counter()
        resp = _post_with_retry(client, endpoint, json_body=payload, headers=headers, timeout=timeout)
        if not resp.is_success:
            err_msg = _extract_error_message(resp)
            if resp.status_code == 404:
                raise RuntimeError(f"HTTP 404 (model={model}, endpoint={endpoint}): {err_msg}")
            raise RuntimeError(f"HTTP {resp.status_code}: {err_msg}")
        body_json = resp.json()
        latency_ms = int((time.perf_counter() - t0) * 1000)

        choices = body_json.get("choices") or [] if isinstance(body_json, dict) else []
        raw_text = str(((choices[0] or {}).get("message") or {}).get("content") or "") if choices else ""
        in_tok = 0
        out_tok = 0
        if isinstance(body_json, dict) and isinstance(body_json.get("usage"), dict):
            usage = body_json["usage"]
            in_tok = int(usage.get("prompt_tokens") or 0)
            out_tok = int(usage.get("completion_tokens") or 0)

        parsed = _parse_or_raise(raw_text)
        return LLMResponse(
            parsed=parsed,
            raw_text=raw_text,
            input_tokens=in_tok,
            output_tokens=out_tok,
            is_local=is_local,
            latency_ms=latency_ms,
        )


OLLAMA_PROVIDER = OllamaProvider()
PROVIDERS: dict[str, LLMProvider] = {
    "gemini": GeminiProvider(),
    "ollama": OLLAMA_PROVIDER,
    "openai_compatible": OpenAICompatProvider(),
}


def get_provider(name: str) -> LLMProvider:
    key = (name or "gemini").strip().lower()
    return PROVIDERS.get(key, PROVIDERS["gemini"])
