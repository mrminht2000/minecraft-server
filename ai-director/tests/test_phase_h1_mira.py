"""RED->GREEN unit tests for Phase H1 Mira storage sorter Python integration."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import yaml

from src.config import Settings
from src.llm_brain import NpcDecision
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.worker_config import WorkerConfigCatalog
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h1_director(
    tmp_dir: Path,
    *,
    worker_mira: bool = True,
    worker_mode: str = "rotate",
    extra_pct: int = 50,
    rcon: FakeRcon | None = None,
    brain: FakeBrain | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon, FakeBrain]:
    settings = Settings(
        db_path=tmp_dir / "h1.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_mira=worker_mira,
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


class TestH1MiraIntents(unittest.TestCase):
    def test_bilingual_storage_intents(self) -> None:
        self.assertEqual(detect_worker_chat_intent("rương này để gỗ và đá"), "label_chest")
        self.assertEqual(detect_worker_chat_intent("put redstone and ores in this chest"), "label_chest")
        self.assertEqual(detect_worker_chat_intent("rương này là rương chung"), "mark_drop_chest")
        self.assertEqual(detect_worker_chat_intent("mark this chest as drop chest"), "mark_drop_chest")
        self.assertEqual(detect_worker_chat_intent("đề xuất cách chia kho"), "propose_layout")
        self.assertEqual(detect_worker_chat_intent("suggest a storage layout"), "propose_layout")
        self.assertEqual(detect_worker_chat_intent("đồng ý"), "confirm_yes")
        self.assertEqual(detect_worker_chat_intent("confirm"), "confirm_yes")
        self.assertEqual(detect_worker_chat_intent("thôi hủy"), "confirm_no")


class TestH1MiraDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_flag_off_blocks_hiring_and_keeps_barnaby_prompt_unchanged(self) -> None:
        captured_prompts: list[str] = []

        class CapturingBrain(FakeBrain):
            async def decide(self, *, system_prompt, history, user_context, fallback_speech="", fallback_fn=None):
                captured_prompts.append(system_prompt)
                return NpcDecision(
                    speech="Fine wares today!",
                    emotion="friendly",
                    tool="hire_mira",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )

        d, mem, rc, _ = await _make_h1_director(self.tmp_dir, worker_mira=False, brain=CapturingBrain())
        try:
            await d._talk_to_role_npc("P01", "barnaby", "thuê mira dọn kho giúp tôi")
            self.assertTrue(captured_prompts)
            self.assertNotIn("hire_mira", captured_prompts[-1], "Flag OFF must not expose hire_mira to Barnaby")
            self.assertFalse(any("humanai worker create mira" in c for c in rc.log))

            ok, note = await d._hire_mira("P01", via_barnaby=False)
            self.assertFalse(ok)
            self.assertTrue("tắt" in note.lower() or "disabled" in note.lower(), note)
        finally:
            await mem.close()

    async def test_traitor_blocked_even_when_flag_on(self) -> None:
        d, mem, rc, _ = await _make_h1_director(self.tmp_dir, worker_mira=True)
        try:
            await mem.adjust_reputation("P01", -30, "valoria_guild")
            ok, _note = await d._hire_mira("P01", via_barnaby=True)
            self.assertFalse(ok)
            self.assertFalse(any("humanai worker create mira" in c for c in rc.log))
            ok2, _ = await d._hire_mira("P01", via_barnaby=False)
            self.assertFalse(ok2)
        finally:
            await mem.close()

    async def test_barnaby_unlocks_rehire_via_mention_and_zone_enforced(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        rc.command_map = {}
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai builder sel "):
                return "SEL dim=minecraft:overworld pos1=0,64,0 pos2=20,74,20"
            if cmd.startswith("humanai worker create "):
                return "CREATED id=mira-p01 extra=false mult=1.00"
            if cmd.startswith("humanai worker setzone "):
                return "ZONE_SET id=mira-p01"
            if cmd.startswith("humanai worker placekit "):
                return "KIT_PLACED id=mira-p01 used=1"
            if cmd.startswith("humanai mira placedrop "):
                return "DROP_KIT_PLACED id=mira-p01 used=2"
            if cmd.startswith("humanai mira start "):
                return "MIRA_STARTED id=mira-p01 chunks=4"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _, _ = await _make_h1_director(self.tmp_dir, worker_mira=True, rcon=rc)
        try:
            # Before Barnaby unlock, direct rehire without Barnaby refuses
            ok_pre, _ = await d._hire_mira("P01", via_barnaby=False)
            self.assertFalse(ok_pre)

            # First hire via Barnaby unlocks KV + creates contract + starts Mira + preseeds skin
            ok, _note = await d._hire_mira("P01", via_barnaby=True)
            self.assertTrue(ok)
            self.assertTrue(await mem.get_kv("worker_unlocked:mira:p01"))
            self.assertTrue(any("humanai worker create mira Mira P01" in c for c in rc.log))
            self.assertTrue(any("humanai mira start mira-p01" in c for c in rc.log))

            # Subsequent @mira call works without Barnaby
            rc.log.clear()
            ok_re, _ = await d._hire_mira("P01", via_barnaby=False)
            self.assertTrue(ok_re)
        finally:
            await mem.close()

    async def test_propose_layout_requires_same_player_confirmation(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai mira propose "):
                return "PROPOSAL 10,64,10=wood;12,64,10=stone"
            if cmd.startswith("humanai mira labelpos "):
                return "LABELED id=mira-p01"
            if cmd.startswith("humanai mira status "):
                return "MIRA id=mira-p01 phase=IDLE chests=4 moved=10 paidUnits=44 totalUnits=10 wages=1 escrow=0 scans=1 scanMs=1 hasWork=false paused=false"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _, _ = await _make_h1_director(self.tmp_dir, worker_mira=True, rcon=rc)
        try:
            d._active_workers["mira"] = {"mc_name": "Mira", "owner": "P01", "worker_type": "mira", "contract_id": "mira-p01"}
            await d._handle_mira_chat("P01", "@mira đề xuất cách chia kho")
            self.assertFalse(any("humanai mira labelpos " in c for c in rc.log), "Must NOT place signs before confirmation")

            # Another player's "yes" MUST be ignored!
            await d._handle_mira_chat("P02", "@mira yes")
            self.assertFalse(any("humanai mira labelpos " in c for c in rc.log))

            # Owner's explicit confirmation applies both proposed labels!
            await d._handle_mira_chat("P01", "@mira đồng ý")
            label_cmds = [c for c in rc.log if "humanai mira labelpos " in c]
            self.assertEqual(len(label_cmds), 2, f"Expected 2 labelpos commands: {rc.log}")
        finally:
            await mem.close()

    async def test_multiple_mode_quotes_isolde_at_36_stacks_per_emerald(self) -> None:
        d, mem, _, _ = await _make_h1_director(self.tmp_dir, worker_mira=True, worker_mode="multiple", extra_pct=50)
        try:
            quote = d._format_mira_extra_quote("vi")
            self.assertIn("Isolde", quote)
            self.assertIn("36", quote)
        finally:
            await mem.close()

    async def test_old_jar_unknown_synccats_swallowed_and_price_reload_updates_quote(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai mira synccats ") or cmd.startswith("humanai worker "):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _, _ = await _make_h1_director(self.tmp_dir, worker_mira=True, rcon=rc)
        try:
            # Must NOT raise on old JAR!
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai mira synccats " in c for c in rc.log))

            # Price reload changes quote & sync JSON
            p = self.tmp_dir / "workers.yaml"
            data = yaml.safe_load((PERSONAS_DIR / "workers.yaml").read_text(encoding="utf-8"))
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            cat = WorkerConfigCatalog(p)
            data["worker_types"]["mira"]["prices"]["stacks_per_emerald"] = 30
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            cat.reload()
            self.assertIn("30", cat.format_quote("mira", "en"))
            self.assertEqual(json.loads(cat.to_java_sync_json())["mira"]["stacks_per_emerald"], 30)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
