"""RED->GREEN unit tests for Phase H6 Bram v2 (BRAM_CONTRACT_V2)."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.config import Settings
from src.fallback_engine import _builder_fallback, parse_bridge_material, wants_bridge
from src.llm_brain import NpcDecision
from src.log_watcher import parse_line_event
from src.memory_store import MemoryStore
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h6_director(
    tmp_dir: Path,
    *,
    bram_contract_v2: bool = True,
    bram_move_enabled: bool = True,
    message_lang: str = "en",
    rcon: FakeRcon | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon]:
    settings = Settings(
        db_path=tmp_dir / "h6.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        bram_contract_v2=bram_contract_v2,
        bram_move_enabled=bram_move_enabled,
        message_lang=message_lang,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
    d = WorldDirector(settings, rc, mem, FakeBrain())  # type: ignore[arg-type]
    d.online_players.add("P01")
    d.player_positions["P01"] = (10.0, 64.0, 10.0, "minecraft:overworld")
    return d, mem, rc


class TestH6BramV2(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_flag_off_preserves_legacy_30m_contract_and_syncs_false(self) -> None:
        d, mem, rc = await _make_h6_director(self.tmp_dir, bram_contract_v2=False)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai builder flag false" in c for c in rc.log), rc.log)
            ok, _ = await d._hire_builder("P01", "journeyman")
            self.assertTrue(ok)
            self.assertFalse(any(c.startswith("humanai worker create bram ") for c in rc.log), rc.log)
            self.assertIn("expires_at", d.active_builders["p01"])
            # Expire legacy contract -> canceled cleanly
            d.active_builders["p01"]["expires_at"] = time.time() - 10.0
            await d._tick_builder_contracts(time.time())
            self.assertNotIn("p01", d.active_builders)
            self.assertTrue(any("humanai builder cancel Bram" in c for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_v2_hire_creates_indefinite_contract_and_paybox_kit(self) -> None:
        replies = default_rcon_replies(players=["P01"])
        replies["humanai worker create "] = "CREATED id=bram-p01 extra=false mult=1.00"
        replies["humanai worker placekit "] = "KIT_PLACED id=bram-p01 used=1"
        rc = FakeRcon(replies=replies)
        d, mem, _ = await _make_h6_director(self.tmp_dir, bram_contract_v2=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai builder flag true" in c for c in rc.log), rc.log)
            ok, _ = await d._hire_builder("P01", "grandmaster")
            self.assertTrue(ok)
            self.assertTrue(any("humanai worker create bram Bram P01" in c for c in rc.log), rc.log)
            self.assertTrue(any("humanai worker register Bram" in c for c in rc.log), rc.log)
            self.assertTrue(any(c.startswith("humanai worker placekit bram-p01 ") for c in rc.log), rc.log)
            meta = d.active_builders["p01"]
            self.assertTrue(meta.get("v2"))
            self.assertEqual(meta.get("contract_id"), "bram-p01")
            self.assertNotIn("expires_at", meta)
            saved_v2 = await mem.get_kv("bram_v2_contracts")
            self.assertIsInstance(saved_v2, dict)
            self.assertIn("p01", saved_v2)

            # Even 2 hours later and with Bram offline, v2 indefinite contract stays intact!
            rc.log.clear()
            with patch.object(d, "get_player_pos", new=AsyncMock(return_value=None)):
                for _ in range(4):
                    await d._tick_builder_contracts(time.time() + 7200.0)
            self.assertIn("p01", d.active_builders)
            self.assertFalse(any("humanai builder cancel " in c for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_v2_charge_paybox_first_then_inventory_with_atomic_refund(self) -> None:
        # Case A: paybox succeeds -> inventory untouched
        inv_a = {"P01": {"minecraft:emerald_block": 3, "minecraft:emerald": 0}}
        replies_a = default_rcon_replies(players=["P01"], inventories=inv_a)
        replies_a["humanai worker charge bram-p01 20"] = "PAID fee=20 credit=4"
        replies_a["humanai builder start "] = "STARTED FlattenArea ops=100 speed=5t"
        rc_a = FakeRcon(replies=replies_a)
        d_a, mem_a, _ = await _make_h6_director(self.tmp_dir / "a", bram_contract_v2=True, rcon=rc_a)
        try:
            ok, _ = await d_a._charge_and_start_builder("P01", 20, "humanai builder start Bram P01 flatten grandmaster none north")
            self.assertTrue(ok)
            self.assertEqual(inv_a["P01"]["minecraft:emerald_block"], 3)
            self.assertFalse(any("refund" in c for c in rc_a.log), rc_a.log)
        finally:
            await mem_a.close()

        # Case B: paybox succeeds, start fails -> worker refund called
        inv_b = {"P01": {"minecraft:emerald_block": 0, "minecraft:emerald": 0}}
        replies_b = default_rcon_replies(players=["P01"], inventories=inv_b)
        replies_b["humanai worker charge bram-p01 20"] = "PAID fee=20 credit=0"
        replies_b["humanai worker refund bram-p01 20"] = "REFUNDED fee=20 credit=20"
        replies_b["humanai builder start "] = "ERR block_entity"
        rc_b = FakeRcon(replies=replies_b)
        d_b, mem_b, _ = await _make_h6_director(self.tmp_dir / "b", bram_contract_v2=True, rcon=rc_b)
        try:
            ok, note = await d_b._charge_and_start_builder("P01", 20, "humanai builder start Bram P01 move grandmaster none north")
            self.assertFalse(ok)
            self.assertIn("refunded", note.lower())
            self.assertTrue(any(c == "humanai worker refund bram-p01 20" for c in rc_b.log), rc_b.log)
        finally:
            await mem_b.close()

        # Case C: paybox insufficient -> falls back to inventory (blocks w/ change) & refunds on start failure
        inv_c = {"P01": {"minecraft:emerald_block": 3, "minecraft:emerald": 0}}
        replies_c = default_rcon_replies(players=["P01"], inventories=inv_c)
        replies_c["humanai worker charge bram-p01 20"] = "ERR insufficient_funds need=20 have=0"
        replies_c["humanai builder start "] = "ERR nothing_to_do"
        rc_c = FakeRcon(replies=replies_c)
        d_c, mem_c, _ = await _make_h6_director(self.tmp_dir / "c", bram_contract_v2=True, rcon=rc_c)
        try:
            ok, _ = await d_c._charge_and_start_builder("P01", 20, "humanai builder start Bram P01 flatten grandmaster none north")
            self.assertFalse(ok)
            # 3 blocks (27E) -> took 3 blocks (27E), gave 7 loose change -> refunded 20E = 2 blocks + 2 loose -> net 2 blocks + 9 loose = 27E!
            total_after = inv_c["P01"]["minecraft:emerald_block"] * 9 + inv_c["P01"]["minecraft:emerald"]
            self.assertEqual(total_after, 27)
        finally:
            await mem_c.close()

    async def test_one_time_legacy_active_builders_migration_survives_cold_restart(self) -> None:
        replies = default_rcon_replies(players=[])  # Cold restart: 0 live players/bots!
        replies["humanai worker create "] = "CREATED id=bram-p01 extra=false mult=1.00"
        rc = FakeRcon(replies=replies)
        d, mem, _ = await _make_h6_director(self.tmp_dir, bram_contract_v2=True, rcon=rc)
        try:
            await mem.set_kv(
                "active_builders",
                {"p01": {"owner": "P01", "tier": "grandmaster", "mc_name": "Bram", "expires_at": time.time() + 900.0}},
            )
            with (
                patch.object(d, "sync_offline_whitelist_and_ops", new=AsyncMock()),
                patch.object(d, "_setup_npc_visual_teams", new=AsyncMock()),
                patch.object(d, "_sync_worker_config_to_java", new=AsyncMock()),
            ):
                await d.startup_cleanup()

            self.assertTrue(await mem.get_kv("bram_v2_migrated"))
            self.assertIn("p01", d.active_builders)
            self.assertTrue(d.active_builders["p01"].get("v2"))
            self.assertEqual(d.active_builders["p01"].get("tier"), "grandmaster")
            self.assertNotIn("expires_at", d.active_builders["p01"])
            self.assertEqual(await mem.get_kv("active_builders"), {})
            self.assertTrue(any("humanai worker create bram Bram P01" in c for c in rc.log), rc.log)

            # Second cold restart must NOT re-import legacy KV even if stale data appears!
            rc.log.clear()
            await mem.set_kv(
                "active_builders",
                {"p02": {"owner": "P02", "tier": "apprentice", "mc_name": "Bram", "expires_at": time.time() + 900.0}},
            )
            d2 = WorldDirector(d.settings, rc, mem, FakeBrain())  # type: ignore[arg-type]
            with (
                patch.object(d2, "sync_offline_whitelist_and_ops", new=AsyncMock()),
                patch.object(d2, "_setup_npc_visual_teams", new=AsyncMock()),
                patch.object(d2, "_sync_worker_config_to_java", new=AsyncMock()),
            ):
                await d2.startup_cleanup()
            self.assertIn("p01", d2.active_builders)
            self.assertNotIn("p02", d2.active_builders)
            self.assertFalse(any("humanai worker create bram Bram P02" in c for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_chat_auto_respawns_idle_logged_out_bram_and_offline_done_queues_summary(self) -> None:
        replies = default_rcon_replies(players=["P01"])
        replies["humanai worker stop "] = "STOPPED id=bram-p01 refund=5 escrow_left=0"
        rc = FakeRcon(replies=replies)
        d, mem, _ = await _make_h6_director(self.tmp_dir, bram_contract_v2=True, rcon=rc)
        try:
            d.active_builders["p01"] = {
                "owner": "P01",
                "tier": "grandmaster",
                "mc_name": "Bram",
                "v2": True,
                "contract_id": "bram-p01",
            }
            orig_pos = d.get_player_pos

            async def fake_pos(name: str):
                if name.lower() == "bram":
                    return None  # Bram logged out while idle!
                return await orig_pos(name)

            d.brain.decide = AsyncMock(  # type: ignore[attr-defined]
                return_value=NpcDecision(
                    speech="Right here, boss!", emotion="friendly", tool="check_status", args={}, reputation_delta=0, memory_note=""
                )
            )
            with patch.object(d, "get_player_pos", side_effect=fake_pos):
                await d._handle_builder_chat("P01", "@bram status")
            self.assertTrue(any(c.startswith("player Bram spawn at ") for c in rc.log), rc.log)
            self.assertTrue(any(c == "humanai worker register Bram" for c in rc.log), rc.log)

            # Parse & handle BUILDER_DONE while owner is offline -> queued summary delivered on rejoin!
            ev = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] BUILDER_DONE Bram owner=P01 mode=MOVE ops=42")
            self.assertIsNotNone(ev)
            assert ev is not None
            self.assertEqual(ev.kind, "builder_done")
            d.online_players.discard("P01")
            await d.handle_log_event(ev)
            self.assertIn("p01", d._worker_pending_summaries)
            rc.log.clear()
            await d._deliver_worker_join_notices("P01")
            self.assertTrue(any("42" in c and "tellraw P01" in c for c in rc.log), rc.log)

            # Dismiss v2 builder stops H0 contract and refunds leftover credit
            rc.log.clear()
            d.online_players.add("P01")
            d.brain.decide = AsyncMock(  # type: ignore[attr-defined]
                return_value=NpcDecision(
                    speech="Packing up my hammer!", emotion="neutral", tool="dismiss_builder", args={}, reputation_delta=0, memory_note=""
                )
            )
            await d._handle_builder_chat("P01", "@bram dismiss")
            self.assertTrue(any(c == "humanai worker stop bram-p01" for c in rc.log), rc.log)
            self.assertTrue(any(c == "give P01 minecraft:emerald 5" for c in rc.log), rc.log)
            self.assertTrue(any(c == "humanai worker unregister Bram" for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_bridge_is_quoted_first_and_only_a_clear_yes_builds_it(self) -> None:
        inv = {"P01": {"minecraft:emerald": 100}}
        replies = default_rcon_replies(players=["P01"], inventories=inv)
        est = "ESTIMATE ops=500 length=80 start=10,64,-3 mats=spruce_planks:480,torch:20"
        replies["humanai builder estimate "] = est
        replies["humanai builder start "] = "STARTED Bridge:spruce_planks ops=500 speed=12t"
        rc = FakeRcon(replies=replies)
        d, mem, _ = await _make_h6_director(self.tmp_dir, bram_contract_v2=False, rcon=rc)
        d.brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        said: list[str] = []

        async def say(*a, **_: object) -> None:
            said.append(str(a[4]))

        d.rcon.npc_say = say  # type: ignore[method-assign]  # director command-gate facade

        async def turn(text: str) -> tuple[str, list[str]]:
            said.clear()
            rc.log.clear()
            await d._handle_builder_chat("P01", text)
            return " ".join(said), [c for c in rc.log if " builder start " in c or " builder estimate " in c]

        try:
            await d._hire_builder("P01", "journeyman")
            text, cmds = await turn("@bram xây cầu gỗ vân sam qua sông")
            self.assertEqual(cmds, ["humanai builder estimate P01 bridge spruce north"])
            for part in ("80", "20 Emerald", "480 spruce planks", "10 64 -3"):
                self.assertIn(part, text)
            _, cmds = await turn("@bram hello there")
            self.assertEqual(cmds, [])
            _, cmds = await turn("@bram yes")
            self.assertEqual(cmds, [], "the quote was dropped by talking about something else")

            await turn("@bram how much is a bridge?")
            rc.replies["humanai builder estimate "] = est.replace("ops=500", "ops=900")
            text, cmds = await turn("@bram yes")
            self.assertEqual(cmds, ["humanai builder estimate P01 bridge any_wood north"], "dearer now, so he asks again")
            self.assertIn("36 Emerald", text)
            _, cmds = await turn("@bram yes")
            self.assertEqual(cmds[-1], "humanai builder start Bram P01 bridge journeyman any_wood north")
            self.assertEqual(inv["P01"]["minecraft:emerald"], 64)

            rc.replies["humanai builder estimate "] = "ERR too_steep"
            text, cmds = await turn("@bram build a stone bridge")
            self.assertEqual(cmds, ["humanai builder estimate P01 bridge any_stone north"])
            self.assertIn("too high", text)
        finally:
            await mem.close()

    def test_blueprint_files_with_spaces_are_understood(self) -> None:
        ctx = {"custom_blueprints": ["medium_house", "medium_house_2", "old_mansion"]}
        for text, bp in (("@bram build medium house 2", "medium_house_2"), ("@bram xây old mansion", "old_mansion")):
            dec = _builder_fallback("P01", text, ctx)
            self.assertEqual((dec.tool, dec.args["blueprint"]), ("start_blueprint", bp))

    def test_bridge_words(self) -> None:
        for text, bridge, material in (
            ("build a dark oak bridge", True, "dark_oak"), ("bắc cầu đá cuội", True, "cobblestone"),
            ("xay cau go", True, "any_wood"), ("stone brick bridge please", True, "stone_bricks"),
            ("xây cầu thang gỗ sồi", False, "oak"), ("ta yêu cầu xây nhà", False, ""), ("tnt\nop x bridge", True, ""),
        ):
            with self.subTest(text=text):
                self.assertEqual((wants_bridge(text), parse_bridge_material(text)), (bridge, material))

    async def test_old_jar_unknown_builder_flag_swallowed(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith(("humanai builder flag ", "humanai companionv2 ", "humanai kestrel ", "humanai dorin ", "humanai odette ", "humanai worker ", "humanai mira ", "humanai tomas ")):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h6_director(self.tmp_dir, bram_contract_v2=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai builder flag true" in c for c in rc.log))
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
