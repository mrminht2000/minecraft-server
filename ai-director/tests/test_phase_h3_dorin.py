"""RED->GREEN unit tests for Phase H3 Dorin Tunnel Miner Python integration."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.config import Settings
from src.log_watcher import parse_line_event
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.worker_config import WorkerConfigCatalog
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h3_director(
    tmp_dir: Path,
    *,
    worker_dorin: bool = True,
    message_lang: str = "en",
    rcon: FakeRcon | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon]:
    settings = Settings(
        db_path=tmp_dir / "h3.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_dorin=worker_dorin,
        message_lang=message_lang,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
    d = WorldDirector(settings, rc, mem, FakeBrain())  # type: ignore[arg-type]
    d.online_players = {"P01", "P02"}
    d.player_positions["P01"] = (0.0, 64.0, 0.0, "minecraft:overworld")
    return d, mem, rc


class TestH3DorinConfigAndIntents(unittest.TestCase):
    def test_workers_yaml_dorin_rate_128(self) -> None:
        cat = WorkerConfigCatalog(PERSONAS_DIR / "workers.yaml")
        self.assertEqual(cat.get_price("dorin", "blocks_per_emerald", 64), 128)
        self.assertIn("bpe=128", cat.to_dorin_synccfg_str())

    def test_log_watcher_parses_dorin_events(self) -> None:
        e1 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] DORIN_STOP_REASON dorin P01 no_cobble @1,60,-2")
        self.assertIsNotNone(e1)
        self.assertEqual(e1.kind, "dorin_stop_reason")
        e2 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] DORIN_TORCH_MISSING dorin P01")
        self.assertIsNotNone(e2)
        self.assertEqual(e2.kind, "dorin_torch_missing")
        e3 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] DORIN_PICKAXE_RETURNED dorin P01")
        self.assertIsNotNone(e3)
        self.assertEqual(e3.kind, "dorin_pickaxe_returned")

    def test_bilingual_dorin_intents_and_vi_negation(self) -> None:
        self.assertEqual(detect_worker_chat_intent("đào hầm ngang 200 khối về hướng Bắc 2x3"), "dig_tunnel")
        self.assertEqual(detect_worker_chat_intent("dig stairs down 50 blocks north"), "dig_tunnel")
        self.assertEqual(detect_worker_chat_intent("được phép đào quặng"), "mine_ores_on")
        self.assertEqual(detect_worker_chat_intent("đừng đào quặng"), "mine_ores_off")
        self.assertEqual(detect_worker_chat_intent("mine ores on"), "mine_ores_on")
        self.assertEqual(detect_worker_chat_intent("don't mine ores"), "mine_ores_off")
        self.assertEqual(detect_worker_chat_intent("bỏ bớt đá vụn"), "discard_cobble_on")
        self.assertEqual(detect_worker_chat_intent("keep cobble"), "discard_cobble_off")


class TestH3DorinDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_flag_off_syncs_false_and_blocks_hire_and_chat(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        d, mem, _ = await _make_h3_director(self.tmp_dir, worker_dorin=False, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai dorin flag false" in c for c in rc.log))
            ok, _ = await d._hire_dorin("P01", via_orin=True)
            self.assertFalse(ok)
            rc.log.clear()
            await d._handle_dorin_chat("P01", "@dorin dig north 100")
            self.assertFalse(any("humanai worker create dorin" in c for c in rc.log))
        finally:
            await mem.close()

    async def test_orin_unlock_and_confirmation_gate_echoes_plan_and_ore_question(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai worker create dorin"):
                return "CREATED id=dorin-p01 extra=false mult=1.00"
            if cmd.startswith("humanai dorin "):
                return "OK"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h3_director(self.tmp_dir, worker_dorin=True, message_lang="vi", rcon=rc)
        try:
            ok, _ = await d._hire_dorin("P01", via_orin=True)
            self.assertTrue(ok)
            self.assertTrue(await mem.get_kv("worker_unlocked:dorin:p01"))

            # Dig tunnel request MUST open confirmation gate echoing direction, length, profile, est price & ore opt-in question
            rc.log.clear()
            await d._handle_dorin_chat("P01", "@dorin đào hầm ngang 128 khối về hướng bắc 2x3")
            self.assertFalse(any("humanai dorin addsegment" in c for c in rc.log))
            joined = "\n".join(rc.log)
            self.assertIn("north", joined.lower())
            self.assertIn("128", joined)
            self.assertIn("2x3", joined.lower())
            self.assertIn("quặng", joined.lower())

            # P02 saying yes must NOT confirm P01's tunnel!
            rc.log.clear()
            await d._handle_dorin_chat("P02", "@dorin đồng ý")
            self.assertFalse(any("humanai dorin addsegment" in c for c in rc.log))

            # P01 confirming queues segment & starts Dorin
            rc.log.clear()
            await d._handle_dorin_chat("P01", "@dorin đồng ý")
            self.assertTrue(any("humanai dorin addsegment dorin-p01 horizontal north 128 2x3" in c for c in rc.log), rc.log)
            self.assertTrue(any("humanai dorin start dorin-p01" in c for c in rc.log), rc.log)

            # Toggle mineores / discardcobble
            rc.log.clear()
            await d._handle_dorin_chat("P01", "@dorin đừng đào quặng")
            self.assertTrue(any("humanai dorin mineores dorin-p01 false" in c for c in rc.log), rc.log)
            rc.log.clear()
            await d._handle_dorin_chat("P01", "@dorin bỏ bớt đá vụn")
            self.assertTrue(any("humanai dorin discardcobble dorin-p01 true" in c for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_parse_tunnel_request_stairs_and_segment_cap(self) -> None:
        parsed = WorldDirector._parse_dorin_tunnel_request("đào cầu thang xuống 118 khối hướng đông 3x3")
        self.assertEqual(parsed, ("stairs_down", "east", 118, "3x3"))
        clamped = WorldDirector._parse_dorin_tunnel_request("dig north 5000 blocks 1x2")
        self.assertEqual(clamped, ("horizontal", "north", 1024, "1x2"))

    async def test_old_jar_unknown_dorin_cmd_swallowed(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith(("humanai dorin ", "humanai odette ", "humanai worker ", "humanai mira ", "humanai tomas ")):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h3_director(self.tmp_dir, worker_dorin=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai dorin flag true" in c for c in rc.log))
            self.assertTrue(any("humanai dorin synccfg bpe=128" in c for c in rc.log))
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
