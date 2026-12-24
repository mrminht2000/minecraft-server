"""Unit tests for Phase F (Bram MOVE audit command & safety invariants)."""

from __future__ import annotations

import argparse
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from src.config import Settings
from src.llm_brain import NpcDecision
from src.rcon_client import is_readonly_command
from tests.fakes import make_director


def _load_f3_module() -> ModuleType:
    candidates = [
        Path(__file__).resolve().parents[2] / "scripts" / "test-bram-move-f3.py",
        Path("/repo/scripts/test-bram-move-f3.py"),
    ]
    script_path = next((p for p in candidates if p.is_file()), candidates[0])
    spec = importlib.util.spec_from_file_location("test_bram_move_f3", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["test_bram_move_f3"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestF1AuditAndDefaults(unittest.TestCase):
    def test_builder_audit_is_readonly_command(self) -> None:
        self.assertTrue(is_readonly_command("humanai builder audit Bram"))
        self.assertFalse(is_readonly_command("humanai builder start Bram P01 move journeyman none north"))

    def test_bram_move_enabled_defaults_false(self) -> None:
        self.assertFalse(Settings().bram_move_enabled)


class TestF3HarnessLogic(unittest.TestCase):
    def test_conservation_fails_on_single_extra_unit(self) -> None:
        mod = _load_f3_module()
        ok, dupe, loss = mod.check_conservation(100, src=40, dst=30, escrow=20, chest_items=11, max_loss=5)
        self.assertFalse(ok)
        self.assertEqual(dupe, 1)
        self.assertEqual(loss, -1)

        ok_exact, dupe2, loss2 = mod.check_conservation(100, src=40, dst=30, escrow=20, chest_items=10, max_loss=0)
        self.assertTrue(ok_exact)
        self.assertEqual(dupe2, 0)
        self.assertEqual(loss2, 0)

    def test_parse_chest_items_count(self) -> None:
        mod = _load_f3_module()
        raw = '5000, 100, 5000 has the following block data: [{Slot: 0b, id: "minecraft:stone", count: 64}, {Slot: 1b, id: "minecraft:oak_door", count: 1}, {Slot: 2b, id: "minecraft:torch"}]'
        self.assertEqual(mod.parse_chest_items_count(raw), 66)
        self.assertEqual(mod.parse_chest_items_count("Found no elements matching Items"), 0)

    def test_run_suite_save_all_respawn_f3_chest_and_f6_coords(self) -> None:
        mod = _load_f3_module()

        class FakeRcon:
            def __init__(self, host: str, port: int, password: str, timeout: float = 10.0) -> None:
                self.cmds: list[str] = []
                self.after_restart = False
                self.online: set[str] = set()
                self.f6_omit_coords = True

            def connect(self) -> None:
                pass

            def close(self) -> None:
                pass

            def cmd(self, command: str) -> str:
                self.cmds.append(command)
                if command.startswith("player ") and " spawn " in command:
                    name = command.split()[1]
                    self.online.add(name)
                    return "Spawned"
                if command == "list":
                    names = ", ".join(sorted(self.online))
                    return f"There are {len(self.online)} of a max of 20 players online: {names}"
                if command.startswith("execute if block "):
                    if "minecraft:chest" in command:
                        return "Test passed"
                    return "Test passed"
                if command.startswith("humanai builder status "):
                    return "IDLE"
                if command.startswith("humanai builder audit "):
                    return "mode=MOVE remaining=0 escrow=0 placed=0"
                if command.startswith("humanai builder start "):
                    if "1540" in command:
                        return "ERR blocked_target" if self.f6_omit_coords else "ERR blocked_target 1542 101 5002"
                    return "OK"
                if command.startswith("data get block ") and command.endswith(" Items"):
                    return "has the following block data: []"
                return ""

        fake_instance = FakeRcon("127.0.0.1", 25575, "pw")

        def fake_restart(container: str, hard_kill: bool, wait_ready) -> None:
            fake_instance.online.clear()
            fake_instance.after_restart = True
            wait_ready()

        args = argparse.Namespace(
            host="127.0.0.1", port=25575, password="pw", container="mc-test-only",
            owner="MoveTester", bot="Bram", base_x=0, base_y=100, base_z=5000,
        )
        with (
            patch.object(mod, "RconClient", return_value=fake_instance),
            patch.object(mod, "docker_restart_or_kill", side_effect=fake_restart),
            patch.object(mod, "count_region_units", return_value=0),
            patch.object(mod, "build_test_house", side_effect=lambda r, ox, oy, oz: (r.cmd("save-all flush"), 0)[1]),
            patch.object(mod.time, "sleep", return_value=None),
        ):
            rows = mod.run_suite(args)

        row_map = {sid: (st, det) for sid, st, det in rows}
        # F-3 must audit chest automatically, never "kiểm tay rương"
        self.assertNotEqual(row_map["F-3"][0], "kiểm tay rương")
        self.assertEqual(row_map["F-3"][0], "đạt")
        # F-6 must fail when coordinates are missing from ERR message!
        self.assertEqual(row_map["F-6"][0], "lỗi")
        # save-all flush must be issued before restart/kill
        self.assertIn("save-all flush", fake_instance.cmds)
        # Every resume after restart must follow player spawn + list!
        resume_indices = [i for i, c in enumerate(fake_instance.cmds) if c.startswith("humanai builder resume ")]
        self.assertGreaterEqual(len(resume_indices), 4)
        for ri in resume_indices:
            window = fake_instance.cmds[max(0, ri - 12) : ri]
            self.assertTrue(any(c.startswith("player MoveTester spawn ") for c in window), f"Missing owner spawn before resume: {window}")
            self.assertTrue(any(c.startswith("player Bram spawn ") for c in window), f"Missing bot spawn before resume: {window}")
            self.assertIn("list", window)


class TestVipAlreadyUnlocked(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_unlock_vip_when_already_unlocked_does_not_report_locked(self) -> None:
        director, mem, rcon, brain = await make_director(self.tmp_dir)
        try:
            await mem.set_kv("vip_barnaby:p01", True)
            # Reputation is 0 (< 10), yet VIP is already unlocked!
            for msg in ("open vip", "mở kho vip"):
                rcon.log.clear()
                brain.decision = NpcDecision("Checking...", "friendly", "unlock_vip_discount", {}, 0, "")
                await director._talk_to_role_npc("P01", "barnaby", msg)
                says = [c for c in rcon.log if "tellraw " in c]
                self.assertTrue(says, f"Expected npc_say output for {msg!r}")
                joined = " ".join(says).lower()
                for forbidden in ("too low", "stays locked", "chưa đủ", "chưa thể mở"):
                    self.assertNotIn(forbidden, joined, f"Unexpected locked speech for {msg!r}: {joined}")
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
