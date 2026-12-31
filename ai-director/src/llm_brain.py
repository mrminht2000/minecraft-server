"""9Router-Style Multi-Combo LLM Failover Router for MC1 Living World AI Director.

Inspired by https://github.com/decolua/9router:
- Named Task-Aware Combos:
  1. `chat_combo`:      Fast low-latency models for real-time in-game NPC dialogue (~1-2s).
  2. `reasoning_combo`: Strongest reasoning models (Claude / o4-mini / Gemini Pro / 9Router /
                        Qwen4 Thinking) for Post-Match Combat Harness & Memory Consolidation.
- Multi-Account / Multi-Key Round-Robin:
  Any `*_API_KEY` supports comma-separated keys (`key1,key2,key3`) with round-robin load
  balancing and per-key HTTP 429 / Retry-After cooldowns before failing over to the next model.
- Independent per-slot Circuit Breakers + automatic half-open primary recovery.
- Native Anthropic Messages API (`/v1/messages`) + OpenAI-compatible (`/v1/chat/completions`)
  + direct external `9router` gateway support (`NINEROUTER_BASE_URL`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

import httpx
from openai import AsyncOpenAI

from .config import Settings

log = logging.getLogger("mc1.llm")
# One slow answer is no outage: only so many in a row rest a provider, and briefly. A refused connection rests it at once.
_SLOW_IN_A_ROW = 3
_SLOW_REST_SEC = 20
_CHAT_BUDGET_SEC = 6.0  # the player sees "..." over the NPC meanwhile
_FIRST_SLOT_SEC = 3.4

_VIETNAMESE_LETTERS = re.compile("[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.IGNORECASE)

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
            "memory_tags": {"type": "array", "items": {"type": "string"}},
            "pin_memory": {"type": "boolean"},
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
    memory_tags: list[str] | None = None
    pin_memory: bool = False
    stock: bool = False  # the scripted standing line, said when nothing in the message was understood
    final: bool = False  # a scripted answer that no line from lore.yaml replaces
    offer: tuple[str, dict[str, Any]] | None = None  # God named the terms of this power: a yes orders it


class _KeyAccount:
    """Single API key/account inside a provider's round-robin pool."""

    def __init__(self, key: str, api_style: str, base_url: str, timeout_sec: float) -> None:
        self.key = key
        self.cooldown_until: float = 0.0
        self.calls: int = 0
        self.client: AsyncOpenAI | None = (
            AsyncOpenAI(base_url=base_url, api_key=key, timeout=timeout_sec, max_retries=0)
            if api_style == "openai"
            else None
        )

    def is_ready(self, now: float) -> bool:
        return now >= self.cooldown_until


class _ProviderSlot:
    """Single LLM provider slot with Multi-Key Round-Robin + Independent Circuit Breaker."""

    def __init__(
        self,
        *,
        name: str,
        api_style: str,  # "openai" | "anthropic"
        base_url: str,
        raw_keys: str,
        model: str,
        timeout_sec: float,
        fail_threshold: int,
        open_sec: int,
        disable_thinking_mode: str = "none",
        response_format: str = "json_object",
        is_reasoning_model: bool = False,
    ) -> None:
        self.name = name
        self.api_style = api_style
        self.base_url = base_url.rstrip("/")
        self.model = model.strip()
        self.timeout_sec = timeout_sec
        self.fail_threshold = max(1, fail_threshold)
        self.open_sec = max(15, open_sec)
        self.disable_thinking_mode = disable_thinking_mode
        self.response_format = response_format
        self.is_reasoning_model = is_reasoning_model

        keys = [k.strip() for k in (raw_keys or "").split(",") if k.strip()]
        self.accounts: list[_KeyAccount] = [
            _KeyAccount(k, api_style, self.base_url, timeout_sec) for k in keys
        ] if (self.base_url and self.model) else []
        self._rr_index: int = 0

        self.consecutive_failures: int = 0
        self.circuit_open_until: float = 0.0
        self.total_calls: int = 0
        self.last_latency_ms: int = 0
        self.last_error: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.accounts and self.model and self.base_url)

    def is_available(self, now: float | None = None) -> bool:
        if not self.configured:
            return False
        t = now if now is not None else time.time()
        if t < self.circuit_open_until:
            return False
        return any(acc.is_ready(t) for acc in self.accounts)

    def _pick_account(self, now: float) -> _KeyAccount | None:
        n = len(self.accounts)
        if n == 0:
            return None
        for offset in range(n):
            idx = (self._rr_index + offset) % n
            acc = self.accounts[idx]
            if acc.is_ready(now):
                self._rr_index = (idx + 1) % n
                return acc
        return None

    def status_label(self) -> str:
        if not self.configured:
            return "unconfigured"
        now = time.time()
        if now < self.circuit_open_until:
            return f"CIRCUIT_OPEN({int(self.circuit_open_until - now)}s)"
        ready_keys = sum(1 for a in self.accounts if a.is_ready(now))
        if ready_keys == 0:
            return "QUOTA_COOLDOWN"
        key_tag = f",{ready_keys}/{len(self.accounts)}keys" if len(self.accounts) > 1 else ""
        return (
            f"OK({self.model},{self.last_latency_ms}ms{key_tag})"
            if self.total_calls > 0
            else f"READY({self.model}{key_tag})"
        )

    def record_success(self, latency_ms: int) -> None:
        if self.consecutive_failures > 0:
            log.info("LLM slot [%s] recovered! Circuit CLOSED.", self.name)
        self.consecutive_failures = 0
        self.circuit_open_until = 0.0
        self.total_calls += 1
        self.last_latency_ms = latency_ms
        self.last_error = ""

    def record_failure(self, err: str, *, slow: bool = False) -> None:
        self.last_error = err[:120]
        self.consecutive_failures += 1
        rest = min(_SLOW_REST_SEC, self.open_sec) if slow else self.open_sec
        if self.consecutive_failures >= (max(_SLOW_IN_A_ROW, self.fail_threshold) if slow else self.fail_threshold):
            self.circuit_open_until = time.time() + rest
            log.warning(
                "LLM slot [%s] unavailable (%d failures: %s). Circuit OPEN for %ds -> failing over.",
                self.name,
                self.consecutive_failures,
                err[:100],
                rest,
            )
        else:
            log.warning("LLM slot [%s] failed (%s); failing over to next slot in combo.", self.name, err[:100])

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
        """Rotate across all ready API keys in this slot before raising to fail over to next slot."""
        last_exc: Exception | None = None
        for _ in range(len(self.accounts)):
            now = time.time()
            acc = self._pick_account(now)
            if acc is None:
                break
            try:
                t0 = time.perf_counter()
                if self.api_style == "anthropic":
                    raw = await self._call_anthropic(
                        acc, system_prompt, history, user_context, max_tokens=max_tokens, temperature=temperature
                    )
                else:
                    raw = await self._call_openai(
                        acc,
                        system_prompt,
                        history,
                        user_context,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        json_schema=json_schema,
                    )
                if not raw or not raw.strip():
                    raise RuntimeError(f"{self.name}: empty completion content")
                dt_ms = int((time.perf_counter() - t0) * 1000)
                acc.calls += 1
                self.record_success(dt_ms)
                log.info("LLM [%s] (%s) OK in %dms", self.name, self.model, dt_ms)
                return raw
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                err_text = str(exc)
                if "429" in err_text or "rate limit" in err_text.lower() or "quota" in err_text.lower():
                    # Cool down ONLY this key/account (respecting Retry-After if present, default 30s)
                    retry_sec = 30.0
                    m_ra = re.search(r"retry[- ]after[:= ]+(\d+)", err_text, re.IGNORECASE)
                    if m_ra:
                        retry_sec = max(10.0, min(300.0, float(m_ra.group(1))))
                    acc.cooldown_until = time.time() + retry_sec
                    log.warning(
                        "LLM [%s] account hit 429/quota -> cooling down key for %.0fs & rotating.",
                        self.name,
                        retry_sec,
                    )
                    continue
                raise

        raise last_exc or RuntimeError(f"{self.name}: all accounts in cooldown")

    async def _call_openai(
        self,
        acc: _KeyAccount,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        *,
        max_tokens: int,
        temperature: float,
        json_schema: dict[str, Any] | None,
    ) -> str:
        assert acc.client is not None
        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_context})

        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
        }
        # Reasoning models & external 9Router free hybrid-thinking models need headroom for CoT + JSON
        if self.is_reasoning_model:
            eff_max_tokens = max(max_tokens, 2400)
        elif self.name == "9router_chat":
            eff_max_tokens = max(max_tokens, 1000)
        else:
            eff_max_tokens = max_tokens
        is_o_series = bool(re.match(r"^o[134](-|$)", self.model.lower()))
        if is_o_series:
            kwargs["max_completion_tokens"] = eff_max_tokens
        else:
            kwargs["max_tokens"] = eff_max_tokens
            kwargs["temperature"] = temperature

        if self.response_format == "json_schema" and json_schema is not None and not is_o_series:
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

        for attempt in range(2):
            try:
                resp = await acc.client.chat.completions.create(**kwargs)
                return (resp.choices[0].message.content or "").strip()
            except Exception as exc:  # noqa: BLE001
                if "structured_output_failed" in str(exc) and attempt == 0:
                    continue
                raise
        raise RuntimeError(f"{self.name}: exhausted retries")

    async def _call_anthropic(
        self,
        acc: _KeyAccount,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        *,
        max_tokens: int,
        temperature: float,
    ) -> str:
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
            "x-api-key": acc.key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }
        async with httpx.AsyncClient(timeout=self.timeout_sec) as client:
            r = await client.post(url, json=payload, headers=headers)
            if r.status_code == 429:
                ra = r.headers.get("retry-after", "30")
                raise RuntimeError(f"429 rate limit retry-after={ra}")
            r.raise_for_status()
            data = r.json()
            blocks = data.get("content") or []
            parts = [str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            return "\n".join(parts).strip()


class LLMBrain:
    """9Router-Style Dual-Combo Failover Router (`chat_combo` + `reasoning_combo`)."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.slots: dict[str, _ProviderSlot] = self._build_slot_registry(settings)
        self.chat_combo: list[_ProviderSlot] = [
            self.slots[n] for n in settings.llm_chat_combo if n in self.slots
        ]
        self.reasoning_combo: list[_ProviderSlot] = [
            self.slots[n] for n in settings.llm_reasoning_combo if n in self.slots
        ]
        # Track active local GPU chat requests so concurrent players overflow immediately to 9router_chat!
        self._local_chat_inflight: int = 0
        self._active_chat_requests: int = 0
        self._bark_inflight: bool = False
        self._active_bark_task: asyncio.Task[Any] | None = None
        self.bark_timeout_sec: float = 8.0
        self._chat_sem = asyncio.Semaphore(max(1, int(settings.llm_chat_concurrency)))
        self.metrics_llm_ms: deque[float] = deque(maxlen=500)
        self.metrics_fallback_outcomes: deque[int] = deque(maxlen=500)
        chat_active = [f"{p.name}({p.model})" for p in self.chat_combo if p.configured]
        reason_active = [f"{p.name}({p.model})" for p in self.reasoning_combo if p.configured]
        log.info(
            "9Router-Style Dual-Combo Router initialized | chat_combo=[%s] | reasoning_combo=[%s]",
            " -> ".join(chat_active) or "OFFLINE",
            " -> ".join(reason_active) or "OFFLINE",
        )

    @staticmethod
    def _build_slot_registry(s: Settings) -> dict[str, _ProviderSlot]:
        claude_style = s.claude_api_style
        if claude_style == "auto":
            claude_style = "anthropic" if "anthropic.com" in s.claude_base_url.lower() else "openai"

        def mk(
            name: str,
            api_style: str,
            base_url: str,
            raw_keys: str,
            model: str,
            timeout_sec: float,
            disable_thinking: str = "none",
            resp_fmt: str = "json_object",
            is_reason: bool = False,
        ) -> _ProviderSlot:
            return _ProviderSlot(
                name=name,
                api_style=api_style,
                base_url=base_url,
                raw_keys=raw_keys,
                model=model,
                timeout_sec=timeout_sec,
                fail_threshold=s.mllm_circuit_fail_threshold,
                open_sec=s.mllm_circuit_open_sec,
                disable_thinking_mode=disable_thinking,
                response_format=resp_fmt,
                is_reasoning_model=is_reason,
            )

        return {
            # Fast Chat Slots
            "qwen4": mk("qwen4", "openai", s.mllm_base_url, s.mllm_api_key, s.mllm_model, s.mllm_timeout_sec, s.mllm_disable_thinking_mode, s.mllm_response_format),
            "9router_chat": mk("9router_chat", "openai", s.ninerouter_base_url, s.ninerouter_api_key, s.ninerouter_chat_model, s.llm_failover_timeout_sec),
            "claude": mk("claude", claude_style, s.claude_base_url, s.claude_api_key, s.claude_model, s.llm_failover_timeout_sec),
            "openai": mk("openai", "openai", s.openai_base_url, s.openai_api_key, s.openai_model, s.llm_failover_timeout_sec),
            "gemini": mk("gemini", "openai", s.gemini_base_url, s.gemini_api_key, s.gemini_model, s.llm_failover_timeout_sec),
            # Best-Reasoning Slots (for Combat Harness & Memory Consolidation)
            "claude_reason": mk("claude_reason", claude_style, s.claude_base_url, s.claude_api_key, s.claude_reasoning_model, s.llm_reasoning_timeout_sec, is_reason=True),
            "openai_reason": mk("openai_reason", "openai", s.openai_base_url, s.openai_api_key, s.openai_reasoning_model, s.llm_reasoning_timeout_sec, is_reason=True),
            "gemini_reason": mk("gemini_reason", "openai", s.gemini_base_url, s.gemini_api_key, s.gemini_reasoning_model, s.llm_reasoning_timeout_sec, is_reason=True),
            "9router_reason": mk("9router_reason", "openai", s.ninerouter_base_url, s.ninerouter_api_key, s.ninerouter_reasoning_model, s.llm_reasoning_timeout_sec, is_reason=True),
            "qwen4_reason": mk("qwen4_reason", "openai", s.mllm_base_url, s.mllm_api_key, s.mllm_reasoning_model, s.llm_reasoning_timeout_sec, disable_thinking="none", resp_fmt="json_object", is_reason=True),
        }

    @property
    def is_ready(self) -> bool:
        now = time.time()
        return any(p.is_available(now) for p in self.chat_combo) or any(p.is_available(now) for p in self.reasoning_combo)

    def get_router_status(self) -> str:
        def fmt(combo: list[_ProviderSlot]) -> str:
            active = [f"{p.name}:{p.status_label()}" for p in combo if p.configured]
            return " -> ".join(active) if active else "none"
        n, ms = len(self.metrics_fallback_outcomes), sorted(self.metrics_llm_ms)
        share = f" | last {n} talks: {100 * (n - sum(self.metrics_fallback_outcomes)) // n}% by the model" if n else ""
        slow = f", 95% within {ms[int(0.95 * (len(ms) - 1))] / 1000:.1f}s" if ms else ""
        return f"CHAT[{fmt(self.chat_combo)}] || REASONING[{fmt(self.reasoning_combo)}]{share}{slow}"

    async def _route_combo(
        self,
        combo: list[_ProviderSlot],
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        *,
        max_tokens: int,
        temperature: float,
        json_schema: dict[str, Any] | None = None,
        require_json: bool = False,
        budget: float | None = None,
    ) -> tuple[str | None, str]:
        deadline = (time.monotonic() + budget) if budget is not None else None
        now = time.time()
        ordered_combo = list(combo)
        # Parallel Chat Overflow: if local GPU `qwen4` is currently busy handling another player's
        # chat turn and another ready chat slot (e.g. `9router_chat`) exists, overflow immediately
        # so 4 concurrent players never queue up behind single-concurrency local GPU!
        if combo is self.chat_combo and self._local_chat_inflight >= 1:
            others = [s for s in ordered_combo if s.name != "qwen4" and s.is_available(now)]
            if others:
                local_slots = [s for s in ordered_combo if s.name == "qwen4"]
                ordered_combo = others + local_slots
                log.info("Local GPU busy (inflight=%d) -> overflowing concurrent chat to [%s]", self._local_chat_inflight, others[0].name)

        avail_slots = [s for s in ordered_combo if s.is_available(now)]
        for idx, slot in enumerate(avail_slots):
            is_local_chat = (combo is self.chat_combo and slot.name == "qwen4")
            slot_timeout: float | None = None
            if deadline is not None:
                rem = deadline - time.monotonic()
                if rem < 0.5:
                    break
                has_backup = idx < (len(avail_slots) - 1)
                slot_timeout = min(_FIRST_SLOT_SEC, rem) if has_backup else rem
            if is_local_chat:
                self._local_chat_inflight += 1
            try:
                coro = slot.complete_raw(
                    system_prompt,
                    history,
                    user_context,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    json_schema=json_schema,
                )
                raw = await (asyncio.wait_for(coro, timeout=slot_timeout) if slot_timeout is not None else coro)
                if require_json and self._extract_json_object(raw) is None:
                    log.warning("LLM [%s] returned non-JSON for reasoning -> failing over to next slot.", slot.name)
                    slot.record_failure("non-JSON response")
                    continue
                return raw, slot.name
            except asyncio.TimeoutError:
                if slot_timeout is None or slot_timeout >= 2.0:
                    slot.record_failure(f"slot timeout ({slot_timeout:.1f}s)" if slot_timeout else "slot timeout", slow=True)
                else:
                    log.debug(
                        "LLM slot [%s] timed out under short remaining budget (%.2fs) — not penalizing circuit breaker.",
                        slot.name,
                        slot_timeout,
                    )
                continue
            except Exception as exc:  # noqa: BLE001
                err_text = str(exc)
                if "cooldown" not in err_text.lower():
                    slot.record_failure(err_text)
                continue
            finally:
                if is_local_chat:
                    self._local_chat_inflight = max(0, self._local_chat_inflight - 1)
        return None, "offline"

    async def decide(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        fallback_speech: str,
        fallback_fn: Callable[[], NpcDecision] | None = None,
    ) -> NpcDecision:
        """Real-time NPC dialogue routed strictly through `chat_combo` within `_CHAT_BUDGET_SEC`.
        Never falls back to slow reasoning models — if chat slots exceed budget, uses instant scripted fallback.
        """
        raw: str | None = None
        provider = "offline"
        if history and history[0]["role"] == "assistant":  # some model servers refuse a talk the NPC began
            history = [{"role": "user", "content": "(walks up)"}, *history]
        t_start = time.monotonic()
        llm_call_ms: float | None = None

        self._active_chat_requests += 1
        if self._active_bark_task is not None and not self._active_bark_task.done():
            self._active_bark_task.cancel()

        async def _guarded_chat(user_context: str = user_context) -> tuple[str | None, str]:
            nonlocal llm_call_ms
            async with self._chat_sem:
                rem_budget = max(0.1, _CHAT_BUDGET_SEC - (time.monotonic() - t_start))
                call_t0 = time.monotonic()
                res_raw, res_provider = await self._route_combo(
                    self.chat_combo,
                    system_prompt,
                    history,
                    user_context,
                    max_tokens=self.settings.mllm_max_tokens,
                    temperature=self.settings.mllm_temperature,
                    json_schema=NPC_RESPONSE_JSON_SCHEMA,
                    budget=rem_budget,
                )
                if res_raw is not None:
                    llm_call_ms = (time.monotonic() - call_t0) * 1000.0
                return res_raw, res_provider

        try:
            raw, provider = await asyncio.wait_for(_guarded_chat(), timeout=_CHAT_BUDGET_SEC + 0.2)
            left = _CHAT_BUDGET_SEC - (time.monotonic() - t_start)
            if raw is not None and left > 1.0 and _VIETNAMESE_LETTERS.search(self._parse_decision(raw, "").speech):
                log.info("LLM [%s] answered in Vietnamese; asking once more for English.", provider)
                raw, provider = await asyncio.wait_for(
                    _guarded_chat(f"{user_context}\nYour answer must be in English. Vietnamese is not allowed."), timeout=left
                )
        except asyncio.TimeoutError:
            log.warning("Chat LLM exceeded its %.1fs budget -> using instant scripted fallback.", _CHAT_BUDGET_SEC)
            raw, provider = None, "timeout_fallback"
        finally:
            self._active_chat_requests = max(0, self._active_chat_requests - 1)
        if raw is not None:
            if llm_call_ms is not None:
                self.metrics_llm_ms.append(max(0.0, llm_call_ms))
            decision = self._parse_decision(raw, fallback_speech, provider=provider)
            foreign = bool(_VIETNAMESE_LETTERS.search(decision.speech or ""))  # NPCs understand Vietnamese but speak English
            self.metrics_fallback_outcomes.append(int(foreign))
            if foreign:
                decision.speech = fallback_fn().speech if fallback_fn is not None else fallback_speech
            return decision

        self.metrics_fallback_outcomes.append(1)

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

    async def draft_combat_barks(
        self,
        system_prompt: str,
        user_context: str,
        *,
        max_tokens: int = 400,
        temperature: float = 0.72,
    ) -> tuple[dict[str, Any] | None, str]:
        """Isolated single-slot pre-draft call for HT.4 combat barks.

        - Max 1 concurrent bark draft server-wide; yields immediately if real chat is active.
        - Single attempt, 8s timeout, no retries, NEVER calls `_route_combo` or `record_failure`.
        - Preserves per-key HTTP 429 cooldown rotation.
        """
        if self._active_chat_requests > 0:
            return None, "skipped_chat_busy"
        if self._bark_inflight:
            return None, "skipped_bark_inflight"
        now = time.time()
        slot = next((s for s in self.chat_combo if s.is_available(now)), None)
        if slot is None:
            return None, "offline"
        acc = slot._pick_account(now)
        if acc is None:
            return None, "cooldown"

        self._bark_inflight = True
        inner_task: asyncio.Task[str] | None = None
        try:
            if slot.api_style == "anthropic":
                coro = slot._call_anthropic(
                    acc, system_prompt, [], user_context, max_tokens=max_tokens, temperature=temperature
                )
            else:
                coro = slot._call_openai(
                    acc,
                    system_prompt,
                    [],
                    user_context,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    json_schema=None,
                )
            inner_task = asyncio.create_task(coro)
            self._active_bark_task = inner_task
            raw = await asyncio.wait_for(inner_task, timeout=self.bark_timeout_sec)
            parsed = self._extract_json_object(raw)
            if parsed is None:
                log.debug("Combat bark draft [%s] returned non-JSON; ignored without tripping circuit.", slot.name)
                return None, "bad_json"
            return parsed, slot.name
        except asyncio.CancelledError:
            if inner_task is not None and not inner_task.done():
                inner_task.cancel()
            return None, "cancelled"
        except asyncio.TimeoutError:
            if inner_task is not None and not inner_task.done():
                inner_task.cancel()
            log.debug("Combat bark draft [%s] timed out after %.1fs (circuit untouched).", slot.name, self.bark_timeout_sec)
            return None, "timeout"
        except Exception as exc:  # noqa: BLE001
            err_text = str(exc)
            if "429" in err_text or "rate limit" in err_text.lower() or "quota" in err_text.lower():
                retry_sec = 30.0
                m_ra = re.search(r"retry[- ]after[:= ]+(\d+)", err_text, re.IGNORECASE)
                if m_ra:
                    retry_sec = max(10.0, min(300.0, float(m_ra.group(1))))
                acc.cooldown_until = time.time() + retry_sec
                log.warning("Combat bark draft [%s] hit 429 -> key cooldown %.0fs (circuit untouched).", slot.name, retry_sec)
                return None, "rate_limit"
            log.debug("Combat bark draft [%s] failed (%s); circuit untouched.", slot.name, err_text[:100])
            return None, "error"
        finally:
            if self._active_bark_task is inner_task:
                self._active_bark_task = None
            self._bark_inflight = False

    async def reason_json(
        self,
        system_prompt: str,
        user_context: str,
        *,
        max_tokens: int = 500,
        temperature: float = 0.35,
        json_schema: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """Deep Reasoning call routed through `reasoning_combo` (strongest reasoning models first!)."""
        raw, provider = await self._route_combo(
            self.reasoning_combo,
            system_prompt,
            [],
            user_context,
            max_tokens=max_tokens,
            temperature=temperature,
            json_schema=json_schema,
            require_json=True,
        )
        if raw is None:
            return None, "offline"
        parsed = self._extract_json_object(raw)
        if parsed is None:
            log.warning("Reasoning slot [%s] returned non-JSON: %s", provider, raw[:140])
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

    @staticmethod
    def _trim_speech(text: str, max_chars: int = 165) -> str:
        clean = " ".join(text.split()).strip()
        if len(clean) <= max_chars:
            return clean
        cut = clean[:max_chars]
        for sep in (". ", "! ", "? "):
            idx = cut.rfind(sep)
            if idx >= max_chars // 2:
                return cut[: idx + 1].strip()
        sp = cut.rfind(" ")
        if sp >= max_chars // 2:
            return cut[:sp].rstrip(",;:") + "..."
        return cut.rstrip(",;:") + "..."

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
            raw_tags = data.get("memory_tags")
            mem_tags = [str(t).strip().lower()[:24] for t in raw_tags if str(t).strip()][:5] if isinstance(raw_tags, list) else []
            pin_mem = bool(data.get("pin_memory", False))
            return NpcDecision(
                speech=cls._trim_speech(speech, 165),
                emotion=emotion,
                tool=tool,
                args=args,
                reputation_delta=rep_delta,
                memory_note=memory_note[:280],
                provider=provider,
                memory_tags=mem_tags,
                pin_memory=pin_mem,
            )

        cleaned = THINK_BLOCK_RE.sub("", raw).strip()
        # Strip optional markdown code fences before checking for truncated JSON
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE).rstrip("`").strip()
        if cleaned.startswith("{"):
            # Never leak raw or truncated JSON as NPC speech! Salvage closed "speech": "..." if present.
            m_sp = re.search(r'"speech"\s*:\s*"((?:[^"\\]|\\.)*)"', cleaned)
            if m_sp:
                try:
                    salvaged = json.loads(f'"{m_sp.group(1)}"').strip()
                except Exception:  # noqa: BLE001
                    salvaged = ""
                if salvaged:
                    return NpcDecision(
                        speech=cls._trim_speech(salvaged, 165),
                        emotion="neutral",
                        tool="none",
                        args={},
                        reputation_delta=0,
                        memory_note="",
                        provider=provider,
                    )
            return NpcDecision(
                speech=fallback_speech,
                emotion="neutral",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
                provider=provider,
            )
        plain = " ".join(cleaned.splitlines()).strip()
        return NpcDecision(
            speech=(cls._trim_speech(plain, 160) if plain else fallback_speech),
            emotion="neutral",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            provider=provider,
        )
