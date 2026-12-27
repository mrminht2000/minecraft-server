"""Companions that grow with their owner, rest after a fall, stay as long as they are paid, and tell how things stand."""

from __future__ import annotations

import time
import unittest
from unittest.mock import AsyncMock, patch

from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from src.worker_chat import asks_companion_status, ends_companion_contract
from src.world_director import COMPANION_DAILY_XP, COMPANION_LEVEL_XP
from tests.test_contract_ledger import BLOCK, EMERALD, _Case

GEAR = patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=type("G", (), {"gear_tier": 3})()))


class TestStatusWords(unittest.TestCase):
    def test_questions_about_the_companion(self) -> None:
        for ask in ("@sera status", "how long left?", "how are you?", "@sera còn bao lâu", "máu còn nhiều không", "con bao lau",
                    "còn táo vàng không", "how many potions do you have?", "what level are you", "how much to extend 2 hours?",
                    "how long will you stay", "mau con nhieu khong"):
            self.assertTrue(asks_companion_status(ask), ask)
        for other in ("follow me", "đi theo tôi", "how long have you been a knight?", "guard this post", "@sera dismiss",
                      "where are we going?", "@sera extend 2 hours", "@sera what level should I mine diamonds at?",
                      "where can I find golden apples?", "how do I brew a healing potion?"):
            self.assertFalse(asks_companion_status(other), other)

    def test_a_kind_word_to_the_wounded_ends_no_contract(self) -> None:
        for text in ("@sera dismiss", "@sera end the contract", "@sera hủy hợp đồng", "@sera cancel", "@sera hủy đi", "@sera refund"):
            self.assertTrue(ends_companion_contract(text), text)
        for text in ("@sera nghỉ đi", "@sera go home and rest", "@sera tạm biệt", "@sera cancel my trial", "@sera don't dismiss"):
            self.assertFalse(ends_companion_contract(text), text)


