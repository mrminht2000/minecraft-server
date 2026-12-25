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
                self.phase = "idle"
                self.last_ox = 0
                self.last_dx = 0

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
                    return "Test passed"
                if command.startswith("humanai builder start "):
                    if "1540" in command:
                        return "ERR blocked_target" if self.f6_omit_coords else "ERR blocked_target 1542 101 5002"
                    if " blueprint " in command:
                        self.phase = "bp_20"
                        return "STARTED Blueprint:wall_segment ops=109 speed=24t"
                    self.phase = "running_50"
                    return "STARTED MoveStructure ops=100 speed=5t"
                if command.startswith("humanai builder status "):
                    if self.phase == "bp_20":
                        return "WORKING Blueprint:wall_segment 22/109 (20%)"
                    if self.phase == "running_50":
                        return "WORKING MoveStructure 50/100 (50%)"
                    return "IDLE"
                if command.startswith("humanai builder audit "):
                    if self.phase == "bp_20":
                        return "AUDIT bot=Bram mode=BLUEPRINT remaining=87 escrow=0 placed=0"
                    if self.phase == "running_50":
                        return "AUDIT bot=Bram mode=MOVE remaining=50 escrow=50 placed=0"
                    return "IDLE mode=NONE remaining=0 escrow=0 placed=0"
                if command.startswith("humanai builder resume "):
                    self.phase = "idle"
                    return "RESUMED MoveStructure remaining=50"
                if command.startswith("humanai builder cancel "):
                    self.phase = "cancelled"
                    return "CANCELLED"
                if command.startswith("data get block ") and command.endswith(" Items"):
                    if self.phase == "bp_20":
                        return '0, 100, 5000 has the following block data: [{Slot: 0b, id: "minecraft:stone_bricks", count: 64}, {Slot: 1b, id: "minecraft:stone_bricks", count: 64}, {Slot: 2b, id: "minecraft:stone_bricks", count: 64}]'
                    if self.phase == "cancelled":
                        return '0, 100, 5000 has the following block data: [{Slot: 0b, id: "minecraft:stone", count: 50}]'
                    return '0, 100, 5000 has the following block data: [{Slot: 0b, id: "minecraft:stone_bricks", count: 64}, {Slot: 1b, id: "minecraft:stone_bricks", count: 64}, {Slot: 2b, id: "minecraft:stone_bricks", count: 64}]'
                return ""

        fake_instance = FakeRcon("127.0.0.1", 25575, "pw")

        def fake_count_region(_rcon, x1: int, _y1: int, _z1: int, _x2: int, _y2: int, _z2: int) -> int:
            # Source regions start at 0, 120, 240, 360..., destination regions are +40
            is_dst = (x1 % 40) == 0 and ((x1 - 40) in {0, 120, 240, 360, 440, 520, 720, 800, 880, 960, 1040, 1120, 1500, 1700} or (x1 in {40, 160, 280, 400, 480, 560, 760, 840, 920, 1740}))
            if fake_instance.phase == "cancelled":
                return 0 if is_dst else 50
            if fake_instance.phase == "running_50":
                return 0 if is_dst else 50
            if x1 == 160:  # F-2 dest
                return 90
            return 100 if is_dst else 0

        def fake_restart(container: str, hard_kill: bool, wait_ready) -> None:
            fake_instance.online.clear()
            fake_instance.after_restart = True
            # No save-all flush may immediately precede any SIGKILL!
            if hard_kill and fake_instance.cmds:
                self.assertNotEqual(fake_instance.cmds[-1], "save-all flush", "SIGKILL must not be preceded by save-all flush!")
            wait_ready()

        args = argparse.Namespace(
            host="127.0.0.1", port=25575, password="pw", container="mc-test-only",
            owner="MoveTester", bot="Bram", base_x=0, base_y=100, base_z=5000,
        )
        mtime_seq = iter([100.0, 200.0, 200.0, 200.0, 200.0])

        def fake_ledger_mtime(_container: str) -> float:
            return next(mtime_seq, 200.0)

        with (
            patch.object(mod, "RconClient", return_value=fake_instance),
            patch.object(mod, "docker_restart_or_kill", side_effect=fake_restart),
            patch.object(mod, "count_region_units", side_effect=fake_count_region),
            patch.object(mod, "build_test_house", side_effect=lambda r, ox, oy, oz: (r.cmd("save-all flush"), 100)[1]),
            patch.object(mod, "count_refund_chest_items", side_effect=lambda _r, _c: 50 if fake_instance.phase == "cancelled" else 0),
            patch.object(mod, "count_block_matches", return_value=22),
            patch.object(mod, "get_ledger_mtime", side_effect=fake_ledger_mtime),
            patch.object(mod, "get_autosave_age_s", return_value=("autosave=12.0s", 12.0)),
            patch.object(mod.time, "sleep", return_value=None),
        ):
            # Also mark idle after wait_for_pct(100) queries audit
            orig_cmd = fake_instance.cmd
            def wrapping_cmd(command: str) -> str:
                res = orig_cmd(command)
                if command.startswith("humanai builder audit ") and fake_instance.phase == "running_50":
                    if "F-10b" not in command:
                        fake_instance.phase = "idle"
                return res
            fake_instance.cmd = wrapping_cmd  # type: ignore[method-assign]
            rows = mod.run_suite(args)

        row_map = {sid: (st, det) for sid, st, det in rows}
        for required_id in ("F-1", "F-2", "F-3", "F-4", "F-5", "F-5b", "F-6", "F-7", "F-7b", "F-8", "F-9", "F-10", "F-10b", "F-11"):
            self.assertIn(required_id, row_map, f"Missing scenario {required_id} in run_suite output")
        # F-3 must audit chest automatically, never "kiểm tay rương"
        self.assertNotEqual(row_map["F-3"][0], "kiểm tay rương")
        self.assertEqual(row_map["F-3"][0], "đạt", row_map["F-3"])
        # F-6 must fail when coordinates are missing from ERR message!
        self.assertEqual(row_map["F-6"][0], "lỗi")
        # save-all flush must still be issued for clean restarts (F-4/F-8/F-9)
        self.assertIn("save-all flush", fake_instance.cmds)
        # Landing pad must be placed before spawning actors in survival
        first_spawn_idx = next(i for i, c in enumerate(fake_instance.cmds) if c.startswith("player MoveTester spawn "))
        self.assertTrue(
            any(c.startswith("fill ") and "minecraft:grass_block" in c for c in fake_instance.cmds[:first_spawn_idx]),
            f"Expected landing pad fill before first spawn, got: {fake_instance.cmds[:first_spawn_idx]}",
        )
        # Every resume after restart must follow player spawn near the active job site (ox >= 360) + list!
        resume_indices = [i for i, c in enumerate(fake_instance.cmds) if c.startswith("humanai builder resume ")]
        self.assertGreaterEqual(len(resume_indices), 4)
        for ri in resume_indices:
            window = fake_instance.cmds[max(0, ri - 12) : ri]
            owner_spawns = [c for c in window if c.startswith("player MoveTester spawn ")]
            self.assertTrue(owner_spawns, f"Missing owner spawn before resume: {window}")
            spawn_x = int(owner_spawns[-1].split()[4])
            self.assertGreaterEqual(spawn_x, 300, f"Expected respawn near active job site, got x={spawn_x}: {owner_spawns[-1]}")
            self.assertTrue(any(c.startswith("player Bram spawn ") for c in window), f"Missing bot spawn before resume: {window}")
            self.assertIn("list", window)

    def test_start_err_block_entity_fails_all_scenarios(self) -> None:
        mod = _load_f3_module()

        class ErrBlockEntityRcon:
            def __init__(self, host: str, port: int, password: str, timeout: float = 10.0) -> None:
                self.online: set[str] = set()

            def connect(self) -> None:
                pass

            def close(self) -> None:
                pass

            def cmd(self, command: str) -> str:
                if command.startswith("player ") and " spawn " in command:
                    self.online.add(command.split()[1])
                    return "Spawned"
                if command == "list":
                    return f"There are {len(self.online)} of a max of 20 players online: {', '.join(sorted(self.online))}"
                if command.startswith("humanai builder start "):
                    return "ERR block_entity"
                if command.startswith("humanai builder status "):
                    return "IDLE"
                if command.startswith("humanai builder audit "):
                    return "IDLE mode=NONE remaining=0 escrow=0 placed=0"
                if command.startswith("execute if block "):
                    return "Test passed"
                return ""

        args = argparse.Namespace(
            host="127.0.0.1", port=25575, password="pw", container="mc-test-only",
            owner="MoveTester", bot="Bram", base_x=0, base_y=100, base_z=5000,
        )
        with (
            patch.object(mod, "RconClient", return_value=ErrBlockEntityRcon("127.0.0.1", 25575, "pw")),
            patch.object(mod, "docker_restart_or_kill", side_effect=lambda _c, hard_kill=False, wait_ready=None: wait_ready()),
            patch.object(mod, "count_region_units", return_value=0),
            patch.object(mod, "build_test_house", return_value=100),
            patch.object(mod, "count_refund_chest_items", return_value=0),
            patch.object(mod.time, "sleep", return_value=None),
        ):
            rows = mod.run_suite(args)

        for sid, status, detail in rows:
            self.assertEqual(status, "lỗi", f"Expected {sid} to fail on ERR block_entity, got {status}: {detail}")

    def test_timeout_and_strict_src_dst_and_f3_checks(self) -> None:
        mod = _load_f3_module()

        class TimeoutRcon:
            def __init__(self) -> None:
                self.online = {"MoveTester", "Bram"}

            def connect(self) -> None:
                pass

            def close(self) -> None:
                pass

            def cmd(self, command: str) -> str:
                if command.startswith("humanai builder status "):
                    return "WORKING MoveStructure 10/100 (10%)"
                if command.startswith("humanai builder audit "):
                    return "AUDIT bot=Bram mode=MOVE remaining=90 escrow=10 placed=0"
                return ""

        _audit, reached = mod.wait_for_pct(TimeoutRcon(), "Bram", 100, timeout_s=0.0)
        self.assertFalse(reached, "Timeout must report reached=False")

        # 948/950 rounds to (100%) in status; target_pct=100 must wait strictly for IDLE!
        class RoundedHundredRcon(TimeoutRcon):
            def cmd(self, command: str) -> str:
                if command.startswith("humanai builder status "):
                    return "WORKING MoveStructure 948/950 (100%)"
                if command.startswith("humanai builder audit "):
                    return "AUDIT bot=Bram mode=MOVE remaining=2 escrow=2 placed=473"
                return ""

        _audit_r, reached_r = mod.wait_for_pct(RoundedHundredRcon(), "Bram", 100, timeout_s=0.0)
        self.assertFalse(reached_r, "wait_for_pct(100) must not finish early on rounded (100%) while WORKING")

        # Also assert F-1/F-2/F-3/F-5/F-7 fail on timeout, non-zero src, wrong dst, or empty F-3 chest
        class StartOkTimeoutRcon(TimeoutRcon):
            def cmd(self, command: str) -> str:
                if command.startswith("player ") and " spawn " in command:
                    self.online.add(command.split()[1])
                    return "Spawned"
                if command == "list":
                    return f"There are {len(self.online)} of a max of 20 players online: {', '.join(sorted(self.online))}"
                if command.startswith("humanai builder start "):
                    return "STARTED MoveStructure ops=100 speed=5t"
                if command.startswith("humanai builder resume "):
                    return "RESUMED MoveStructure remaining=50"
                if command.startswith("execute if block "):
                    return "Test passed"
                return super().cmd(command)

        args = argparse.Namespace(
            host="127.0.0.1", port=25575, password="pw", container="mc-test-only",
            owner="MoveTester", bot="Bram", base_x=0, base_y=100, base_z=5000,
        )
        with (
            patch.object(mod, "RconClient", return_value=StartOkTimeoutRcon()),
            patch.object(mod, "docker_restart_or_kill", side_effect=lambda _c, hard_kill=False, wait_ready=None: wait_ready()),
            patch.object(mod, "wait_for_pct", return_value=({"mode": "MOVE", "escrow": "10"}, False)),
            patch.object(mod, "wait_for_autosave_and_pct", return_value=(False, -1, False, "MOVE")),
            patch.object(mod, "count_region_units", return_value=50),
            patch.object(mod, "build_test_house", return_value=100),
            patch.object(mod, "count_refund_chest_items", return_value=0),
            patch.object(mod.time, "sleep", return_value=None),
        ):
            timeout_rows = mod.run_suite(args)
        for sid, status, detail in timeout_rows:
            if sid != "F-6":
                self.assertEqual(status, "lỗi", f"Expected {sid} to fail on timeout, got {status}: {detail}")


    def test_only_filter_runs_requested_subset(self) -> None:
        mod = _load_f3_module()

        class SubsetRcon:
            def __init__(self) -> None:
                self.online = {"MoveTester", "Bram"}

            def connect(self) -> None:
                pass

            def close(self) -> None:
                pass

            def cmd(self, command: str) -> str:
                if command.startswith("player ") and " spawn " in command:
                    self.online.add(command.split()[1])
                    return "Spawned"
                if command == "list":
                    return f"There are {len(self.online)} of a max of 20 players online: {', '.join(sorted(self.online))}"
                if command.startswith("humanai builder start "):
                    return "ERR block_entity"
                return ""

        args = argparse.Namespace(
            host="127.0.0.1", port=25575, password="pw", container="mc-test-only",
            owner="MoveTester", bot="Bram", base_x=0, base_y=100, base_z=5000,
            only="F-1, F-11", f11_max_loss=15,
        )
        with (
            patch.object(mod, "RconClient", return_value=SubsetRcon()),
            patch.object(mod, "build_test_house", return_value=100),
            patch.object(mod, "parse_chest_items_count", return_value=192),
            patch.object(mod.time, "sleep", return_value=None),
        ):
            rows = mod.run_suite(args)
        self.assertEqual([sid for sid, _, _ in rows], ["F-1", "F-11"])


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
