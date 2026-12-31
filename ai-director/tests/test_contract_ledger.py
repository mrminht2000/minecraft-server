"""Paid contracts and quest turn-ins must survive lost RCON replies, deaths, logouts and restarts."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Callable
from unittest.mock import AsyncMock, patch

from src.config import Settings
from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from src.memory_store import MemoryStore
from src.rcon_client import RconError
from src.world_director import ActiveRoamingNpc, WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies

EMERALD, BLOCK, WHEAT = "minecraft:emerald", "minecraft:emerald_block", "minecraft:wheat"


class LossyRcon(FakeRcon):
    """`lose`: matching commands run but their reply is lost. `down`: nothing reaches the server."""

    def __init__(self, inv: dict[str, dict[str, int]], players: list[str], **replies: Any) -> None:
        super().__init__(replies={**default_rcon_replies(players=players, inventories=inv), **replies.get("extra", {})})
        self.lose: Callable[[str], bool] = lambda _c: False
        self.down = False
        self.down_after_loss = False

    async def command(self, cmd: str) -> str:
        if self.down:
            raise RconError("connection refused")
        reply = await super().command(cmd)
        if self.lose(cmd):
            self.lose = lambda _c: False
            self.down = self.down_after_loss
            raise RconError("reply lost")
        return reply


class _Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.mem = MemoryStore(self.dir / "t.db")
        await self.mem.init()
        self.inv: dict[str, dict[str, int]] = {}

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    def rcon(self, players: list[str], extra: dict[str, Any] | None = None) -> LossyRcon:
        return LossyRcon(self.inv, players, extra=extra or {})

    def director(self, rc: FakeRcon, online: tuple[str, ...] = (), **flags: Any) -> WorldDirector:
        """Private contracts across restarts; shared-contract cases explicitly override the mode."""
        flags.setdefault("play_together", False)
        d = WorldDirector(
            Settings(
                db_path=self.dir / "t.db", personas_dir=PERSONAS_DIR, mc_data_dir=self.dir / "mc",
                whitelist_users={"P01", "P02", "P03", "P04", "P05"}, chat_cooldown_sec=0.0, **flags,
            ),
            rc, self.mem, FakeBrain(),  # type: ignore[arg-type]
        )
        d.online_players.update(online)
        for p in online:
            d.player_positions[p] = (0.0, 64.0, 0.0, "minecraft:overworld")
        d._preseed_skinrestorer_file = AsyncMock()  # type: ignore[method-assign]
        d._wait_for_bot = AsyncMock()  # type: ignore[method-assign]

        async def spawn(**kw: Any) -> ActiveRoamingNpc:
            d.spawned_gear = kw["gear"].gear_tier  # type: ignore[attr-defined]
            return self.companion(d, kw["cfg"]["id"], "", 0)

        d._spawn_adaptive_fake_player = AsyncMock(side_effect=spawn)  # type: ignore[method-assign]
        return d

    @staticmethod
    def companion(d: WorldDirector, cid: str, owner: str, prepaid: int, left: float = 600.0) -> ActiveRoamingNpc:
        now = time.time()
        act = ActiveRoamingNpc(
            npc_id=cid, mc_name=cid.capitalize(), display_name=cid.capitalize(), tag=f"mc1_roam_{cid}",
            dimension="minecraft:overworld", tier=3, is_bandit=False, stance="follow", spawned_at=now,
            last_interaction=now, x=0.0, y=64.0, z=0.0, is_fake_player=True,
        )
        if owner:
            act.is_companion, act.owner_player, act.companion_unit_cost = True, owner, 16
            act.companion_prepaid_emeralds, act.companion_expires_at = prepaid, now + left
        d.active_roaming[cid] = act
        return act

    def wealth(self, p: str) -> int:
        bag = self.inv.get(p, {})
        return bag.get(BLOCK, 0) * 9 + bag.get(EMERALD, 0)

    async def start(self, d: WorldDirector) -> None:
        with (
            patch.object(d, "sync_offline_whitelist_and_ops", new=AsyncMock()),
            patch.object(d, "_setup_npc_visual_teams", new=AsyncMock()),
            patch.object(d, "_sync_worker_config_to_java", new=AsyncMock()),
        ):
            await d.startup_cleanup()

    async def one_tick(self, d: WorldDirector) -> None:
        async def stop(_sec: float) -> None:
            d._stop.set()

        d._stop.clear()
        with patch("src.world_director.asyncio.sleep", new=stop):
            await d.run_director_loop()


class TestQuestTurnIn(_Case):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.inv["P01"] = {WHEAT: 20, EMERALD: 0}
        self.qid = await self.mem.create_quest("P01", "freya", "Freya", "deliver_item", WHEAT, 16, 6, "Bring wheat")

    async def turn_in(self, d: WorldDirector) -> tuple[bool, str]:
        ok, _note, reason, _ = await d._try_complete_quest_detailed("P01", "freya", "Freya")
        return ok, reason

    def assert_settled(self) -> None:
        self.assertEqual(self.inv["P01"], {WHEAT: 4, EMERALD: 6})

    async def test_lost_clear_reply_still_pays(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        rc.lose = lambda c: " run clear P01" in c
        self.assertEqual(await self.turn_in(d), (True, "ok"))
        self.assert_settled()
        self.assertEqual(await self.mem.get_owed(), [])
        self.assertEqual(rc.storage, {})

    async def test_connection_lost_mid_turn_in_is_settled_after_restart(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        rc.lose, rc.down_after_loss = (lambda c: " run clear P01" in c), True
        self.assertEqual(await self.turn_in(d), (False, "pending"))
        self.assertEqual(self.inv["P01"], {WHEAT: 4, EMERALD: 0})
        self.assertEqual(await self.turn_in(d), (False, "pending"))  # still down: nothing is taken twice
        rc.down = False
        d2 = self.director(rc, ("P01",))
        for _ in range(3):
            await d2._tick_owed_items()
        self.assert_settled()
        self.assertEqual((await self.mem.get_quest(self.qid))["status"], "completed")

    async def test_asking_again_finishes_the_first_turn_in(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        rc.lose, rc.down_after_loss = (lambda c: " run clear P01" in c), True
        await self.turn_in(d)
        rc.down = False
        self.assertEqual(await self.turn_in(d), (True, "ok"))
        self.assert_settled()

    async def test_lost_give_reply_is_not_paid_twice(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        rc.lose, rc.down_after_loss = (lambda c: " run give P01" in c), True
        self.assertTrue((await self.turn_in(d))[0])
        rc.down = False
        d2 = self.director(rc, ("P01",))
        for _ in range(3):
            await d2._tick_owed_items()
        self.assert_settled()

    async def test_give_that_never_ran_is_paid_later(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        real = d._deliver_owed_items
        d._deliver_owed_items = AsyncMock()  # type: ignore[method-assign]
        self.assertTrue((await self.turn_in(d))[0])
        self.assertEqual(self.inv["P01"][EMERALD], 0)
        d._deliver_owed_items = real  # type: ignore[method-assign]
        rc.replies["give "] = "No player was found"  # e.g. the player is on the death screen or just left
        await d._tick_owed_items()
        rc.replies.update(default_rcon_replies(players=["P01"], inventories=self.inv))
        await d._tick_owed_items()
        self.assert_settled()

    async def test_command_arriving_late_can_no_longer_take_items(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        token = (await self.mem.add_owed("P01", [(WHEAT, 16)], quest_id=self.qid))[0]
        await d._tick_owed_items()
        path = f"storage mc1:ledger {token}"
        rc.storage[path.split(" ", 1)[1]] = 0
        await rc.command(f"execute unless data {path} store result {path} int 1 run clear P01 {WHEAT} 16")
        self.assertEqual(self.inv["P01"][WHEAT], 20)
        self.assertEqual((await self.mem.get_quest(self.qid))["status"], "active")

    async def test_quest_dropped_while_unsettled_returns_the_items(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        rc.lose, rc.down_after_loss = (lambda c: " run clear P01" in c), True
        await self.turn_in(d)
        await self.mem.abandon_quest("P01", self.qid)
        rc.down = False
        await d._tick_owed_items()
        self.assertEqual(self.inv["P01"], {WHEAT: 20, EMERALD: 0})

    async def test_npc_never_denies_a_quest_that_is_still_being_settled(self) -> None:
        d = self.director(self.rcon(["P01"]), ("P01",))
        for reason in ("pending", "take_failed"):
            said = d._quest_failure_speech("freya", "P01", reason)
            self.assertEqual(said, d._msg({"pending": "ledger_pending", "take_failed": "ledger_retry"}[reason]))

    async def test_refused_take_asks_to_try_again_instead_of_claiming_missing_items(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        for prefix in [k for k in rc.replies if k.startswith("clear")]:
            real = rc.replies[prefix]
            rc.replies[prefix] = lambda c, real=real: (
                (real(c) if callable(real) else real) if c.endswith(" 0") else "No items were found on player P01"
            )
        self.assertEqual(await self.turn_in(d), (False, "take_failed"))
        self.assertEqual(self.inv["P01"], {WHEAT: 20, EMERALD: 0})
        self.assertEqual(len(await self.mem.get_active_quests("P01")), 1)

    async def test_npc_positions_never_enter_the_player_list(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        rc.replies["data get entity Aetherion Pos"] = "Aetherion has the following entity data: [1.0d, 70.0d, 2.0d]"
        before = set(d.player_positions)
        self.assertEqual((await d.get_player_pos("Aetherion"))[:3], (1.0, 70.0, 2.0))
        self.assertEqual(set(d.player_positions), before)

    async def test_too_few_items_touches_nothing(self) -> None:
        self.inv["P01"][WHEAT] = 10
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",))
        self.assertEqual(await self.turn_in(d), (False, "missing_items"))
        self.assertFalse([c for c in rc.log if c.startswith(("give ", f"clear P01 {WHEAT} 16"))])


class TestCompanionBalance(_Case):
    async def test_dismissal_at_rest_refunds_even_when_the_give_is_lost(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",), companion_v2=True)
        self.companion(d, "sera", "P01", 300)
        await d.handle_log_event(LogEvent("npc_killed", "mob", "Sera|NONE"))
        self.assertEqual(self.wealth("P01"), 0)
        await d._handle_chat("P01", "@sera dismiss")
        await d._handle_chat("P01", "@sera dismiss")
        self.assertEqual(self.wealth("P01"), 300)
        self.assertEqual((await self.mem.get_kv("paused_companions")), {})
        self.assertNotIn("sera", d.active_roaming)

    async def test_refund_waits_for_an_offline_owner(self) -> None:
        rc = self.rcon(["P02"], {"give P01": "No player was found"})
        d = self.director(rc, ("P02",), companion_v2=True)
        self.companion(d, "sera", "P01", 300)
        await d._dismiss_companion(d.active_roaming["sera"])
        self.assertEqual(self.wealth("P01"), 0)
        d2 = self.director(self.rcon(["P01"]), ("P01",), companion_v2=True)
        await d2._tick_owed_items()
        await d2._tick_owed_items()
        self.assertEqual(self.wealth("P01"), 300)

    async def test_last_player_leaving_keeps_the_balance(self) -> None:
        rc = self.rcon([])
        d = self.director(rc, companion_v2=True)
        self.companion(d, "sera", "P01", 300)
        await self.one_tick(d)
        saved = await self.mem.get_kv("paused_companions")
        self.assertEqual(saved["p01"]["prepaid_emeralds"], 300)
        self.assertGreater(saved["p01"]["remaining_sec"], 590)

    async def test_unknown_position_keeps_the_balance_and_comes_back(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",), companion_v2=True)
        self.companion(d, "sera", "P01", 300)
        with patch.object(d, "get_roaming_pos", new=AsyncMock(return_value=None)):
            await self.one_tick(d)
        self.assertEqual((await self.mem.get_kv("paused_companions"))["p01"]["prepaid_emeralds"], 300)
        await d._tick_companion_contracts(time.time() + 20.0)
        self.assertEqual(d.active_roaming["sera"].companion_prepaid_emeralds, 300)
        self.assertEqual(d.paused_companions, {})

    async def test_cold_start_with_nobody_online_keeps_the_contract(self) -> None:
        now = time.time()
        await self.mem.set_kv("active_companions", {"sera": {
            "owner": "P01", "expires_at": now - 3000.0, "saved_at": now - 3500.0, "tier": "elite", "gear_tier": 4,
            "unit_cost": 32, "prepaid_emeralds": 96, "stance": "guard",
        }})
        for booting in (True, False):  # first the director starts before Minecraft answers, then normally
            rc = self.rcon([])
            rc.down = booting
            d = self.director(rc, companion_v2=True)
            await self.start(d)
            await d._persist_active_companions()
        meta = (await self.mem.get_kv("paused_companions"))["p01"]
        self.assertEqual((meta["prepaid_emeralds"], meta["tier"], meta["npc_id"]), (96, "elite", "sera"))
        self.assertAlmostEqual(meta["remaining_sec"], 500.0, delta=2.0)

    async def test_flag_off_keeps_every_balance(self) -> None:
        now = time.time()
        await self.mem.set_kv("active_companions", {"sera": {"owner": "P01", "expires_at": now + 100, "prepaid_emeralds": 40}})
        await self.mem.set_kv("paused_companions", {"p02": {"npc_id": "finn", "owner": "P02", "prepaid_emeralds": 32}})
        for _ in range(2):
            d = self.director(self.rcon(["P01", "P02"]), ("P01", "P02"), companion_v2=False)
            await self.start(d)
            await d._tick_owed_items()
        self.assertEqual((self.wealth("P01"), self.wealth("P02")), (0, 0))
        self.assertEqual({k: m["prepaid_emeralds"] for k, m in d.paused_companions.items()}, {"p01": 40, "p02": 32})
        await d._handle_chat("P01", "@sera dismiss")
        self.assertEqual(self.wealth("P01"), 40)

    async def test_failed_resume_retries_and_can_be_dismissed(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",), companion_v2=True)
        self.companion(d, "sera", "P01", 48)
        await d.handle_log_event(LogEvent("leave", "P01", "left"))
        d.online_players.add("P01")
        d._spawn_adaptive_fake_player.side_effect = RconError("timeout")  # type: ignore[attr-defined]
        with self.assertRaises(RconError):
            await d._resume_companion_for_player("P01")
        self.assertIn("p01", d.paused_companions)
        d._spawn_adaptive_fake_player.side_effect = None  # type: ignore[attr-defined]
        d._spawn_adaptive_fake_player.return_value = None  # type: ignore[attr-defined]
        await d._tick_companion_contracts(time.time() + 20.0)
        ok, note = await d._hire_companion("P01", "finn")
        self.assertFalse(ok)
        self.assertIn("@sera dismiss", note)
        await d._handle_waiting_companion_chat("P01", "@sera dismiss")
        self.assertEqual(self.wealth("P01"), 48)
        self.assertEqual(d.paused_companions, {})

    async def test_absent_owners_hold_no_slot_and_their_clock_stops(self) -> None:
        rc = self.rcon(["P05"])
        d = self.director(rc, ("P05",), companion_v2=True)
        self.inv["P05"] = {EMERALD: 64}
        for cid, owner in (("sera", "P01"), ("finn", "P02"), ("elara", "P03"), ("garrick", "P04")):
            act = self.companion(d, cid, owner, 16)
            act.companion_seen_at = time.time() - 200.0  # the leave line was never seen in the log
        await self.one_tick(d)
        self.assertEqual(len(d.paused_companions), 4)
        for meta in d.paused_companions.values():
            self.assertAlmostEqual(meta["remaining_sec"], 800.0, delta=3.0)
        with patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=type("G", (), {"gear_tier": 3})())):
            ok, _ = await d._hire_companion("P05", "sera", tier="recruit")
        self.assertTrue(ok)
        # The mod lowers a recruit by one tier itself, so it must get the owner's own tier.
        self.assertTrue(any(c == "humanai companionv2 config Sera P05 sera recruit 3 follow" for c in rc.log), rc.log)

    async def test_prepay_racing_with_departure_is_returned(self) -> None:
        self.inv["P01"] = {EMERALD: 64}
        d = self.director(self.rcon(["P01"]), ("P01",), companion_v2=True)
        act = self.companion(d, "sera", "P01", 0)

        original_take = d._take_emeralds_or_blocks

        async def leaves(*args: Any) -> bool:
            charged = await original_take(*args)
            await d._despawn_roaming(act)
            return charged

        with patch.object(d, "_take_emeralds_or_blocks", new=leaves):
            ok, _ = await d._prepay_companion_turns("P01", act, 1)
        self.assertFalse(ok)
        self.assertEqual(self.wealth("P01"), 64)

    async def test_strangers_cannot_dismiss_and_chat_gives_no_free_time(self) -> None:
        d = self.director(self.rcon(["P01", "P02"]), ("P01", "P02"), companion_v2=True)
        act = self.companion(d, "sera", "P01", 16, left=30.0)
        expires = act.companion_expires_at
        d.brain.decide = AsyncMock(  # type: ignore[method-assign]
            return_value=NpcDecision("Farewell.", "friendly", "companion_dismiss", {}, 0, "")
        )
        await d._talk_to_roaming_npc("P02", act, "@sera dismiss")
        self.assertIn("sera", d.active_roaming)
        self.assertEqual(act.companion_expires_at, expires)
        await d._talk_to_roaming_npc("P01", act, "@sera dismiss")
        self.assertNotIn("sera", d.active_roaming)
        self.assertEqual(self.wealth("P01"), 16)


class TestBramContract(_Case):
    START = "humanai builder start Bram P01 flatten journeyman none north"

    def bram(self, d: WorldDirector, *owners: str) -> None:
        for p in owners:
            d.active_builders[p.lower()] = {
                "owner": p, "tier": "journeyman", "mc_name": "Bram", "v2": True, "contract_id": f"bram-{p.lower()}",
            }

    def paybox(self, start_reply: str) -> tuple[LossyRcon, dict[str, int]]:
        box = {"credit": 50}

        def charge(cmd: str) -> str:
            box["credit"] -= int(cmd.split()[-1])
            return "PAID"

        def refund(cmd: str) -> str:
            box["credit"] += int(cmd.split()[-1])
            return "REFUNDED"

        return self.rcon(["P01"], {
            "humanai worker charge ": charge, "humanai worker refund ": refund, "humanai builder start ": start_reply,
        }), box

    async def test_lost_start_reply_keeps_fee_only_if_the_job_runs(self) -> None:
        for reply, credit in (("STARTED FlattenArea ops=9", 30), ("ERR nothing_to_do", 50)):
            rc, box = self.paybox(reply)
            d = self.director(rc, ("P01",), bram_contract_v2=True)
            rc.lose = lambda c: " run humanai builder start" in c
            ok, _ = await d._charge_and_start_builder("P01", 20, self.START)
            self.assertEqual((ok, box["credit"]), (credit == 30, credit))

    async def test_outage_after_each_step_is_settled_once_after_restart(self) -> None:
        for lost, reply, credit in (
            ("worker charge", "STARTED x", 50), ("builder start", "STARTED x", 30),
            ("builder start", "ERR busy", 50), ("worker refund", "ERR busy", 50),
        ):
            with self.subTest(lost=lost, reply=reply):
                rc, box = self.paybox(reply)
                d = self.director(rc, ("P01",), bram_contract_v2=True)
                rc.lose, rc.down_after_loss = (lambda c, s=lost: f" run humanai {s}" in c), True
                await d._charge_and_start_builder("P01", 20, self.START)
                rc.down = False
                d2 = self.director(rc, ("P01",), bram_contract_v2=True)
                await self.start(d2)
                for _ in range(3):
                    await d2._tick_builder_contracts(time.time())
                self.assertEqual(box["credit"], credit)
                self.assertEqual(await self.mem.get_kv("bram_charges"), {})

    async def test_bram_is_shared_once_the_job_is_done(self) -> None:
        state = {"status": "WORKING FlattenArea 1/9 (11%)"}
        rc = self.rcon(["P01", "P02"], {
            "humanai builder status ": lambda _c: state["status"],
            "humanai builder audit ": "AUDIT bot=Bram mode=FLATTEN paused=false owner=P01",
        })
        d = self.director(rc, ("P01", "P02"), bram_contract_v2=True)
        self.bram(d, "P01")
        with patch("src.world_director.asyncio.sleep", new=AsyncMock()):
            self.assertFalse((await d._hire_builder("P02", "journeyman"))[0])
            state["status"] += " PAUSED:Stone"
            self.assertFalse((await d._hire_builder("P02", "journeyman"))[0])  # P01 is here and can restock
            state["status"] = "IDLE"
            self.assertTrue((await d._hire_builder("P02", "journeyman"))[0])
        self.assertEqual(set(d.active_builders), {"p01", "p02"})

    async def test_paused_job_of_an_absent_owner_does_not_block_bram(self) -> None:
        rc = self.rcon(["P02"], {
            "humanai builder status ": "WORKING FlattenArea 1/9 (11%) PAUSED:Stone",
            "humanai builder audit ": "AUDIT bot=Bram paused=Stone owner=P01",
        })
        d = self.director(rc, ("P02",), bram_contract_v2=True)
        self.bram(d, "P01")
        with patch("src.world_director.asyncio.sleep", new=AsyncMock()):
            self.assertTrue((await d._hire_builder("P02", "journeyman"))[0])

    async def test_only_the_job_owner_can_cancel_or_send_bram_away(self) -> None:
        rc = self.rcon(["P01", "P02"], {
            "humanai builder status ": "WORKING FlattenArea 1/9 (11%)",
            "humanai builder audit ": "AUDIT bot=Bram paused=false owner=P01",
            "humanai worker stop ": "STOPPED id=bram-p02 refund=7 escrow_left=0",
        })
        d = self.director(rc, ("P01", "P02"), bram_contract_v2=True)
        self.bram(d, "P01", "P02")
        for tool in ("cancel_job", "resume_job", "dismiss_builder"):
            d.brain.decide = AsyncMock(return_value=NpcDecision("Aye.", "neutral", tool, {}, 0, ""))  # type: ignore[method-assign]
            await d._handle_builder_chat("P02", "@bram you are dismissed" if tool == "dismiss_builder" else "@bram")
        self.assertFalse([c for c in rc.log if c.startswith(("humanai builder cancel", "humanai builder resume", "player Bram"))])
        self.assertEqual(set(d.active_builders), {"p01"})
        self.assertEqual(self.wealth("P02"), 7)
        d.brain.decide = AsyncMock(return_value=NpcDecision("Aye.", "neutral", "cancel_job", {}, 0, ""))  # type: ignore[method-assign]
        await d._handle_builder_chat("P01", "@bram")
        self.assertNotIn("humanai builder cancel Bram", rc.log)  # he asks first
        await d._handle_builder_chat("P01", "@bram yes")
        self.assertIn("humanai builder cancel Bram", rc.log)

    async def test_unbuilt_share_of_the_fee_is_returned_exactly_once(self) -> None:
        for v2, fee_key in ((True, "bram_v2_contracts"), (False, "active_builders")):
            for lost, back in (("", 15), ("cancel", 15), ("before", 0)):
                with self.subTest(v2=v2, lost=lost):
                    state = {"job": True}

                    def cancel(_c: str, s: dict[str, bool] = state) -> str:
                        s["job"] = False
                        return "CANCELLED unbuilt=7500"

                    rc = self.rcon(["P01"], {
                        "humanai builder status ": lambda _c, s=state: "WORKING FlattenArea 5/20 (25%)" if s["job"] else "IDLE",
                        "humanai builder audit ": "AUDIT bot=Bram paused=false owner=P01", "humanai builder cancel ": cancel,
                    })
                    d = self.director(rc, ("P01",), bram_contract_v2=v2)
                    d.active_builders = {}
                    self.bram(d, "P01")
                    d.active_builders["p01"].update(job_fee=20, expires_at=time.time() + 900)
                    before = self.wealth("P01")
                    if lost == "before":  # the command never reached the server: the job and its fee stay
                        real = rc.command

                        async def command(cmd: str) -> str:
                            if " run humanai builder cancel" in cmd:
                                raise ConnectionError("gone")
                            return await real(cmd)

                        rc.command = command  # type: ignore[method-assign]
                    elif lost:
                        rc.lose, rc.down_after_loss = (lambda c: " run humanai builder cancel" in c), True
                    await d._cancel_builder_job("p01", own_fee=True)
                    rc.down = False
                    d.active_builders = await self.mem.get_kv(fee_key)  # as after a restart
                    for _ in range(3):
                        await d._tick_builder_contracts(time.time())
                        await d._tick_owed_items()
                    self.assertEqual(self.wealth("P01") - before, back)
                    self.assertEqual(d.active_builders["p01"].get("job_fee"), None if back else 20)
                    self.assertNotIn("cancel", d.active_builders["p01"])

    async def test_v1_refund_still_due_survives_a_director_restart(self) -> None:
        for online in ((), ("P01",)):
            with self.subTest(online=online):
                rc = self.rcon(list(online), {"humanai builder status ": "IDLE"})
                token = self.mem.new_token()
                self.inv["P01"] = {}
                rc.storage[f"mc1:ledger {token}"] = 1 + 10_000  # the job went away unbuilt, the answer never arrived
                await self.mem.set_kv("active_builders", {
                    "p01": {"owner": "P01", "mc_name": "Bram", "expires_at": time.time() + 900, "job_fee": 9, "cancel": token},
                })
                d = self.director(rc, online, bram_contract_v2=False)
                await self.start(d)
                before = self.wealth("P01")
                rc.replies["list"] = "There are 1 of a max of 8 players online: P01"
                d.online_players.add("P01")
                for _ in range(3):
                    await d._tick_builder_contracts(time.time())
                    await d._tick_owed_items()
                self.assertEqual(self.wealth("P01") - before, 9)

    async def test_v1_job_outlives_the_contract_time_and_a_restart(self) -> None:
        for status, stays in (("WORKING Blueprint:cottage 5/90 (6%) PAUSED:Oak Planks@1,64,2", True), ("IDLE", False)):
            with self.subTest(status=status):
                rc = self.rcon(["P01", "Bram"], {"humanai builder status ": status, "humanai builder audit ": "AUDIT owner=P01"})
                d = self.director(rc, ("P01",), bram_contract_v2=False)
                self.bram(d, "P01")
                d.active_builders["p01"].update(expires_at=time.time() - 5, job_fee=9)
                await d._persist_active_builders()
                await d._tick_builder_contracts(time.time())
                self.assertEqual("p01" in d.active_builders, stays)
                self.assertEqual("player Bram kill" in rc.log, not stays)
                rc = self.rcon([], {"humanai builder status ": status, "humanai builder audit ": "AUDIT owner=P01"})
                d = self.director(rc, bram_contract_v2=False)
                await self.start(d)  # nobody online
                self.assertEqual(d.active_builders.get("p01", {}).get("job_fee"), 9 if stays else None)
                self.assertEqual("player Bram kill" in rc.log, not stays)

    async def test_lost_stop_reply_still_returns_the_credit(self) -> None:
        state = {"open": True}

        def stop(_c: str) -> str:
            state["open"] = False
            return "STOPPED id=bram-p01 refund=12"

        rc = self.rcon(["P01"], {
            "humanai worker stop ": stop,
            "humanai worker status ": lambda _c: "WORKER id=bram-p01 credit=12 wages=3" if state["open"] else "ERR not_found",
        })
        d = self.director(rc, ("P01",), bram_contract_v2=True)
        rc.lose = lambda c: c.startswith("humanai worker stop")
        self.assertEqual(await d._stop_bram_contract("bram-p01"), 12)

    async def test_director_restart_leaves_a_working_bram_alone(self) -> None:
        await self.mem.set_kv("bram_v2_contracts", {"p01": {"owner": "P01", "tier": "journeyman", "mc_name": "Bram"}})
        for status, killed in (("WORKING MoveStructure 5/90 (6%)", False), ("IDLE", True)):
            rc = self.rcon(["Bram"], {"humanai builder status ": status, "humanai builder audit ": "AUDIT owner=P01"})
            d = self.director(rc, bram_contract_v2=True)
            await self.start(d)
            self.assertEqual("player Bram kill" in rc.log, killed)
            self.assertIn("p01", d.active_builders)

    async def test_contract_made_while_the_flag_was_off_is_imported(self) -> None:
        await self.start(self.director(self.rcon([]), bram_contract_v2=True))
        await self.mem.set_kv("bram_v2_migrated", True)
        off = self.director(self.rcon(["P01"]), ("P01",), bram_contract_v2=False)
        await self.start(off)
        with patch("src.world_director.asyncio.sleep", new=AsyncMock()):
            self.assertTrue((await off._hire_builder("P01", "journeyman"))[0])
        on = self.director(self.rcon(["P01", "Bram"]), bram_contract_v2=True)
        await self.start(on)
        self.assertIn("p01", on.active_builders)


if __name__ == "__main__":
    unittest.main()
