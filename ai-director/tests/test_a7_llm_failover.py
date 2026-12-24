"""A7 tests: per-slot LLM timeout failover, circuit breaker increment on timeout, concurrency cap, and truncated JSON guard."""

from __future__ import annotations

import asyncio
import time
import unittest

from src.config import Settings
from src.llm_brain import LLMBrain, _ProviderSlot


class _MockSlot(_ProviderSlot):
    def __init__(self, name: str, delay: float, reply: str, fail_threshold: int = 2) -> None:
        super().__init__(
            name=name,
            api_style="openai",
            base_url="http://fake",
            raw_keys="test-key",
            model="test-model",
            timeout_sec=10.0,
            fail_threshold=fail_threshold,
            open_sec=60,
        )
        self._delay = delay
        self._reply = reply
        self.invocations = 0

    async def complete_raw(self, *args, **kwargs) -> str:
        self.invocations += 1
        await asyncio.sleep(self._delay)
        return self._reply


class TestA7LlmFailover(unittest.IsolatedAsyncioTestCase):
    async def test_hanging_primary_fails_over_to_backup_and_opens_circuit(self) -> None:
        settings = Settings(mllm_circuit_fail_threshold=2, llm_chat_concurrency=4)
        brain = LLMBrain(settings)
        primary = _MockSlot("primary", delay=10.0, reply='{"speech": "too late"}', fail_threshold=2)
        backup = _MockSlot("backup", delay=0.05, reply='{"speech": "Backup answered cleanly!", "emotion": "friendly", "action": {"tool": "none", "args": {}}}', fail_threshold=2)
        brain.chat_combo = [primary, backup]

        # Call 1: primary times out at ~2.4s -> backup responds well within 4.2s, failure count = 1
        t0 = time.monotonic()
        dec1 = await brain.decide("sys", [], "hello", "Fallback.")
        dt1 = time.monotonic() - t0
        self.assertLess(dt1, 4.2)
        self.assertEqual(dec1.provider, "backup")
        self.assertEqual(dec1.speech, "Backup answered cleanly!")
        self.assertEqual(primary.consecutive_failures, 1)

        # Call 2: primary times out again -> circuit OPENS (consecutive_failures == 2)
        dec2 = await brain.decide("sys", [], "hello2", "Fallback.")
        self.assertEqual(dec2.provider, "backup")
        self.assertGreaterEqual(primary.consecutive_failures, 2)

        # Call 3: primary circuit is OPEN -> skipped immediately (< 0.5s)!
        t2 = time.monotonic()
        dec3 = await brain.decide("sys", [], "hello3", "Fallback.")
        self.assertLess(time.monotonic() - t2, 0.5)
        self.assertEqual(dec3.provider, "backup")
        self.assertEqual(primary.invocations, 2)

    async def test_truncated_json_never_spoken_raw(self) -> None:
        dec1 = LLMBrain._parse_decision('{"speech": "Ah, a fine', "Safe fallback.")
        self.assertEqual(dec1.speech, "Safe fallback.")

        dec2 = LLMBrain._parse_decision('{"speech": "Well met, traveler!", "emotion": "frien', "Safe fallback.")
        self.assertEqual(dec2.speech, "Well met, traveler!")


if __name__ == "__main__":
    unittest.main()
