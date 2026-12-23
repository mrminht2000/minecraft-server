"""OpenAI-compatible LLM Brain for qwen4-35B-A3B via mllm-gateway.

Supports:
- Fast no-think modes (alias / chat_template_kwargs / reasoning_effort)
- Structured JSON output (`json_schema` / `json_object` / resilient JSON extractor)
- Graceful in-character fallback when gateway is busy or API key isn't set yet
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Callable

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


class LLMBrain:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client: AsyncOpenAI | None = None
        self._consecutive_failures: int = 0
        self._circuit_open_until: float = 0.0
        if settings.mllm_api_key:
            self._client = AsyncOpenAI(
                base_url=settings.mllm_base_url,
                api_key=settings.mllm_api_key,
                timeout=settings.mllm_timeout_sec,
            )
            log.info(
                "LLMBrain initialized: base_url=%s model=%s no_think=%s format=%s",
                settings.mllm_base_url,
                settings.mllm_model,
                settings.mllm_disable_thinking_mode,
                settings.mllm_response_format,
            )
        else:
            log.warning(
                "MLLM_API_KEY is empty! NPCs will use local fallback lines until MLLM_API_KEY is set in Dokploy."
            )

    @property
    def is_ready(self) -> bool:
        return self._client is not None and time.time() >= self._circuit_open_until

    async def decide(
        self,
        system_prompt: str,
        history: list[dict[str, str]],
        user_context: str,
        fallback_speech: str,
        fallback_fn: Callable[[], NpcDecision] | None = None,
    ) -> NpcDecision:
        def _use_fallback() -> NpcDecision:
            if fallback_fn is not None:
                return fallback_fn()
            return NpcDecision(
                speech=fallback_speech,
                emotion="neutral",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )

        if self._client is None:
            return _use_fallback()

        now = time.time()
        if now < self._circuit_open_until:
            log.debug(
                "LLM circuit breaker OPEN (%.0fs remaining) -> using instant rule-based fallback",
                self._circuit_open_until - now,
            )
            return _use_fallback()

        messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
        messages.extend(history)
        messages.append({"role": "user", "content": user_context})

        kwargs: dict[str, Any] = {
            "model": self.settings.mllm_model,
            "messages": messages,
            "max_tokens": self.settings.mllm_max_tokens,
            "temperature": self.settings.mllm_temperature,
        }

        # Structured output config
        if self.settings.mllm_response_format == "json_schema":
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": NPC_RESPONSE_JSON_SCHEMA,
            }
        elif self.settings.mllm_response_format == "json_object":
            kwargs["response_format"] = {"type": "json_object"}

        # Low-latency no-think config for Qwen3/Qwen4
        extra_body: dict[str, Any] = {}
        mode = self.settings.mllm_disable_thinking_mode
        if mode == "chat_template_kwargs":
            extra_body["chat_template_kwargs"] = {"enable_thinking": False}
        elif mode == "reasoning_effort":
            extra_body["reasoning_effort"] = "none"
        if extra_body:
            kwargs["extra_body"] = extra_body

        # Retry once if PolyStrata reports HTTP 502 structured_output_failed
        for attempt in range(2):
            try:
                resp = await self._client.chat.completions.create(**kwargs)
                raw = (resp.choices[0].message.content or "").strip()
                if self._consecutive_failures > 0:
                    log.info("mllm-gateway recovered! Circuit breaker reset to CLOSED.")
                self._consecutive_failures = 0
                self._circuit_open_until = 0.0
                if resp.usage:
                    cached = getattr(getattr(resp.usage, "prompt_tokens_details", None), "cached_tokens", None)
                    log.info(
                        "LLM OK: prompt=%s cached=%s completion=%s",
                        resp.usage.prompt_tokens,
                        cached,
                        resp.usage.completion_tokens,
                    )
                return self._parse_decision(raw, fallback_speech)
            except Exception as exc:  # noqa: BLE001
                err_text = str(exc)
                if "structured_output_failed" in err_text and attempt == 0:
                    log.info("Gateway returned structured_output_failed; retrying once...")
                    continue
                if "429" in err_text or "rate limit" in err_text.lower():
                    log.warning("mllm-gateway rate limited (429); using fallback without opening circuit")
                    return _use_fallback()
                self._consecutive_failures += 1
                if self._consecutive_failures >= self.settings.mllm_circuit_fail_threshold:
                    self._circuit_open_until = time.time() + self.settings.mllm_circuit_open_sec
                    log.warning(
                        "mllm-gateway unavailable (%d failures: %s). Circuit breaker OPEN for %ds — using full rule-based NPC scripts!",
                        self._consecutive_failures,
                        exc,
                        self.settings.mllm_circuit_open_sec,
                    )
                else:
                    log.warning("LLM call failed (%s); using rule-based NPC fallback", exc)
                return _use_fallback()
        return _use_fallback()

    @staticmethod
    def _parse_decision(raw: str, fallback_speech: str) -> NpcDecision:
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
            data = json.loads(json_str)
            speech = str(data.get("speech", "")).strip() or fallback_speech
            emotion = str(data.get("emotion", "neutral")).strip().lower()
            action = data.get("action") or {}
            if not isinstance(action, dict):
                action = {}
            tool = str(action.get("tool", "none")).strip()
            args = action.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            rep_delta = int(data.get("reputation_delta", 0))
            rep_delta = max(-5, min(5, rep_delta))
            memory_note = str(data.get("memory_note", "")).strip()
            return NpcDecision(
                speech=speech[:260],
                emotion=emotion,
                tool=tool,
                args=args,
                reputation_delta=rep_delta,
                memory_note=memory_note[:240],
            )
        except Exception:  # noqa: BLE001
            # If model returned plain text instead of JSON, still use it cleanly!
            plain = " ".join(cleaned.splitlines()).strip()
            return NpcDecision(
                speech=(plain[:240] if plain else fallback_speech),
                emotion="neutral",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )
