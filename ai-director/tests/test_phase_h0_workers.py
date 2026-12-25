"""RED->GREEN unit tests for Phase H0.5 & H0.6 (workers.yaml, AI_WORKER_* config, chat, upkeep)."""

from __future__ import annotations

import logging
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from src.config import load_settings
from src.log_watcher import parse_line_event
from src.worker_chat import (
    WorkerChatContext,
    WorkerProactiveLimiter,
    build_worker_return_summary,
    detect_worker_chat_intent,
    needs_worker_confirmation,
)
from src.worker_config import WorkerConfigCatalog
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestH0WorkerEnvConfig(unittest.TestCase):
    def test_defaults_and_feature_flags_all_off(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            s = load_settings()
        self.assertEqual(s.worker_mode, "rotate")
        self.assertEqual(s.worker_rotate_minutes, 30)
        self.assertEqual(s.worker_max_per_type, 2)
        self.assertEqual(s.worker_max_online, 6)
        self.assertEqual(s.worker_extra_price_percent, 50)
        self.assertEqual(s.worker_extra_max_mspt, 35.0)
        # All new worker/companion/Bram-v2 flags default OFF
        self.assertFalse(s.worker_mira)
        self.assertFalse(s.worker_tomas)
        self.assertFalse(s.worker_odette)
        self.assertFalse(s.worker_dorin)
        self.assertFalse(s.worker_kestrel)
        self.assertFalse(s.companion_v2)
        self.assertFalse(s.bram_contract_v2)

    def test_min_max_invalid_and_empty_values(self) -> None:
        # Min clamp
        with patch.dict(os.environ, {
            "AI_WORKER_MODE": "rotate",
            "AI_WORKER_ROTATE_MINUTES": "1",
            "AI_WORKER_MAX_PER_TYPE": "0",
            "AI_WORKER_MAX_ONLINE": "0",
            "AI_WORKER_EXTRA_PRICE_PERCENT": "-5",
            "AI_WORKER_EXTRA_MAX_MSPT": "1",
        }, clear=True):
            s = load_settings()
            self.assertEqual(s.worker_rotate_minutes, 5)
            self.assertEqual(s.worker_max_per_type, 1)
            self.assertEqual(s.worker_max_online, 1)
            self.assertEqual(s.worker_extra_price_percent, 0)
            self.assertEqual(s.worker_extra_max_mspt, 10.0)

        # Max clamp
        with patch.dict(os.environ, {
            "AI_WORKER_MODE": "multiple",
            "AI_WORKER_ROTATE_MINUTES": "999",
            "AI_WORKER_MAX_PER_TYPE": "99",
            "AI_WORKER_MAX_ONLINE": "99",
            "AI_WORKER_EXTRA_PRICE_PERCENT": "999",
            "AI_WORKER_EXTRA_MAX_MSPT": "99",
        }, clear=True):
            s = load_settings()
            self.assertEqual(s.worker_mode, "multiple")
            self.assertEqual(s.worker_rotate_minutes, 240)
            self.assertEqual(s.worker_extra_price_percent, 500)
            self.assertEqual(s.worker_extra_max_mspt, 50.0)

        # Invalid & empty
        with patch.dict(os.environ, {
            "AI_WORKER_MODE": "bogus",
            "AI_WORKER_ROTATE_MINUTES": "abc",
            "AI_WORKER_MAX_PER_TYPE": "",
            "AI_WORKER_MAX_ONLINE": "nope",
            "AI_WORKER_EXTRA_PRICE_PERCENT": "xyz",
            "AI_WORKER_EXTRA_MAX_MSPT": "",
        }, clear=True):
            s = load_settings()
            self.assertEqual(s.worker_mode, "rotate")
            self.assertEqual(s.worker_rotate_minutes, 30)
            self.assertEqual(s.worker_max_per_type, 2)
            self.assertEqual(s.worker_max_online, 6)
            self.assertEqual(s.worker_extra_price_percent, 50)
            self.assertEqual(s.worker_extra_max_mspt, 35.0)


class TestH0WorkersYamlCatalog(unittest.TestCase):
    def test_real_yaml_has_6_types_and_12_unique_characters(self) -> None:
        real_path = Path(__file__).resolve().parents[1] / "personas" / "workers.yaml"
        cat = WorkerConfigCatalog(real_path)
        self.assertEqual(set(cat.worker_types.keys()), {"mira", "tomas", "odette", "dorin", "kestrel", "bram"})
        self.assertEqual(len(cat.characters), 12)
        mc_names = [c["mc_name"].lower() for c in cat.characters.values()]
        self.assertEqual(len(mc_names), len(set(mc_names)), "All 12 worker mc_names must be distinct")
        # Default spec prices match H1-H5
        self.assertEqual(cat.get_price("mira", "stacks_per_emerald"), 54)
        self.assertEqual(cat.get_price("tomas", "crops_per_emerald"), 128)
        self.assertEqual(cat.get_price("tomas", "animals_per_emerald"), 16)
        self.assertEqual(cat.get_price("odette", "fee_pct_default"), 30)
        # Quote text & sync JSON reflect values
        self.assertIn("54", cat.format_quote("mira", "en"))
        self.assertIn("128", cat.format_quote("tomas", "vi"))
        synced = cat.to_java_sync_json()
        self.assertIn('"mira"', synced)
        self.assertIn('"crops_per_emerald":128', synced.replace(" ", ""))

    def test_bad_fields_warn_and_fallback_without_crashing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "workers.yaml"
            bad.write_text(yaml.safe_dump({
                "worker_types": {
                    "mira": {"prices": {"stacks_per_emerald": -5}},
                    "tomas": {"prices": {"crops_per_emerald": "not_an_int"}},
                    "odette": {"prices": {}},
                },
                "characters": [],
            }), encoding="utf-8")
            with self.assertLogs("mc1.workers", level=logging.WARNING) as cm:
                cat = WorkerConfigCatalog(bad)
            joined = "\n".join(cm.output)
            self.assertIn("stacks_per_emerald", joined)
            self.assertIn("crops_per_emerald", joined)
            self.assertEqual(cat.get_price("mira", "stacks_per_emerald"), 54)
            self.assertEqual(cat.get_price("tomas", "crops_per_emerald"), 128)

    def test_price_change_updates_quote_sync_and_notifies_online_vs_offline(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "workers.yaml"
            real_path = Path(__file__).resolve().parents[1] / "personas" / "workers.yaml"
            data = yaml.safe_load(real_path.read_text(encoding="utf-8"))
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            cat = WorkerConfigCatalog(p)
            self.assertIn("54", cat.format_quote("mira", "en"))
            # Modify price on disk & reload
            data["worker_types"]["mira"]["prices"]["stacks_per_emerald"] = 40
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            changed = cat.reload()
            self.assertIn("mira", changed)
            self.assertIn("40", cat.format_quote("mira", "en"))
            self.assertIn('"stacks_per_emerald":40', cat.to_java_sync_json().replace(" ", ""))
            # Pending notice only marks online owners as notified; offline waits for rejoin
            cat.record_price_update_for_contract("mira:alice", "mira", 40)
            self.assertEqual(cat.pop_price_notice_if_ready("mira:alice", is_online=False, lang="en"), None)
            notice = cat.pop_price_notice_if_ready("mira:alice", is_online=True, lang="en")
            self.assertIsNotNone(notice)
            self.assertIn("40", notice or "")
            self.assertIsNone(cat.pop_price_notice_if_ready("mira:alice", is_online=True, lang="en"))


class TestH0WorkerChatAndLogEvents(unittest.TestCase):
    def test_bilingual_intents_and_confirm_gate(self) -> None:
        self.assertEqual(detect_worker_chat_intent("how much do you cost?"), "ask_price")
        self.assertEqual(detect_worker_chat_intent("giá bao nhiêu vậy"), "ask_price")
        self.assertEqual(detect_worker_chat_intent("pause working"), "pause")
        self.assertEqual(detect_worker_chat_intent("tạm dừng đi"), "pause")
        self.assertEqual(detect_worker_chat_intent("expand the zone"), "expand_zone")
        self.assertEqual(detect_worker_chat_intent("mở rộng vùng đào"), "expand_zone")
        self.assertEqual(detect_worker_chat_intent("quit and return my items"), "stop")
        self.assertEqual(detect_worker_chat_intent("nghỉ việc đi"), "stop")
        self.assertTrue(needs_worker_confirmation("expand_zone"))
        self.assertTrue(needs_worker_confirmation("change_task"))
        self.assertFalse(needs_worker_confirmation("ask_price"))
        self.assertFalse(needs_worker_confirmation("status"))

    def test_proactive_banter_limiter_and_return_summary_once(self) -> None:
        lim = WorkerProactiveLimiter(cooldown_sec=300.0, max_dist=16.0)
        self.assertTrue(lim.can_speak("tomas", "P01", dist=10.0, in_combat=False, now=1000.0))
        self.assertFalse(lim.can_speak("tomas", "P01", dist=10.0, in_combat=False, now=1100.0))
        self.assertFalse(lim.can_speak("tomas", "P01", dist=20.0, in_combat=False, now=1400.0))
        self.assertFalse(lim.can_speak("tomas", "P01", dist=8.0, in_combat=True, now=1400.0))
        self.assertTrue(lim.can_speak("tomas", "P01", dist=8.0, in_combat=False, now=1400.0))
        msg_en = build_worker_return_summary(WorkerChatContext("Tomas", "tomas", 256, 2, 12, "idle"), "en")
        msg_vi = build_worker_return_summary(WorkerChatContext("Tomas", "tomas", 256, 2, 12, "idle"), "vi")
        self.assertIn("256", msg_en)
        self.assertIn("12", msg_en)
        self.assertIn("256", msg_vi)

    def test_log_watcher_parses_worker_and_nav_rescue_events(self) -> None:
        e1 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] WORKER_WAKE mira Alice mira")
        e2 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] WORKER_LOW_PAY tomas Alice remaining=2")
        e3 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] WORKER_IDLE_LOGOUT dorin Alice dorin")
        e4 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] NAV_RESCUE Mira x=10 y=64 z=-5 dim=minecraft:overworld")
        self.assertIsNotNone(e1)
        self.assertEqual(e1.kind, "worker_wake")
        self.assertEqual(e2.kind, "worker_low_pay")
        self.assertEqual(e3.kind, "worker_idle_logout")
        self.assertEqual(e4.kind, "nav_rescue")


class TestH0DirectorWorkerUpkeep(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_workers_excluded_from_managed_players_and_upkeep_runs_with_zero_online(self) -> None:
        rcon = FakeRcon(replies=default_rcon_replies(players=[]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            # All 12 worker mc_names are managed bots (excluded from real players/sleep/spawn/METRICS)
            for name in ("mira", "isolde", "tomas", "alder", "odette", "lucan", "dorin", "brokk", "kestrel", "wren", "bram", "rurik"):
                self.assertIn(name, director._managed_bot_names)

            # Startup sync pushes config & prices (and ignores unknown cmd safely for 2-way compat!)
            await director._sync_worker_config_to_java()
            self.assertTrue(any("humanai worker config " in c for c in rcon.log))
            self.assertTrue(any("humanai worker syncprices " in c for c in rcon.log))

            # Queue wake when 0 real players online -> worker spawns with skin pre-seeded, >= 10s spacing!
            director.online_players = set()
            rcon.log.clear()
            director._queue_worker_wake("mira", "Alice", "mira")
            director._queue_worker_wake("tomas", "Bob", "tomas")
            await director._tick_workers(1000.0)
            spawn_mira = [c for c in rcon.log if "player Mira spawn " in c]
            spawn_tomas = [c for c in rcon.log if "player Tomas spawn " in c]
            self.assertEqual(len(spawn_mira), 1, f"Expected Mira to wake with 0 players online: {rcon.log}")
            self.assertEqual(len(spawn_tomas), 0, "10s spacing must defer second worker spawn")
            await director._tick_workers(1011.0)
            spawn_tomas2 = [c for c in rcon.log if "player Tomas spawn " in c]
            self.assertEqual(len(spawn_tomas2), 1, "Second worker spawns after 10s gap")
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
