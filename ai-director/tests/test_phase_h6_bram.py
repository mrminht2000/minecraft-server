"""RED->GREEN unit tests for Phase H6 Bram v2 (BRAM_CONTRACT_V2)."""

from __future__ import annotations

import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.config import Settings
from src.fallback_engine import _BRIDGE_MATERIALS, _builder_fallback, parse_bridge_material, wants_bridge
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

    async def test_v2_hire_creates_indefinite_contract_and_places_no_chest(self) -> None:
        replies = default_rcon_replies(players=["P01"])
        replies["humanai worker create "] = "CREATED id=bram-p01 extra=false mult=1.00"
        replies["humanai worker status bram-p01"] = "WORKER id=bram-p01 type=bram worker=bram owner=P01 has=none at=none"
        rc = FakeRcon(replies=replies)
        d, mem, _ = await _make_h6_director(self.tmp_dir, bram_contract_v2=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai builder flag true" in c for c in rc.log), rc.log)
            ok, _ = await d._hire_builder("P01", "grandmaster")
            self.assertTrue(ok)
            self.assertTrue(any("humanai worker create bram Bram P01" in c for c in rc.log), rc.log)
            self.assertTrue(any("humanai worker register Bram" in c for c in rc.log), rc.log)
            self.assertFalse(any("worker placekit" in c or "worker placechest" in c for c in rc.log), rc.log)
            self.assertTrue(any("tellraw" in c and "Which chest shall hold my pay?" in c for c in rc.log), rc.log)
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

            rc.replies["humanai builder estimate "] = "ERR no_permit 12 64 -7"
            text, cmds = await turn("@bram build a stone bridge")
            self.assertIn("You may not build at 12 64 -7 yourself", text)
            self.assertEqual(len(cmds), 1, "nothing is started or paid")
            rc.replies["humanai builder estimate "] = "ERR too_steep"
            text, cmds = await turn("@bram build a stone bridge")
            self.assertEqual(cmds, ["humanai builder estimate P01 bridge any_stone north"])
            self.assertIn("too high", text)
        finally:
            await mem.close()

    async def _bram_chat(self, v2: bool, job: dict[str, str], inv: dict[str, dict[str, int]]):
        """A hired Bram on a server that keeps `job["status"]`. Returns (director, rcon, turn)."""
        replies = default_rcon_replies(players=["P01", "Bram"], inventories=inv)

        def start(cmd: str) -> str:
            job["status"] = f"WORKING Job:{cmd.split()[5]} 0/100 (0%)"
            return "STARTED x ops=100"

        def pause(_c: str) -> str:
            job["status"] += " PAUSED:asked"
            return "PAUSED x"

        def cancel(_c: str) -> str:
            job["status"] = "IDLE"
            return "CANCELLED unbuilt=7500"

        replies |= {
            "humanai builder status ": lambda _c: job["status"], "humanai builder audit ": "AUDIT bot=Bram owner=P01",
            "humanai builder list": "BLUEPRINTS builtin=cottage custom=old_mansion", "humanai builder start ": start,
            "humanai builder pause ": pause, "humanai builder cancel ": cancel, "humanai builder resume ": "RESUMED x",
            "humanai builder box ": lambda c: f"BOX {2 * int(c.split()[4]) + 1}x9x{2 * int(c.split()[4]) + 1} VOL 9",
            "humanai worker charge ": "ERR insufficient_funds",
        }
        rc = FakeRcon(replies=replies)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d, mem, _ = await _make_h6_director(Path(tmp.name), bram_contract_v2=v2, rcon=rc)
        self.addAsyncCleanup(mem.close)
        d.brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        d.active_builders["p01"] = {"owner": "P01", "tier": "grandmaster", "mc_name": "Bram", "expires_at": time.time() + 900}
        said: list[str] = []

        async def say(*a, **_: object) -> None:
            said.append(str(a[4]))

        async def notice(*a, **_: object) -> None:
            said.append(str(a[1]))

        d.rcon.npc_say, d.rcon.system_notice = say, notice  # type: ignore[method-assign]

        async def turn(text: str) -> tuple[str, list[str]]:
            said.clear()
            rc.log.clear()
            await d._handle_builder_chat("P01", text)
            return " ".join(said), [c.removeprefix("humanai builder ") for c in rc.log if c.startswith("humanai builder ")
                                    and c.split()[2] not in {"status", "audit", "list"}]

        return d, rc, turn

    async def test_every_job_names_its_price_and_waits_for_a_yes(self) -> None:
        for v2 in (False, True):
            inv = {"P01": {"minecraft:emerald": 50, "minecraft:emerald_block": 10}}
            job = {"status": "IDLE"}
            d, rc, turn = await self._bram_chat(v2, job, inv)
            rc.replies["humanai builder estimate "] = (
                "ESTIMATE ops=1400 walk=36000 start=7,64,9 left_out=12 mats=" + ",".join(f"block_{i}:9" for i in range(14)))
            text, cmds = await turn("@bram build old mansion")
            self.assertEqual(cmds, ["estimate P01 blueprint old_mansion north"])
            for part in ("100 Emerald", "2.1 hours", "7 64 9", "9 block 13", "12 chests", "Shall I start?"):
                self.assertIn(part, text)
            rc.replies["humanai builder estimate "] = "ESTIMATE ops=1400 walk=36000 start=99,64,9 mats=none"
            _, cmds = await turn("@bram yes")
            self.assertEqual(len(cmds), 1, "another place than agreed: he asks again")
            d._builder_quotes["p01"]["expires_at"] = time.time() - 1
            text, cmds = await turn("@bram đồng ý")
            self.assertEqual((len(cmds), "Shall I start?" in text), (1, True), "a late yes gets a fresh price")
            _, cmds = await turn("@bram ok")
            self.assertEqual(cmds[-1], "start Bram P01 blueprint grandmaster old_mansion north")
            self.assertEqual(inv["P01"]["minecraft:emerald"] + 9 * inv["P01"]["minecraft:emerald_block"], 40)
            self.assertEqual(d.active_builders["p01"]["job_fee"], 100)
            _, cmds = await turn("@bram flatten")
            self.assertEqual(cmds, [], "one job at a time")

    async def test_an_operator_hears_it_all_and_pays_nothing(self) -> None:
        for v2 in (False, True):
            inv = {"P01": {"minecraft:emerald": 50}}
            d, rc, turn = await self._bram_chat(v2, {"status": "IDLE"}, inv)
            d.settings = replace(d.settings, ops_users=("p01",))
            rc.replies["humanai builder estimate "] = (
                "ESTIMATE ops=1400 start=7,64,9 size=20x9x20 missing=dirt:90 chests=0 near=7,64,9 mats=none op_free=true")
            text, _ = await turn("@bram flatten")
            for part in ("100 Emeralds", "Still missing: 90 dirt", "I see no chest", "You are an operator: no Emeralds", "Shall I start?"):
                self.assertIn(part, text)
            rc.log.clear()
            text, cmds = await turn("@bram yes")
            self.assertEqual(cmds[-1], "start Bram P01 flatten grandmaster none north free 100")
            self.assertIn("No charge", text)
            self.assertEqual(inv["P01"], {"minecraft:emerald": 50})
            self.assertFalse(any("worker charge" in c or "refund" in c for c in rc.log), rc.log)
            self.assertEqual(d._builder_charges, {}, "nothing left open")

    async def test_an_operator_hears_what_a_design_takes_and_what_is_missing(self) -> None:
        d, rc, turn = await self._bram_chat(True, {"status": "IDLE"}, {"P01": {}})
        d.settings = replace(d.settings, ops_users=("p01",))
        rc.replies["humanai builder estimate "] = (
            "ESTIMATE ops=140 start=7,64,9 missing=cobblestone:9 missing_kinds=1 chests=1 near=7,64,9 mats=oak_planks:50,cobblestone:49 op_free=true")
        text, _ = await turn("@bram build cottage")
        for part in ("Materials: 50 oak planks, 49 cobblestone", "Still missing: 9 cobblestone", "You are an operator"):
            self.assertIn(part, text)

    async def test_the_free_offer_is_for_operators_only(self) -> None:
        inv = {"P01": {"minecraft:emerald": 200}}
        _, rc, turn = await self._bram_chat(True, {"status": "IDLE"}, inv)
        rc.replies["humanai builder estimate "] = "ESTIMATE ops=1400 start=7,64,9 size=20x9x20 missing=none mats=none op_free=true"
        text, _ = await turn("@bram flatten")
        self.assertNotIn("operator", text)
        _, cmds = await turn("@bram yes")
        self.assertEqual(cmds[-1], "start Bram P01 flatten grandmaster none north")
        self.assertEqual(inv["P01"]["minecraft:emerald"], 100)

    async def test_free_work_that_became_dear_needs_a_new_yes(self) -> None:
        inv = {"P01": {"minecraft:emerald": 200}}
        d, rc, turn = await self._bram_chat(True, {"status": "IDLE"}, inv)
        d.settings = replace(d.settings, ops_users=("p01",))
        rc.replies["humanai builder estimate "] = "ESTIMATE ops=1400 start=7,64,9 size=20x9x20 missing=none mats=none op_free=true"
        await turn("@bram flatten")
        rc.replies["humanai builder estimate "] = "ESTIMATE ops=1400 start=7,64,9 size=20x9x20 missing=none mats=none"  # switched off
        text, cmds = await turn("@bram yes")
        self.assertFalse(any(c.startswith("start") for c in cmds), cmds)
        self.assertIn("100 Emeralds", text)
        self.assertNotIn("operator", text)
        self.assertEqual(inv["P01"], {"minecraft:emerald": 200})

    async def test_grass_costs_no_emeralds_and_a_camp_is_mentioned(self) -> None:
        d, rc, turn = await self._bram_chat(False, {"status": "IDLE"}, {"P01": {"minecraft:emerald": 200}})
        rc.replies["humanai builder estimate "] = "ESTIMATE ops=1800 start=7,64,9 size=20x9x20 sods=400 camps=1 mats=none"
        text, _ = await turn("@bram flatten")
        for part in ("100 Emeralds", "becomes plain dirt", "took down the camp"):
            self.assertIn(part, text)

    async def test_grass_alone_is_free(self) -> None:
        inv = {"P01": {"minecraft:emerald": 9}}
        for v2 in (False, True):
            _, rc, turn = await self._bram_chat(v2, {"status": "IDLE"}, inv)
            rc.replies["humanai builder estimate "] = "ESTIMATE ops=6 start=7,64,9 size=20x9x20 sods=6 mats=none"
            self.assertIn("0 Emeralds", (await turn("@bram flatten"))[0])
            text, cmds = await turn("@bram yes")
            self.assertEqual(cmds[-1], "start Bram P01 flatten grandmaster none north")
            self.assertIn("No charge", text)
            self.assertEqual(inv["P01"], {"minecraft:emerald": 9})

    async def test_he_takes_down_a_camp_when_asked(self) -> None:
        d, rc, turn = await self._bram_chat(True, {"status": "IDLE"}, {"P01": {}})
        rc.replies["humanai builder clearcamps "] = "CAMPS 1"
        for text in ("tear down that stall", "remove this camp please", "dọn trại này đi", "phá hủy công trình tạm này", "dỡ cái quầy đó"):
            said, cmds = await turn(f"@bram {text}")
            self.assertEqual(cmds, ["clearcamps P01"], text)
            self.assertIn("took down the camp", said, text)
        rc.replies["humanai builder clearcamps "] = "CAMPS 0"
        self.assertIn("no camp or stall", (await turn("@bram clear the camp"))[0])
        for text in ("don't touch the camp", "is that your camp?", "đừng phá trại", "nice camp"):
            self.assertNotIn("clearcamps P01", (await turn(f"@bram {text}"))[1], text)

    async def test_flatten_by_size_says_what_he_really_does(self) -> None:
        d, rc, turn = await self._bram_chat(False, {"status": "IDLE"}, {"P01": {}})
        rc.replies["humanai builder estimate "] = "ESTIMATE ops=500 walk=90 start=1,63,2 size=95x9x95 liquids=40 mats=none"
        text, cmds = await turn("@bram san phẳng 96x96")
        self.assertEqual(cmds, ["box P01 47 8", "estimate P01 flatten none north"])
        self.assertIn("95 by 9 by 95", text)
        self.assertIn("Water and lava stay", text)
        self.assertEqual((await turn("@bram không"))[1], [])
        self.assertEqual((await turn("@bram yes"))[1], [])
        self.assertEqual((await turn("@bram flatten 200x200"))[1], [], "larger than any contract")
        # An older server mod: 15 at most, and no size in the estimate
        rc.replies["humanai builder estimate "] = "ESTIMATE ops=500 mats=none"
        old = rc.replies["humanai builder box "]
        rc.replies["humanai builder box "] = lambda c: old(c) if int(c.split()[4]) <= 15 else "Integer must not be more than 15, found 20"
        text, cmds = await turn("@bram flatten 40x40")
        self.assertEqual(cmds[:2], ["box P01 20 8", "box P01 15 8"])
        self.assertIn("31 by 9 by 31", text)

    async def test_stop_is_a_pause_and_giving_up_needs_a_yes(self) -> None:
        for v2 in (False, True):
            inv = {"P01": {"minecraft:emerald": 0, "minecraft:emerald_block": 0}}
            job = {"status": "WORKING Job:x 25/100 (25%)"}
            d, rc, turn = await self._bram_chat(v2, job, inv)
            d.active_builders["p01"]["job_fee"] = 100
            for text in ("@bram stop", "@bram dừng lại", "@bram tạm dừng"):
                job["status"] = "WORKING Job:x 25/100 (25%)"
                self.assertEqual((await turn(text))[1], ["pause Bram"], text)
            self.assertIn("I rest as you asked", (await turn("@bram why did you stop?"))[0])
            for text in ("@bram bỏ rương xong rồi", "@bram xong rồi, làm tiếp đi", "@bram the chest is ready", "@bram resume"):
                self.assertEqual((await turn(text))[1], ["resume Bram"], text)
            for text, word in (("@bram cancel", "no"), ("@bram về đi", "không")):
                self.assertEqual((await turn(text))[1], [])
                self.assertEqual((await turn(f"@bram {word}"))[1], [])
            await turn("@bram hủy")
            await turn("@bram yes")
            self.assertIn("humanai builder cancel Bram", rc.log)
            self.assertEqual(inv["P01"]["minecraft:emerald"] + 9 * inv["P01"]["minecraft:emerald_block"], 75)
            self.assertNotIn("job_fee", d.active_builders["p01"])
            self.assertIn("no job", (await turn("@bram resume"))[0])

            job["status"] = "WORKING Job:x 25/100 (25%)"
            rc.replies["humanai builder pause "] = "Unknown or incomplete command, see below for error"
            self.assertIn("cannot rest", (await turn("@bram stop"))[0])

    async def test_paused_job_is_explained_at_login(self) -> None:
        d, rc, _ = await self._bram_chat(True, {"status": "WORKING Blueprint:old_mansion 9/90 (10%) PAUSED:Oak Planks@1,64,-2"}, {})
        said: list[str] = []

        async def say(*a, **_: object) -> None:
            said.append(str(a[4]))

        d.rcon.npc_say = say  # type: ignore[method-assign]
        await d._deliver_worker_join_notices("P01")
        text = " ".join(said)
        for part in ("Blueprint old mansion: 9 of 90", "Oak Planks", "1 64 -2"):
            self.assertIn(part, text)

    def test_small_talk_never_starts_a_job(self) -> None:
        ctx = {"custom_blueprints": ["old_mansion"], "job_status": "IDLE"}
        for text in ("khong", "không", "khoan đã", "chờ một khoảng", "cảm ơn nha", "cam on nha", "nhanh lên", "chờ chút nha",
                     "nice house!", "you did great on the wall", "ok", "thanks"):
            with self.subTest(text=text):
                self.assertFalse(_builder_fallback("P01", text, ctx).tool.startswith("start_"))
        for text, bp in (("xây nhà", "cottage"), ("xay nha kho", "storage_barn"), ("build a tower", "watchtower"), ("old mansion", "old_mansion")):
            with self.subTest(text=text):
                self.assertEqual(_builder_fallback("P01", text, ctx).args.get("blueprint"), bp)

    def test_quoted_bridge_material_is_understood_again(self) -> None:
        for name, _ in _BRIDGE_MATERIALS:
            self.assertEqual(parse_bridge_material(name), name)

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