class TestCompanionGrowth(_Case):
    def deeds(self, rc, bot: str = "Sera") -> dict[str, int]:
        box = {"n": 0}
        rc.replies[f"humanai companionv2 status {bot}"] = lambda _c: f"COMPANIONV2 bot={bot} level=1 deeds={box['n']}"
        return box

    async def minutes(self, d, n: int, start: float) -> None:
        for i in range(n):
            await d._tick_companion_contracts(start + 61.0 * i)

    async def test_deeds_and_service_raise_the_level_for_good(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",), companion_v2=True)
        box = self.deeds(rc)
        act = self.companion(d, "sera", "P01", 48)
        noon = (int(time.time()) // 86400) * 86400 + 43200.0
        box["n"] = 295
        await self.minutes(d, 5, noon)
        self.assertEqual(d.companion_bonds["p01:sera"]["xp"], 300)
        self.assertIn("humanai companionv2 level Sera 2", rc.log)
        self.assertTrue(any("level 2" in c and "tellraw P01" in c for c in rc.log))
        # The mod dresses it again, with the owner's own gear tier
        self.assertTrue(any(c.startswith("humanai companionv2 gear Sera veteran") for c in rc.log), rc.log)
        # Kept through dismissal and a director restart, but only for this owner and this companion
        await d._dismiss_companion(act)
        d2 = self.director(self.rcon(["P01"]), ("P01",), companion_v2=True)
        await self.start(d2)
        self.assertEqual([d2._companion_level(*k) for k in (("P01", "sera"), ("P02", "sera"), ("P01", "finn"))], [2, 1, 1])
        self.inv["P01"] = {EMERALD: 64}
        with GEAR:
            ok, _ = await d2._hire_companion("P01", "sera")
        self.assertTrue(ok)
        self.assertIn("humanai companionv2 level Sera 2", d2.rcon.log)

    async def test_a_day_teaches_only_so_much(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",), companion_v2=True)
        box = self.deeds(rc)
        self.companion(d, "sera", "P01", 48)
        midnight = (int(time.time()) // 86400) * 86400.0
        for farm in (10_000, 20_000):
            box["n"] = farm
            await self.minutes(d, 1, midnight + farm)
        self.assertEqual(d.companion_bonds["p01:sera"]["xp"], COMPANION_DAILY_XP)
        box["n"] = 30_000
        await self.minutes(d, 1, midnight + 86400.0 + 60.0)
        self.assertEqual(d.companion_bonds["p01:sera"]["xp"], 2 * COMPANION_DAILY_XP)

    async def test_a_restarted_director_does_not_count_old_deeds_twice(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",), companion_v2=True)
        self.deeds(rc)["n"] = 200
        self.companion(d, "sera", "P01", 48).companion_deeds = -1  # as after the soft reload
        await self.minutes(d, 1, time.time())
        self.assertEqual(d.companion_bonds["p01:sera"]["xp"], 1)

    async def test_an_old_jar_teaches_nothing_and_breaks_nothing(self) -> None:
        rc = self.rcon(["P01"])
        rc.replies["humanai companionv2 status Sera"] = "COMPANIONV2 bot=Sera owner=P01 role=SERA tier=VETERAN gear=3 mode=COMPANION_FOLLOW"
        d = self.director(rc, ("P01",), companion_v2=True)
        self.companion(d, "sera", "P01", 48)
        await self.minutes(d, 3, time.time())
        self.assertEqual(d.companion_bonds, {})

    async def test_v1_is_dressed_better_at_the_spawn(self) -> None:
        d = self.director(self.rcon(["P01"]), ("P01",), companion_v2=False)
        self.assertEqual(d._companion_spawn_gear("P01", "sera", 3).gear_tier, 3)
        d.companion_bonds["p01:sera"] = {"xp": COMPANION_LEVEL_XP[2], "day": 0, "today": 0}
        self.assertEqual(d._companion_spawn_gear("P01", "sera", 3).gear_tier, 4)
        self.assertEqual(d._companion_spawn_gear("P01", "sera", 5).gear_tier, 5)


class TestRestAndRenewal(_Case):
    async def test_a_fallen_companion_rests_and_returns_with_its_contract(self) -> None:
        rc = self.rcon(["P01"])
        d = self.director(rc, ("P01",), companion_v2=True)
        self.companion(d, "sera", "P01", 48).stance = "guard"
        await d.handle_log_event(LogEvent("npc_killed", "mob", "Sera|NONE"))
        await d._tick_companion_contracts(time.time() + 30.0)
        self.assertNotIn("sera", d.active_roaming)
        # Nobody hires a wounded blade, the owner no second one; a question does not end the contract
        with GEAR:
            for who, cid in (("P02", "sera"), ("P01", "finn")):
                ok, _ = await d._hire_companion(who, cid)
                self.assertFalse(ok)
        for text in ("@sera should I dismiss you?", "@sera khi nào nghỉ xong", "@sera status"):
            await d._handle_chat("P01", text)
        self.assertTrue(any("rejoins you in 10m" in c for c in rc.log), rc.log)
        # A restart in between changes nothing
        d2 = self.director(self.rcon(["P01"]), ("P01",), companion_v2=True)
        await self.start(d2)
        meta = d2.paused_companions["p01"]
        self.assertAlmostEqual(meta["remaining_sec"], 600.0, delta=5.0)
        meta["rest_until"] = time.time() - 1.0
        await d2._tick_companion_contracts(time.time() + 20.0)
        back = d2.active_roaming["sera"]
        self.assertEqual((back.companion_prepaid_emeralds, back.stance), (48, "follow"))
        self.assertAlmostEqual(back.companion_expires_at - time.time(), 600.0, delta=5.0)
        self.assertTrue(any("has rested" in c for c in d2.rcon.log))
        self.assertEqual(self.wealth("P01"), 0)

    async def test_an_unpaid_contract_sleeps_until_it_is_paid_in_both_versions(self) -> None:
        for v2 in (True, False):
            with self.subTest(v2=v2), GEAR:
                self.inv["P01"] = {EMERALD: 8, BLOCK: 8}
                rc = self.rcon(["P01"])
                d = self.director(rc, ("P01",), companion_v2=v2)
                act = self.companion(d, "sera", "P01", 0, left=-1.0)
                self.assertTrue(await d._tick_companion_v2_expiry(act, time.time()))
                self.assertTrue(any("paid time is over" in c for c in rc.log), rc.log)
                await d._tick_companion_contracts(time.time() + 20.0)
                self.assertNotIn("sera", d.active_roaming)
                self.assertEqual(self.wealth("P01"), 80)
                await d._handle_chat("P01", "@sera how much to extend 1 hour?")
                self.assertEqual(self.wealth("P01"), 80)
                await d._handle_chat("P01", "@sera extend 1 hour")
                self.assertEqual(self.wealth("P01"), 32)
                await d._tick_companion_contracts(time.time())
                back = d.active_roaming["sera"]
                back.companion_expires_at = time.time() - 1.0
                self.assertFalse(await d._tick_companion_v2_expiry(back, time.time()))
                self.assertEqual(back.companion_prepaid_emeralds, 32)
                self.assertGreater(back.companion_expires_at - time.time(), 1190.0)
                self.assertEqual(any(c.startswith("humanai companionv2 gear") for c in rc.log), v2)
                self.assertEqual("item replace entity Sera hotbar.2 with minecraft:golden_apple 3" in rc.log, not v2)
                await d._dismiss_companion(back)
                self.assertEqual(self.wealth("P01"), 64)

    async def test_an_unpaid_contract_makes_way_for_a_new_one(self) -> None:
        self.inv["P01"] = {EMERALD: 40}
        d = self.director(self.rcon(["P01"]), ("P01",), companion_v2=True)
        act = self.companion(d, "sera", "P01", 0, left=-1.0)
        await d._tick_companion_v2_expiry(act, time.time())
        with GEAR:
            ok, note = await d._hire_companion("P01", "sera")  # the same one, at once
        self.assertTrue(ok, note)
        self.assertEqual((d.paused_companions, self.wealth("P01")), ({}, 24))

    async def test_v1_chat_gives_no_free_time(self) -> None:
        d = self.director(self.rcon(["P01"]), ("P01",), companion_v2=False)
        act = self.companion(d, "sera", "P01", 0, left=30.0)
        d.brain.decide = AsyncMock(return_value=NpcDecision("Aye.", "friendly", "none", {}, 0, ""))  # type: ignore[method-assign]
        expires = act.companion_expires_at
        await d._talk_to_roaming_npc("P01", act, "lovely weather")
        self.assertEqual(act.companion_expires_at, expires)

    async def test_renewal_pays_only_the_named_companion(self) -> None:
        self.inv["P01"] = {EMERALD: 64}
        d = self.director(self.rcon(["P01"]), ("P01",), companion_v2=True)
        self.companion(d, "sera", "P01", 0)
        await d._handle_chat("P01", "@finn extend 1 hour")
        self.assertEqual(self.wealth("P01"), 64)


class TestStatusAnswer(_Case):
    async def test_status_in_words_from_afar_and_without_the_model(self) -> None:
        rc = self.rcon(["P01"])
        self.inv["Sera"] = {"minecraft:golden_apple": 3}
        rc.replies["attribute Sera minecraft:max_health get"] = "The value of attribute Max Health for entity Sera is 40.0"
        d = self.director(rc, ("P01",), companion_v2=True)
        act = self.companion(d, "sera", "P01", 48, left=600.0)
        act.dimension = "minecraft:the_nether"
        d.brain.decide = AsyncMock(side_effect=AssertionError("no model needed"))  # type: ignore[method-assign]
        await d._handle_chat("P01", "@sera status")
        said = next(c for c in rc.log if c.startswith("tellraw P01"))
        for part in ("Sera is hurt.", "apples left: 3", "Potions left: 0", "1h 10m", "48 Emeralds paid ahead", "16 for", "Level 1 of 5"):
            self.assertIn(part, said)
        rc.log.clear()
        await d._talk_to_roaming_npc("P01", act, "còn táo vàng không")  # untagged, close by
        self.assertTrue(any("apples left: 3" in c for c in rc.log))
        rc.log.clear()
        await d._handle_chat("P02", "@sera status")
        self.assertFalse(any("Emeralds paid ahead" in c for c in rc.log), "only the owner is told")


if __name__ == "__main__":
    unittest.main()
