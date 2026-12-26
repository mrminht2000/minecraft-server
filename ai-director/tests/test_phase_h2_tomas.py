"""RED->GREEN unit tests for Phase H2 Tomas farmhand & herd tender Python integration."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import yaml

from src.config import Settings
from src.llm_brain import NpcDecision
from src.log_watcher import parse_line_event
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.worker_config import WorkerConfigCatalog
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h2_director(
    tmp_dir: Path,
    *,
    worker_tomas: bool = True,
    worker_mode: str = "rotate",
    extra_pct: int = 50,
    rcon: FakeRcon | None = None,
    brain: FakeBrain | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon, FakeBrain]:
    settings = Settings(
        db_path=tmp_dir / "h2.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_tomas=worker_tomas,
        worker_mode=worker_mode,
        worker_extra_price_percent=extra_pct,
        worker_max_per_type=2,
        worker_max_online=6,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
    br = brain or FakeBrain()
    d = WorldDirector(settings, rc, mem, br)  # type: ignore[arg-type]
    d.online_players = {"P01", "P02"}
    d.player_positions["P01"] = (10.0, 64.0, 10.0, "minecraft:overworld")
    d.player_positions["P02"] = (12.0, 64.0, 10.0, "minecraft:overworld")
    return d, mem, rc, br


class TestH2TomasIntentsAndEvents(unittest.TestCase):
    def test_bilingual_farm_and_herd_intents(self) -> None:
        self.assertEqual(detect_worker_chat_intent("đừng dùng bone meal nữa"), "bonemeal_off")
        self.assertEqual(detect_worker_chat_intent("don't use bone meal"), "bonemeal_off")
        self.assertEqual(detect_worker_chat_intent("no bone meal"), "bonemeal_off")
        self.assertEqual(detect_worker_chat_intent("dùng bone meal đi"), "bonemeal_on")
        self.assertEqual(detect_worker_chat_intent("use bone meal"), "bonemeal_on")
        self.assertEqual(detect_worker_chat_intent("cho thú ăn đi"), "feeding_on")
        self.assertEqual(detect_worker_chat_intent("feed the animals"), "feeding_on")
        self.assertEqual(detect_worker_chat_intent("ngừng cho thú ăn"), "feeding_off")
        self.assertEqual(detect_worker_chat_intent("stop feeding animals"), "feeding_off")
        self.assertEqual(detect_worker_chat_intent("giới hạn chuồng 12 con"), "set_pen_cap")
        self.assertEqual(detect_worker_chat_intent("cap the pen at 18"), "set_pen_cap")
        self.assertEqual(detect_worker_chat_intent("thêm ruộng này"), "add_field")
        self.assertEqual(detect_worker_chat_intent("add this field"), "add_field")
        self.assertEqual(detect_worker_chat_intent("đồng ý"), "confirm_yes")
        self.assertEqual(detect_worker_chat_intent("thôi hủy"), "confirm_no")

    def test_log_watcher_parses_worker_produce_full(self) -> None:
        ev = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] WORKER_PRODUCE_FULL tomas Alice")
        self.assertIsNotNone(ev)
        self.assertEqual(ev.kind, "worker_produce_full")
        self.assertEqual(ev.player, "Alice")
        self.assertEqual(ev.text, "tomas")


class TestH2TomasDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_flag_off_blocks_hiring_keeps_freya_prompt_and_releases_chunks(self) -> None:
        captured_prompts: list[str] = []

        class CapturingBrain(FakeBrain):
            async def decide(self, *, system_prompt, history, user_context, fallback_speech="", fallback_fn=None):
                captured_prompts.append(system_prompt)
                return NpcDecision(
                    speech="Fresh harvests today!",
                    emotion="friendly",
                    tool="hire_tomas",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )

        d, mem, rc, _ = await _make_h2_director(self.tmp_dir, worker_tomas=False, brain=CapturingBrain())
        try:
            await d._talk_to_role_npc("P01", "freya", "thuê tomas làm ruộng giúp tôi")
            self.assertTrue(captured_prompts)
            self.assertNotIn("hire_tomas", captured_prompts[-1], "Flag OFF must not expose hire_tomas to Freya")
            self.assertFalse(any("humanai worker create tomas" in c for c in rc.log))

            ok, note = await d._hire_tomas("P01", via_freya=False)
            self.assertFalse(ok)
            self.assertTrue("tắt" in note.lower() or "disabled" in note.lower(), note)

            rc.log.clear()
            await d._sync_worker_config_to_java()
            self.assertTrue(
                any("humanai tomas releaseall" in c for c in rc.log),
                f"Flag OFF startup sync must release forced chunks: {rc.log}",
            )
        finally:
            await mem.close()

    async def test_traitor_blocked_even_when_flag_on(self) -> None:
        d, mem, rc, _ = await _make_h2_director(self.tmp_dir, worker_tomas=True)
        try:
            await mem.adjust_reputation("P01", -30, "valoria_guild")
            ok, _ = await d._hire_tomas("P01", via_freya=True)
            self.assertFalse(ok)
            self.assertFalse(any("humanai worker create tomas" in c for c in rc.log))
            ok2, _ = await d._hire_tomas("P01", via_freya=False)
            self.assertFalse(ok2)
        finally:
            await mem.close()

    async def test_freya_unlocks_rehire_via_mention_and_zone_enforced(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai builder sel "):
                return "SEL dim=minecraft:overworld pos1=0,64,0 pos2=20,68,20"
            if cmd.startswith("humanai worker create "):
                return "CREATED id=tomas-p01 extra=false mult=1.00"
            if cmd.startswith("humanai worker setzone "):
                return "ZONE_SET id=tomas-p01"
            if cmd.startswith("humanai tomas addfield "):
                return "FIELD_ADDED id=tomas-p01 count=1 chunks=4"
            if cmd.startswith("humanai worker placekit "):
                return "KIT_PLACED id=tomas-p01 used=1"
            if cmd.startswith("humanai tomas placechests "):
                return "FARM_CHESTS_PLACED id=tomas-p01"
            if cmd.startswith("humanai tomas start "):
                return "TOMAS_STARTED id=tomas-p01 chunks=4"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _, _ = await _make_h2_director(self.tmp_dir, worker_tomas=True, rcon=rc)
        try:
            # Before Freya unlock, direct @tomas hire refuses
            ok_pre, _ = await d._hire_tomas("P01", via_freya=False)
            self.assertFalse(ok_pre)

            # First hire via Freya unlocks KV + creates contract + adds field + starts Tomas
            ok, _note = await d._hire_tomas("P01", via_freya=True)
            self.assertTrue(ok)
            self.assertTrue(await mem.get_kv("worker_unlocked:tomas:p01"))
            self.assertTrue(any("humanai worker create tomas Tomas P01" in c for c in rc.log))
            self.assertTrue(any("humanai tomas addfield tomas-p01" in c for c in rc.log))
            self.assertTrue(any("humanai tomas start tomas-p01" in c for c in rc.log))

            # Subsequent @tomas rehire works without Freya
            rc.log.clear()
            ok_re, _ = await d._hire_tomas("P01", via_freya=False)
            self.assertTrue(ok_re)
        finally:
            await mem.close()

    async def test_field_over_64x16x64_rejected_before_worker_create(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai builder sel "):
                return "SEL dim=minecraft:overworld pos1=0,64,0 pos2=64,79,63"  # 65x16x64 -> exceeds max!
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _, _ = await _make_h2_director(self.tmp_dir, worker_tomas=True, rcon=rc)
        try:
            ok, note = await d._hire_tomas("P01", via_freya=True)
            self.assertFalse(ok)
            self.assertIn("64", note)
            self.assertFalse(any("humanai worker create tomas" in c for c in rc.log))
        finally:
            await mem.close()

    async def test_bonemeal_feeding_confirm_gate_and_pen_cap_clamp(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai tomas bonemeal "):
                return "BONEMEAL_SET id=tomas-p01 allowed=false"
            if cmd.startswith("humanai tomas feeding "):
                return "FEEDING_SET id=tomas-p01"
            if cmd.startswith("humanai tomas status "):
                return "TOMAS id=tomas-p01 phase=IDLE harvested=0 fed=0 forced=4 produceFull=false"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _, _ = await _make_h2_director(self.tmp_dir, worker_tomas=True, rcon=rc)
        try:
            d._active_workers["tomas"] = {
                "mc_name": "Tomas",
                "owner": "P01",
                "worker_type": "tomas",
                "contract_id": "tomas-p01",
            }
            # Direct bonemeal toggle
            await d._handle_tomas_chat("P01", "@tomas đừng dùng bone meal")
            self.assertTrue(
                any("humanai tomas bonemeal tomas-p01 false" in c for c in rc.log),
                f"Expected bonemeal false command: {rc.log}",
            )

            # Feeding requires 60s player-scoped confirm gate (P02 CANNOT confirm P01!)
            rc.log.clear()
            await d._handle_tomas_chat("P01", "@tomas cho thú ăn đi")
            self.assertFalse(any("humanai tomas feeding " in c for c in rc.log), "Must confirm before enabling feeding")
            await d._handle_tomas_chat("P02", "@tomas đồng ý")
            self.assertFalse(any("humanai tomas feeding " in c for c in rc.log), "Player B must NOT confirm Player A")
            await d._handle_tomas_chat("P01", "@tomas đồng ý")
            self.assertTrue(
                any("humanai tomas feeding tomas-p01 true" in c for c in rc.log),
                f"Expected feeding true after owner confirm: {rc.log}",
            )

            # Pen cap sets feeding true <cap> clamped <= 24
            rc.log.clear()
            await d._handle_tomas_chat("P01", "@tomas giới hạn chuồng 12 con")
            self.assertTrue(
                any("humanai tomas feeding tomas-p01 true 12" in c for c in rc.log),
                f"Expected cap 12 command: {rc.log}",
            )
            rc.log.clear()
            await d._handle_tomas_chat("P01", "@tomas giới hạn chuồng 40 con")
            self.assertTrue(
                any("humanai tomas feeding tomas-p01 true 24" in c for c in rc.log),
                f"Expected cap clamped to 24: {rc.log}",
            )
        finally:
            await mem.close()

    async def test_multiple_mode_quotes_alder_at_85_crops_and_10_animals(self) -> None:
        d, mem, _, _ = await _make_h2_director(self.tmp_dir, worker_tomas=True, worker_mode="multiple", extra_pct=50)
        try:
            quote = d._format_tomas_extra_quote("vi")
            self.assertIn("Alder", quote)
            self.assertIn("85", quote)
            self.assertIn("10", quote)
        finally:
            await mem.close()

    async def test_old_jar_unknown_releaseall_swallowed_and_price_reload(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai tomas ") or cmd.startswith("humanai mira ") or cmd.startswith("humanai worker "):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _, _ = await _make_h2_director(self.tmp_dir, worker_tomas=False, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai tomas releaseall" in c for c in rc.log))

            p = self.tmp_dir / "workers.yaml"
            data = yaml.safe_load((PERSONAS_DIR / "workers.yaml").read_text(encoding="utf-8"))
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            cat = WorkerConfigCatalog(p)
            data["worker_types"]["tomas"]["prices"]["crops_per_emerald"] = 96
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            cat.reload()
            self.assertIn("96", cat.format_quote("tomas", "en"))
            self.assertEqual(json.loads(cat.to_java_sync_json())["tomas"]["crops_per_emerald"], 96)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
