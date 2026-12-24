"""Unit tests for Phase E1 (5-minute METRICS logging)."""

from __future__ import annotations

import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.llm_brain import LLMBrain
from src.log_watcher import LogEvent
from src.world_director import _percentile
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestE1Metrics(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_100_samples_exact_p50_p95_and_no_pii(self) -> None:
        director, mem, rcon, brain = await make_director(self.tmp_dir)
        try:
            director.online_players = {"SecretAlice", "SecretBob"}
            director.god_active = True
            director._latest_mspt = 18.45
            director._last_metrics_at = 1000.0
            director._last_metrics_rcon_count = 10
            rcon.metrics_cmd_count = 70  # 60 cmds over 5 minutes = 12.0 cmds/min

            for v in range(1, 101):
                director._reply_latencies_ms.append(float(v))
                brain.metrics_llm_ms.append(float(v) * 2.0)
                rcon.metrics_latencies_ms.append(float(v) * 0.5)
                brain.metrics_fallback_outcomes.append(1 if v % 4 == 0 else 0)

            with self.assertLogs("mc1.director", level="INFO") as logs:
                payload = director._maybe_emit_metrics(1300.0)

            self.assertIsNotNone(payload)
            assert payload is not None
            expected_keys = {
                "reply_ms_p50",
                "reply_ms_p95",
                "llm_ms_p50",
                "llm_ms_p95",
                "fallback_rate",
                "rcon_cmds_per_min",
                "rcon_ms_p95",
                "players",
                "npcs",
                "mspt",
            }
            self.assertEqual(set(payload.keys()), expected_keys)
            self.assertEqual(payload["reply_ms_p50"], 50.0)
            self.assertEqual(payload["reply_ms_p95"], 95.0)
            self.assertEqual(payload["llm_ms_p50"], 100.0)
            self.assertEqual(payload["llm_ms_p95"], 190.0)
            self.assertEqual(payload["fallback_rate"], 0.25)
            self.assertEqual(payload["rcon_cmds_per_min"], 12.0)
            self.assertEqual(payload["rcon_ms_p95"], 47.5)
            self.assertEqual(payload["players"], 2)
            self.assertEqual(payload["npcs"], 1)
            self.assertEqual(payload["mspt"], 18.45)

            metric_lines = [ln for ln in logs.output if "METRICS " in ln]
            self.assertEqual(len(metric_lines), 1)
            raw_json = metric_lines[0].split("METRICS ", 1)[1]
            parsed = json.loads(raw_json)
            self.assertEqual(parsed, payload)
            self.assertNotIn("SecretAlice", raw_json)
            self.assertNotIn("SecretBob", raw_json)
        finally:
            await mem.close()

    async def test_no_metrics_emitted_when_zero_players_online(self) -> None:
        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            director.online_players = set()
            director._last_metrics_at = 1000.0
            director._last_metrics_rcon_count = 0
            rcon.metrics_cmd_count = 50

            with self.assertNoLogs("mc1.director", level="INFO"):
                res = director._maybe_emit_metrics(1305.0)
            self.assertIsNone(res)
            # Window advances cleanly so idle commands do not inflate the next online window
            self.assertEqual(director._last_metrics_at, 1305.0)
            self.assertEqual(director._last_metrics_rcon_count, 50)
        finally:
            await mem.close()

    async def test_interval_gate_and_deque_maxlen_500(self) -> None:
        director, mem, rcon, brain = await make_director(self.tmp_dir)
        try:
            self.assertEqual(director._reply_latencies_ms.maxlen, 500)
            self.assertEqual(rcon.metrics_latencies_ms.maxlen, 500)
            self.assertEqual(brain.metrics_llm_ms.maxlen, 500)
            self.assertEqual(brain.metrics_fallback_outcomes.maxlen, 500)

            director.online_players = {"P01"}
            self.assertIsNone(director._maybe_emit_metrics(1000.0))  # baseline init
            self.assertIsNone(director._maybe_emit_metrics(1299.9))  # < 300s
            self.assertIsNotNone(director._maybe_emit_metrics(1300.0))  # == 300s
            self.assertIsNone(_percentile([], 50))
        finally:
            await mem.close()

    async def test_chat_and_rcon_record_metrics_and_snapshot_parses_mspt(self) -> None:
        replies = default_rcon_replies(players=["P01"])
        replies["humanai snapshot 1"] = (
            "SNAPSHOT page=1/1 mspt=14.75 | P:P01,0.5,70.0,0.5,minecraft:overworld,ACTIVE,0"
        )
        rcon = FakeRcon(latency=0.005, replies=replies)
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            ok = await director.refresh_world_snapshot()
            self.assertTrue(ok)
            self.assertEqual(director._latest_mspt, 14.75)

            await director.handle_log_event(LogEvent(kind="chat", player="P01", text="@god hello secret-phrase"))
            if director._chat_tasks:
                await asyncio.gather(*list(director._chat_tasks))

            self.assertEqual(len(director._reply_latencies_ms), 1)
            self.assertGreater(director._reply_latencies_ms[0], 0.0)
            self.assertGreater(rcon.metrics_cmd_count, 0)
            self.assertGreater(len(rcon.metrics_latencies_ms), 0)

            director._last_metrics_at = time.time() - 301.0
            with self.assertLogs("mc1.director", level="INFO") as logs:
                payload = director._maybe_emit_metrics(time.time())
            self.assertIsNotNone(payload)
            raw_json = [ln for ln in logs.output if "METRICS " in ln][0].split("METRICS ", 1)[1]
            self.assertNotIn("secret-phrase", raw_json)
            self.assertNotIn("P01", raw_json)
        finally:
            await mem.close()

    async def test_llm_brain_records_only_successful_llm_latency(self) -> None:
        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            brain = LLMBrain(director.settings)
            self.assertEqual(brain.metrics_llm_ms.maxlen, 500)
            self.assertEqual(brain.metrics_fallback_outcomes.maxlen, 500)

            async def _fake_ok(*_args, **_kwargs):
                await asyncio.sleep(0.01)
                return ('{"speech":"Greetings.","emotion":"solemn","action":{"tool":"none","args":{}}}', "mock_slot")

            async def _fake_fail(*_args, **_kwargs):
                return (None, "offline")

            with patch.object(brain, "_route_combo", side_effect=_fake_ok):
                await brain.decide("sys", [], "ctx", "fb")
            with patch.object(brain, "_route_combo", side_effect=_fake_fail):
                await brain.decide("sys", [], "ctx", "fb")

            self.assertEqual(len(brain.metrics_llm_ms), 1)
            self.assertGreater(brain.metrics_llm_ms[0], 0.0)
            self.assertEqual(list(brain.metrics_fallback_outcomes), [0, 1])
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
