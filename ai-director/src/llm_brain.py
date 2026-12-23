"""Multi-LLM Priority Failover Router for MC1 Living World AI Director.

Priority Routing Chain (configurable via LLM_ROUTING_ORDER):
  [1] Qwen4   — Local GPU via mllm-gateway (`qwen4-35b-npc`, auto no-think + prefix cache)
  [2] Claude  — Native Anthropic Messages API (`/messages`) OR OpenAI-compatible proxy
  [3] ChatGPT — OpenAI `/chat/completions` (or custom OpenAI-compatible proxy)
  [4] Gemini  — Google official OpenAI-compatible endpoint (or custom proxy)
  [5] Offline — Deterministic Heuristic Fallback (when ALL configured LLMs are unreachable)

Key Properties:
- Independent per-provider Circuit Breakers: if Qwen4 goes down, the VERY SAME request
  fails over immediately to Claude -> ChatGPT -> Gemini with zero dropped turns.
- Automatic primary recovery: once Qwen4's circuit cooldown expires, traffic returns to
  the free local GPU automatically.
- Supports BOTH real-time NPC dialogue (`decide`) and Core LLM Strategic Combat Reasoning
  (`reason_json` returning raw parsed JSON dicts + provider telemetry).
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

import httpx
from openai import AsyncOpenAI

from .config import Settings

log = logging.getLogger("mc1.llm")

THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)

NPC_RESPONSE_JSON_SCHEMA: dict[str, Any] = {
    "name": "npc_turn_response",
    "strict": False,
    "schema": {
        "type": "object",
        "properties": {
            "speech": {"type": "string"},
            "emotion": {
                "type": "string",
                "enum": ["neutral", "friendly", "amused", "warning", "hostile", "solemn"],
            },
            "action": {
                "type": "object",
                "properties": {
                    "tool": {"type": "string"},
                    "args": {"type": "object"},
                },
                "required": ["tool"],
            },
            "reputation_delta": {"type": "integer"},
            "memory_note": {"type": "string"},
        },
        "required": ["speech", "emotion", "action", "reputation_delta", "memory_note"],
    },
}


@dataclass
class NpcDecision:
    speech: str
    emotion: str
    tool: str
    args: dict[str, Any]
    reputation_delta: int
    memory_note: str
    provider: str = "fallback"


class _ProviderSlot:
    """Single LLM provider backend with independent Circuit Breaker & health metrics."""

    def __init__(
        self,
        *,
        name: str,
        priority: int,
        api_style: str,  # "openai" | "anthropic"
        base_url: str,
        api_key: str,
        model: str,
        timeout_sec: float,
        fail_threshold: int,
        open_sec: int,
        disable_thinking_mode: str = "none",
        response_format: str = "json_object",
    ) -> None:
        self.name = name
        self.priority = priority
        self.api_style = api_style
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout_sec = timeout_sec
        self.fail_threshold = max(1, fail_threshold)
        self.open_sec = max(15, open_sec)
        self.disable_thinking_mode = disable_thinking_mode
        self.response_format = response_format

        self.consecutive_failures: int = 0
        self.circuit_open_until: float = 0.0
        self.total_calls: int = 0
        self.total_failures: int = 0
        self.last_latency_ms: int = 0
        self.last_error: str = ""

        self._openai_client: AsyncOpenAI | None = None
        if self.configured and self.api_style == "openai":
            self._openai_client = AsyncOpenAI(
                base_url=self.base_url,
                api_key=self.api_key,
                timeout=self.timeout_sec,
            )

    @property
    def configured(self) -> bool:
        return bool(self.api_key and self.model and self.base_url)

    def is_available(self, now: float | None = None) -> bool:
        if not self.configured:
            return False
        t = now if now is not None else time.time()
        return t >= self.circuit_open_until

    def status_label(self) -> str:
        if not self.configured:
            return "unconfigured"
        now = time.time()
        if now < self.circuit_open_until:
            rem = int(self.circuit_open_until - now)
            return f"CIRCUIT_OPEN({rem}s)"
        return f"OK({self.model}, {self.last_latency_ms}ms)" if self.total_calls > 0 else f"READY({self.model})"

    def record_success(self, latency_ms: int) -> None:
        if self.consecutive_failures > 0:
            log.info("LLM provider [%d:%s] recovered! Circuit breaker CLOSED.", self.priority, self.name)
        self.consecutive_failures = 0
        self.circuit_open_until = 0.0
        self.total_calls += 1
        self.last_latency_ms = latency_ms
        self.last_error = ""

    def record_failure(self, err: str, *, rate_limited: bool = False) -> None:
        self.total_failures += 1
        self.last_error = err[:120]
        if rate_limited:
            # Brief 20s cooldown on 429 so next provider takes over immediately
            self.circuit_open_until = time.time() + 20.0
            log.warning("LLM provider [%d:%s] rate-limited (429); failing over for 20s.", self.priority, self.name)
            return
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.fail_threshold:
            self.circuit_open_until = time.time() + self.open_sec
            log.warning(
                "LLM provider [%d:%s] unavailable (%d failures: %s). Circuit OPEN for %ds -> failing over.",
                self.priority,
                self.name,
                self.consecutive_failures,
                err[:100],
                self.open_sec,
            )
        else:
            log.warning("LLM provider [%d:%s] failed (%s); failing over to next provider.", self.priority, self.name, err[:100])

    async def complete_raw(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        *,
        max_tokens: int,
        temperature: float,
        json_schema: dict[str, Any] | None = None,
    ) -> str:
        """Execute a raw chat completion against this provider (OpenAI or native Anthropic)."""
        t0 = time.perf_counter()

        if self.api_style == "anthropic":
            raw = await self._call_anthropic(system_prompt, history, user_context, max_tokens=max_tokens, temperature=temperature)
            dt_ms = int((time.perf_counter() - t0) * 1000)
            self.record_success(dt_ms)
            log.info("LLM [%d:%s] OK in %dms (%s)", self.priority, self.name, dt_ms, self.model)
            return raw

        assert self._openai_client is not None
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_context})

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": temperature,
        }

        if self.response_format == "json_schema" and json_schema is not None:
            kwargs["response_format"] = {"type": "json_schema", "json_schema": json_schema}
        elif self.response_format in {"json_object", "json_schema"}:
            kwargs["response_format"] = {"type": "json_object"}

        extra_body: dict[str, Any] = {}
        if self.disable_thinking_mode == "chat_template_kwargs":
            extra_body["chat_template_kwargs"] = {"enable_thinking": False}
        elif self.disable_thinking_mode == "reasoning_effort":
            extra_body["reasoning_effort"] = "none"
        if extra_body:
            kwargs["extra_body"] = extra_body

        # Retry once only if gateway reports structured_output_failed (HTTP 502)
        for attempt in range(2):
            try:
                resp = await self._openai_client.chat.completions.create(**kwargs)
                raw = (resp.choices[0].message.content or "").strip()
                dt_ms = int((time.perf_counter() - t0) * 1000)
                self.record_success(dt_ms)
                cached = getattr(getattr(resp.usage, "prompt_tokens_details", None), "cached_tokens", None) if resp.usage else None
                log.info(
                    "LLM [%d:%s] OK in %dms: prompt=%s cached=%s completion=%s",
                    self.priority,
                    self.name,
                    dt_ms,
                    getattr(resp.usage, "prompt_tokens", None),
                    cached,
                    getattr(resp.usage, "completion_tokens", None),
                )
                return raw
            except Exception as exc:  # noqa: BLE001
                if "structured_output_failed" in str(exc) and attempt == 0:
                    log.info("LLM [%d:%s] structured_output_failed; retrying once...", self.priority, self.name)
                    continue
                raise
        raise RuntimeError(f"{self.name}: exhausted retries")

    async def _call_anthropic(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        *,
        max_tokens: int,
        temperature: float,
    ) -> str:
        """Native Anthropic Messages API (`POST /v1/messages`) via httpx."""
        url = f"{self.base_url}/messages"
        msgs: list[dict[str, str]] = []
        for turn in history:
            role = "assistant" if turn.get("role") == "assistant" else "user"
            content = str(turn.get("content", "")).strip()
            if content:
                msgs.append({"role": role, "content": content})
        msgs.append({"role": "user", "content": user_context})

        payload = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "system": system_prompt,
            "messages": msgs,
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            r = await client.post(url, json=payload, headers=headers)
            if r.status_code == 429:
                raise RuntimeError("429 rate limit exceeded")
            r.raise_for_status()
            data = r.json()
            blocks = data.get("content") or []
            parts = [str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            return "\n".join(parts).strip()


class LLMBrain:
    """Multi-LLM Failover Router: [1] Qwen4 -> [2] Claude -> [3] ChatGPT -> [4] Gemini -> Offline."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.providers: list[_ProviderSlot] = self._build_providers(settings)
        configured = [f"[{p.priority}]{p.name}({p.model})" for p in self.providers if p.configured]
        if configured:
            log.info("Multi-LLM Router initialized | active failover chain: %s", " -> ".join(configured))
        else:
            log.warning("No LLM API keys configured! NPCs will run on local Offline Fallback Engine.")

    @staticmethod
    def _build_providers(s: Settings) -> list[_ProviderSlot]:
        claude_style = s.claude_api_style
        if claude_style == "auto":
            claude_style = "anthropic" if "anthropic.com" in s.claude_base_url.lower() else "openai"

        specs: dict[str, dict[str, Any]] = {
            "qwen4": {
                "api_style": "openai",
                "base_url": s.mllm_base_url,
                "api_key": s.mllm_api_key,
                "model": s.mllm_model,
                "timeout_sec": s.mllm_timeout_sec,
                "disable_thinking_mode": s.mllm_disable_thinking_mode,
                "response_format": s.mllm_response_format,
            },
            "claude": {
                "api_style": claude_style,
                "base_url": s.claude_base_url,
                "api_key": s.claude_api_key,
                "model": s.claude_model,
                "timeout_sec": s.llm_failover_timeout_sec,
                "disable_thinking_mode": "none",
                "response_format": "json_object",
            },
            "openai": {
                "api_style": "openai",
                "base_url": s.openai_base_url,
                "api_key": s.openai_api_key,
                "model": s.openai_model,
                "timeout_sec": s.llm_failover_timeout_sec,
                "disable_thinking_mode": "none",
                "response_format": "json_object",
            },
            "gemini": {
                "api_style": "openai",
                "base_url": s.gemini_base_url,
                "api_key": s.gemini_api_key,
                "model": s.gemini_model,
                "timeout_sec": s.llm_failover_timeout_sec,
                "disable_thinking_mode": "none",
                "response_format": "json_object",
            },
        }

        order = s.llm_routing_order or ("qwen4", "claude", "openai", "gemini")
        slots: list[_ProviderSlot] = []
        for idx, pname in enumerate(order, 1):
            cfg = specs.get(pname)
            if not cfg:
                continue
            slots.append(
                _ProviderSlot(
                    name=pname,
                    priority=idx,
                    fail_threshold=s.mllm_circuit_fail_threshold,
                    open_sec=s.mllm_circuit_open_sec,
                    **cfg,
                )
            )
        return slots

    @property
    def is_ready(self) -> bool:
        now = time.time()
        return any(p.is_available(now) for p in self.providers)

    def get_router_status(self) -> str:
        return " | ".join(f"[{p.priority}] {p.name}: {p.status_label()}" for p in self.providers)

    async def _route_raw(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        *,
        max_tokens: int,
        temperature: float,
        json_schema: dict[str, Any] | None = None,
    ) -> tuple[str | None, str]:
        """Try configured LLM providers in strict priority order 1 -> 2 -> 3 -> 4."""
        now = time.time()
        for slot in self.providers:
            if not slot.is_available(now):
                continue
            try:
                raw = await slot.complete_raw(
                    system_prompt,
                    history,
                    user_context,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    json_schema=json_schema,
                )
                return raw, slot.name
            except Exception as exc:  # noqa: BLE001
                err_text = str(exc)
                is_429 = "429" in err_text or "rate limit" in err_text.lower()
                slot.record_failure(err_text, rate_limited=is_429)
                continue
        return None, "offline"

    async def decide(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        fallback_speech: str,
        fallback_fn: Callable[[], NpcDecision] | None = None,
    ) -> NpcDecision:
        """Real-time NPC dialogue decision routed across [1] Qwen4 -> [2] Claude -> [3] ChatGPT -> [4] Gemini -> Offline."""
        raw, provider = await self._route_raw(
            system_prompt,
            history,
            user_context,
            max_tokens=self.settings.mllm_max_tokens,
            temperature=self.settings.mllm_temperature,
            json_schema=NPC_RESPONSE_JSON_SCHEMA,
        )
        if raw is not None:
            return self._parse_decision(raw, fallback_speech, provider=provider)

        if fallback_fn is not None:
            return fallback_fn()
        return NpcDecision(
            speech=fallback_speech,
            emotion="neutral",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            provider="fallback",
        )

    async def reason_json(
        self,
        system_prompt: str,
        user_context: str,
        *,
        max_tokens: int = 380,
        temperature: float = 0.45,
        json_schema: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """Core LLM Strategic Reasoning call (used by Combat Harness) returning (parsed_json_dict, provider_name)."""
        raw, provider = await self._route_raw(
            system_prompt,
            [],
            user_context,
            max_tokens=max_tokens,
            temperature=temperature,
            json_schema=json_schema,
        )
        if raw is None:
            return None, "offline"
        parsed = self._extract_json_object(raw)
        if parsed is None:
            log.warning("LLM [%s] returned non-JSON during strategic reasoning: %s", provider, raw[:140])
            return None, provider
        return parsed, provider

    @staticmethod
    def _extract_json_object(raw: str) -> dict[str, Any] | None:
        cleaned = THINK_BLOCK_RE.sub("", raw).strip()
        json_str = cleaned
        m = JSON_FENCE_RE.search(cleaned)
        if m:
            json_str = m.group(1)
        elif not cleaned.startswith("{"):
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end > start:
                json_str = cleaned[start : end + 1]
        try:
            obj = json.loads(json_str)
            return obj if isinstance(obj, dict) else None
        except Exception:  # noqa: BLE001
            return None

    @classmethod
    def _parse_decision(cls, raw: str, fallback_speech: str, provider: str = "qwen4") -> NpcDecision:
        data = cls._extract_json_object(raw)
        if data is not None:
            speech = str(data.get("speech", "")).strip() or fallback_speech
            emotion = str(data.get("emotion", "neutral")).strip().lower()
            action = data.get("action") or {}
            if not isinstance(action, dict):
                action = {}
            tool = str(action.get("tool", "none")).strip()
            args = action.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            try:
                rep_delta = max(-5, min(5, int(data.get("reputation_delta", 0))))
            except (TypeError, ValueError):
                rep_delta = 0
            memory_note = str(data.get("memory_note", "")).strip()
            return NpcDecision(
                speech=speech[:260],
                emotion=emotion,
                tool=tool,
                args=args,
                reputation_delta=rep_delta,
                memory_note=memory_note[:240],
                provider=provider,
            )

        cleaned = THINK_BLOCK_RE.sub("", raw).strip()
        plain = " ".join(cleaned.splitlines()).strip()
        return NpcDecision(
            speech=(plain[:240] if plain else fallback_speech),
            emotion="neutral",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            provider=provider,
        )
