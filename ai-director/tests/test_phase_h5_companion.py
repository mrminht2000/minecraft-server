"""RED->GREEN unit tests for Phase H5 Combat Companions v2 (AI_COMPANION_V2)."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.config import Settings
from src.log_watcher import LogEvent
from src.memory_store import MemoryStore
from src.worker_chat import parse_companion_order, parse_companion_renewal_turns, parse_companion_tier
from src.world_director import ActiveRoamingNpc, WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_h5_director(
    tmp_dir: Path,
    *,
    companion_v2: bool = True,
    rcon: FakeRcon | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon]:
    settings = Settings(
        db_path=tmp_dir / "h5.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "P03", "P04", "AdminOp"},
        chat_cooldown_sec=0.0,
        companion_v2=companion_v2,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01", "P02", "P03", "P04"]))
    d = WorldDirector(settings, rc, mem, FakeBrain())  # type: ignore[arg-type]
    for p in ("P01", "P02", "P03", "P04"):
        d.online_players.add(p)
        d.player_positions[p] = (0.0, 64.0, 0.0, "minecraft:overworld")
    return d, mem, rc


def _fake_spawn(d: WorldDirector, cid: str, p: str, dim: str = "minecraft:overworld") -> ActiveRoamingNpc:
    act = ActiveRoamingNpc(
        npc_id=cid,
        mc_name=cid.capitalize(),
        display_name=cid.capitalize(),
        tag=f"mc1_roam_{cid}",
        dimension=dim,
        tier=3,
        is_bandit=False,
        stance="follow",
        spawned_at=time.time(),
        last_interaction=time.time(),
        x=0.0,
        y=64.0,
        z=0.0,
        is_fake_player=True,
    )
    d.active_roaming[cid] = act
    return act


class TestH5Parsers(unittest.TestCase):
    def test_parse_tier_and_renewal_turns(self) -> None:
        self.assertEqual(parse_companion_tier("hire tân binh sera"), "recruit")
        self.assertEqual(parse_companion_tier("veteran finn"), "veteran")
        self.assertEqual(parse_companion_tier("thuê tinh nhuệ garrick"), "elite")
        self.assertEqual(parse_companion_renewal_turns("gia hạn 3 tiếng"), 9)
        self.assertEqual(parse_companion_renewal_turns("extend 2 hours"), 6)
        self.assertEqual(parse_companion_renewal_turns("gia hạn 4 lượt"), 4)
        self.assertEqual(parse_companion_renewal_turns("extend 5 turns"), 5)
        self.assertIsNone(parse_companion_renewal_turns("follow me"))
        for one in ("@sera renew", "@sera gia hạn nhé", "@sera extend the contract"):
            self.assertEqual(parse_companion_renewal_turns(one), 1, one)
        for none in ("how much to extend 2 hours?", "don't renew 2 turns", "đừng gia hạn 2 lượt"):
            self.assertIsNone(parse_companion_renewal_turns(none), none)

    def test_orders_from_afar_need_clear_words(self) -> None:
        for msg, want in (
            ("@sera follow me", "follow"), ("@sera theo tôi", "follow"), ("@sera dismiss", "dismiss"), ("@sera nghỉ đi", "dismiss"),
            ("@sera đừng theo tôi", ""), ("@sera should I dismiss you?", ""), ("@sera guard", ""), ("@sera how are you", ""),
        ):
            self.assertEqual(parse_companion_order(msg), want, msg)


class TestH5CompanionsV2(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_flag_off_keeps_v1_cap_2_and_syncs_false(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir, companion_v2=False)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai companionv2 flag false" in c for c in rc.log), rc.log)
            # With 2 active companions, v1 refuses a 3rd
            a1 = _fake_spawn(d, "sera", "P01")
            a1.is_companion, a1.owner_player = True, "P01"
            a2 = _fake_spawn(d, "finn", "P02")
            a2.is_companion, a2.owner_player = True, "P02"
            ok, note = await d._hire_companion("P03", "elara")
            self.assertFalse(ok)
            self.assertIn("expedition", note.lower())
        finally:
            await mem.close()

    async def test_v2_allows_four_concurrent_and_tier_discount_pricing(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir, companion_v2=True)
        try:
            await mem.adjust_reputation("P02", 15, "wild_rangers")
            mock_gear = AsyncMock(return_value=type("G", (), {"gear_tier": 6})())
            charges: list[int] = []

            async def fake_take(player: str, item: str, count: int) -> bool:
                if item == "minecraft:emerald":
                    charges.append(count)
                return True

            async def fake_sp(**kw):
                return _fake_spawn(d, kw["cfg"]["id"], kw["player"])

            with (
                patch("src.world_director.inspect_player_gear", new=mock_gear),
                patch.object(d.guardrails, "take_item", new=fake_take),
                patch.object(d, "_spawn_adaptive_fake_player", side_effect=fake_sp),
            ):
                ok1, _ = await d._hire_companion("P01", "sera", tier="recruit")
                ok2, _ = await d._hire_companion("P02", "finn", tier="veteran")
                ok3, _ = await d._hire_companion("P03", "elara", tier="elite")
                ok4, _ = await d._hire_companion("P04", "garrick", tier="recruit")
                self.assertEqual([ok1, ok2, ok3, ok4], [True, True, True, True])
                # P01 recruit=8, P02 veteran@rep15=12, P03 elite=32, P04 recruit=8
                self.assertEqual(charges, [8, 12, 32, 8])
                # Gear tier capped at 5
                self.assertTrue(any("humanai companionv2 config Elara P03 elara elite 5 follow" in c for c in rc.log), rc.log)
        finally:
            await mem.close()

    async def test_prepaid_renewal_blocks_cap_24_and_dismiss_refund(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir, companion_v2=True)
        try:
            a = _fake_spawn(d, "sera", "P01")
            a.is_companion = True
            a.owner_player = "P01"
            a.companion_tier = "veteran"
            a.companion_gear_tier = 2
            a.companion_unit_cost = 16
            a.companion_prepaid_emeralds = 22 * 16
            a.companion_expires_at = time.time() + 600.0

            # Request 5 turns (only 2 fit under 24-turn cap -> charge 2*16 = 32 = 3 blocks + 5 loose)
            taken: list[tuple[str, int]] = []

            async def fake_take(player: str, item: str, count: int) -> bool:
                taken.append((item, count))
                return item == "minecraft:emerald" and count == 32

            with patch.object(d.guardrails, "take_item", new=fake_take):
                ok, _ = await d._prepay_companion_turns("P01", a, 5)
                self.assertTrue(ok)
                self.assertEqual(a.companion_prepaid_emeralds, 24 * 16)
                self.assertEqual(taken, [("minecraft:emerald", 32)])

            # Already at cap 24 -> refused with zero charge
            taken.clear()
            with patch.object(d.guardrails, "take_item", new=fake_take):
                ok_cap, _ = await d._prepay_companion_turns("P01", a, 1)
                self.assertFalse(ok_cap)
                self.assertEqual(taken, [])

            # Dismiss refunds exact 384E = 42 blocks + 6 loose emeralds!
            rc.log.clear()
            await d._dismiss_companion(a)
            self.assertTrue(any(c == "give P01 minecraft:emerald_block 42" for c in rc.log), rc.log)
            self.assertTrue(any(c == "give P01 minecraft:emerald 6" for c in rc.log), rc.log)
            self.assertNotIn("sera", d.active_roaming)
        finally:
            await mem.close()

    async def test_renewal_upgrades_gear_and_expiry_never_auto_charges(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir, companion_v2=True)
        try:
            a = _fake_spawn(d, "finn", "P01")
            a.is_companion = True
            a.owner_player = "P01"
            a.companion_tier = "veteran"
            a.companion_gear_tier = 2
            a.companion_unit_cost = 16
            a.companion_prepaid_emeralds = 16  # 1 prepaid turn
            a.companion_expires_at = time.time() - 5.0

            with (
                patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=type("G", (), {"gear_tier": 4})())),
                patch.object(d.guardrails, "take_item", new=AsyncMock(return_value=True)) as mock_take,
            ):
                # Turn 1: consumes prepaid 16E, upgrades gear 2 -> 4, NEVER calls take_item!
                await d._tick_companion_v2_expiry(a, time.time())
                self.assertEqual(a.companion_prepaid_emeralds, 0)
                self.assertEqual(a.companion_gear_tier, 4)
                mock_take.assert_not_awaited()
                self.assertTrue(any("humanai companionv2 gear Finn veteran 4" in c for c in rc.log), rc.log)

                # Same gear again: the outfit is still refilled (apples, potions, arrows)
                rc.log.clear()
                a.companion_prepaid_emeralds, a.companion_expires_at = 16, time.time() - 5.0
                await d._tick_companion_v2_expiry(a, time.time())
                self.assertIn("humanai companionv2 gear Finn veteran 4", rc.log)

                # Turn 2: expired with 0 balance -> farewell & despawn, ZERO take_item!
                a.companion_expires_at = time.time() - 5.0
                await d._tick_companion_v2_expiry(a, time.time())
                mock_take.assert_not_awaited()
                self.assertNotIn("finn", d.active_roaming)
        finally:
            await mem.close()

    async def test_owner_offline_pauses_and_rejoin_resumes_exact_balance(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir, companion_v2=True)
        try:
            a = _fake_spawn(d, "elara", "P01")
            a.is_companion = True
            a.owner_player = "P01"
            a.companion_tier = "elite"
            a.companion_gear_tier = 3
            a.companion_unit_cost = 32
            a.companion_prepaid_emeralds = 64
            a.companion_expires_at = time.time() + 450.0

            await d.handle_log_event(LogEvent("leave", "P01", "left"))
            self.assertNotIn("elara", d.active_roaming)
            self.assertIn("p01", d.paused_companions)
            rem_saved = float(d.paused_companions["p01"]["remaining_sec"])
            self.assertGreater(rem_saved, 440.0)

            async def fake_sp(**kw):
                return _fake_spawn(d, kw["cfg"]["id"], kw["player"])

            with patch.object(d, "_spawn_adaptive_fake_player", side_effect=fake_sp):
                await d.handle_log_event(LogEvent("join", "P01", "joined"))
            self.assertIn("elara", d.active_roaming)
            self.assertNotIn("p01", d.paused_companions)
            resumed = d.active_roaming["elara"]
            self.assertEqual(resumed.companion_prepaid_emeralds, 64)
            self.assertEqual(resumed.companion_tier, "elite")
            self.assertGreater(resumed.companion_expires_at - time.time(), 440.0)
        finally:
            await mem.close()

    async def test_v1_contract_survives_a_relog_and_an_empty_server(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir, companion_v2=False)

        async def fake_sp(**kw):
            return _fake_spawn(d, kw["cfg"]["id"], kw["player"])

        try:
            for way in ("leave line", "empty server"):
                a = _fake_spawn(d, "finn", "P01")
                a.is_companion, a.owner_player, a.companion_expires_at = True, "P01", time.time() + 700.0
                if way == "leave line":
                    await d.handle_log_event(LogEvent("leave", "P01", "left"))
                else:
                    await d._despawn_roaming(a)
                self.assertNotIn("finn", d.active_roaming, way)
                rc.log.clear()
                with patch.object(d, "_spawn_adaptive_fake_player", side_effect=fake_sp):
                    await d.handle_log_event(LogEvent("join", "P01", "joined"))
                back = d.active_roaming["finn"]
                self.assertAlmostEqual(back.companion_expires_at - time.time(), 700.0, delta=10.0)
                self.assertIn("humanai companion Finn P01 follow", rc.log)
                self.assertFalse(any("companionv2 config" in c for c in rc.log), "v1 has no tiers in the mod")
            # Its end is an end: nothing is kept for later
            await d._dismiss_companion(back)
            self.assertEqual(d.paused_companions, {})
        finally:
            await mem.close()

    async def test_companion_is_sent_for_through_a_portal_unless_it_guards(self) -> None:
        d, mem, _ = await _make_h5_director(self.tmp_dir)
        try:
            a = _fake_spawn(d, "sera", "P01")
            a.is_companion, a.owner_player = True, "P01"
            self.assertFalse(d._owner_changed_dimension(a))
            d.player_positions["P01"] = (0.0, 70.0, 0.0, "minecraft:the_nether")
            self.assertTrue(d._owner_changed_dimension(a))
            a.stance = "guard"
            self.assertFalse(d._owner_changed_dimension(a))
        finally:
            await mem.close()

    async def test_owner_can_call_or_dismiss_a_companion_out_of_earshot(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir)
        try:
            a = _fake_spawn(d, "sera", "P01", dim="minecraft:the_nether")
            a.is_companion, a.owner_player, a.stance, a.companion_expires_at = True, "P01", "guard", time.time() + 600.0
            await d._handle_chat("P02", "@sera dismiss")
            await d._handle_chat("P01", "@sera should I dismiss you?")
            self.assertEqual((a.stance, "sera" in d.active_roaming), ("guard", True))
            await d._handle_chat("P01", "@sera follow me")
            self.assertEqual(a.stance, "follow")
            self.assertIn("humanai companion Sera P01 follow", rc.log)
            await d._handle_chat("P01", "@sera dismiss")
            self.assertNotIn("sera", d.active_roaming)
            self.assertEqual(d.paused_companions, {})
        finally:
            await mem.close()

    async def test_companion_death_is_told_to_its_owner(self) -> None:
        d, mem, rc = await _make_h5_director(self.tmp_dir)
        try:
            a = _fake_spawn(d, "sera", "P01")
            a.is_companion, a.owner_player, a.companion_prepaid_emeralds = True, "P01", 32
            await d.handle_log_event(LogEvent("npc_killed", "env", "Sera|NONE"))
            self.assertTrue(any("Contract over, 32 unspent" in c for c in rc.log), rc.log)
            self.assertEqual(d.paused_companions, {})
        finally:
            await mem.close()

    async def test_old_jar_unknown_companionv2_swallowed(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith(("humanai companionv2 ", "humanai kestrel ", "humanai dorin ", "humanai odette ", "humanai worker ", "humanai mira ", "humanai tomas ")):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_h5_director(self.tmp_dir, companion_v2=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai companionv2 flag true" in c for c in rc.log))
        finally:
            await mem.close()

    async def test_prepay_and_hire_with_emerald_blocks_and_change(self) -> None:
        inv = {
            "P01": {"minecraft:emerald_block": 2, "minecraft:emerald": 0},
            "P02": {"minecraft:emerald_block": 1, "minecraft:emerald": 6},
        }
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"], inventories=inv))
        d, mem, _ = await _make_h5_director(self.tmp_dir, companion_v2=True, rcon=rc)
        try:
            a = _fake_spawn(d, "sera", "P01")
            a.is_companion = True
            a.owner_player = "P01"
            a.companion_tier = "veteran"
            a.companion_gear_tier = 2
            a.companion_unit_cost = 16
            a.companion_prepaid_emeralds = 0
            a.companion_expires_at = time.time() + 600.0

            # 16E paid with 2 emerald blocks (18E) -> 0 blocks, 2 loose emeralds change
            ok, _ = await d._prepay_companion_turns("P01", a, 1)
            self.assertTrue(ok)
            self.assertEqual(inv["P01"]["minecraft:emerald_block"], 0)
            self.assertEqual(inv["P01"]["minecraft:emerald"], 2)
            self.assertEqual(a.companion_prepaid_emeralds, 16)

            # Insufficient blocks + loose emeralds -> False and inventory untouched
            ok_low, _ = await d._prepay_companion_turns("P01", a, 1)
            self.assertFalse(ok_low)
            self.assertEqual(inv["P01"]["minecraft:emerald_block"], 0)
            self.assertEqual(inv["P01"]["minecraft:emerald"], 2)
            self.assertEqual(a.companion_prepaid_emeralds, 16)

            # Hire P02 (veteran=16E) with 1 block (9E) + 6 loose (15E < 16E) -> refused, untouched
            mock_gear = AsyncMock(return_value=type("G", (), {"gear_tier": 3})())
            async def fake_sp(**kw):
                return _fake_spawn(d, kw["cfg"]["id"], kw["player"])
            with (
                patch("src.world_director.inspect_player_gear", new=mock_gear),
                patch.object(d, "_spawn_adaptive_fake_player", side_effect=fake_sp),
            ):
                ok_h0, _ = await d._hire_companion("P02", "finn", tier="veteran")
                self.assertFalse(ok_h0)
                self.assertEqual(inv["P02"]["minecraft:emerald_block"], 1)
                self.assertEqual(inv["P02"]["minecraft:emerald"], 6)
                # Add 1 block (total 24E >= 16E): takes 6 loose + 2 blocks (18E) -> 2 loose change (8E left)
                inv["P02"]["minecraft:emerald_block"] = 2
                ok_h1, _ = await d._hire_companion("P02", "finn", tier="veteran")
                self.assertTrue(ok_h1)
                self.assertEqual(inv["P02"]["minecraft:emerald_block"], 0)
                self.assertEqual(inv["P02"]["minecraft:emerald"], 8)
        finally:
            await mem.close()

    async def test_soft_reload_restores_v2_fields_and_paused_companions(self) -> None:
        replies = default_rcon_replies(
            players=["P01", "Sera"],
            positions={"P01": (0.5, 64.0, 0.5), "Sera": (2.5, 64.0, 0.5)},
        )
        rc = FakeRcon(replies=replies)
        d, mem, _ = await _make_h5_director(self.tmp_dir, companion_v2=True, rcon=rc)
        try:
            exp = time.time() + 900.0
            await mem.set_kv(
                "active_companions",
                {
                    "sera": {
                        "owner": "P01",
                        "expires_at": exp,
                        "tier": "elite",
                        "gear_tier": 4,
                        "unit_cost": 24,
                        "prepaid_emeralds": 48,
                        "stance": "guard",
                    }
                },
            )
            paused_payload = {
                "p02": {
                    "npc_id": "elara",
                    "owner": "P02",
                    "remaining_sec": 321.5,
                    "tier": "veteran",
                    "gear_tier": 3,
                    "unit_cost": 16,
                    "prepaid_emeralds": 32,
                    "stance": "follow",
                }
            }
            await mem.set_kv("paused_companions", paused_payload)

            with (
                patch.object(d, "sync_offline_whitelist_and_ops", new=AsyncMock()),
                patch.object(d, "_setup_npc_visual_teams", new=AsyncMock()),
                patch.object(d, "_sync_worker_config_to_java", new=AsyncMock()),
            ):
                await d.startup_cleanup()

            self.assertIn("sera", d.active_roaming)
            sera = d.active_roaming["sera"]
            self.assertTrue(sera.is_companion)
            self.assertEqual(sera.companion_tier, "elite")
            self.assertEqual(sera.companion_gear_tier, 4)
            self.assertEqual(sera.companion_unit_cost, 24)
            self.assertEqual(sera.companion_prepaid_emeralds, 48)
            self.assertEqual(sera.stance, "guard")
            self.assertIn("p02", d.paused_companions)
            self.assertEqual(d.paused_companions["p02"]["npc_id"], "elara")
            self.assertEqual(d.paused_companions["p02"]["prepaid_emeralds"], 32)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
