"""An outlaw meets the player he comes for: ahead of a walker, up to him, and soon again when they miss each other."""

from __future__ import annotations

import math
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from tests.fakes import FakeRcon, default_rcon_replies, make_director
from tests.test_c5_pvp_and_merchants import _foe


class TestArrivals(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        replies = default_rcon_replies(players=["P01"])
        replies["humanai quarry "] = lambda c: "QUARRY " + " ".join(c.split()[2:])
        self.d, self.mem, self.rc, _ = await make_director(Path(self._tmp.name), rcon=FakeRcon(replies=replies))
        self.d.online_players = {"P01"}
        self.d.player_joined_at["p01"] = 1.0
        self.now = time.time()
        self.stand(0.0, 0.0)

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    def stand(self, x: float, z: float) -> None:
        self.d.player_positions["P01"] = (x, 70.0, z, "minecraft:overworld")

    def walk(self, speed: float, secs: int = 12) -> None:
        self.d._strides.clear()
        for i in range(secs // 2 + 1):
            self.stand(i * 2 * speed, 0.0)
            self.d._note_strides(self.now + 2 * i)

    async def test_direction_of_a_walker(self) -> None:
        self.assertIsNone(self.d._way_ahead("P01"))
        self.walk(5.0)
        angle, dx, dz = self.d._way_ahead("P01")
        self.assertAlmostEqual(angle, 0.0, places=3)
        self.assertTrue(20 < dx <= 25 and abs(dz) < 0.01, (dx, dz))
        self.assertFalse(self.d._is_too_fast("P01"))
        self.walk(25.0)
        self.assertTrue(self.d._is_too_fast("P01"), "gliding")
        self.stand(9000.0, 0.0)
        self.d._note_strides(self.now + 14)
        self.assertLess(self.d._stride("P01")[0], 30.0, "a teleport is no direction")

    async def test_he_appears_ahead(self) -> None:
        self.walk(5.0)
        seen: list[dict] = []

        async def ground(*a, **kw):
            seen.append(kw)
            return None

        with patch.object(self.d, "_place_on_safe_ground", new=ground):
            await self.d.spawn_roaming_near_player("P01", forced_id="garrett")
        self.assertEqual((seen[0].get("preferred_angle"), seen[0].get("angle_spread")), (0.0, 0.7))
        self.assertIsNone(seen[1].get("preferred_angle"), "when there is no ground ahead: anywhere")

    async def test_nobody_comes_for_a_glider_and_that_costs_no_time(self) -> None:
        self.walk(25.0)
        self.d.friendly_roaming_spawn_times["p01"] = self.d._last_global_friendly_roaming_spawn_at = self.now
        with patch.object(self.d, "spawn_roaming_near_player", new=AsyncMock(return_value=True)) as spawn:
            await self.d._maybe_spawn_roaming_npc(self.now + 20)
        spawn.assert_not_called()
        self.assertEqual(self.d.roaming_retry_after, {})

    def outlaw(self, x: float) -> object:
        foe = _foe("garrett", stance="warning", x=x)
        foe.spawned_at, foe.came_for, foe.follows = self.now, "P01", True
        self.d.active_roaming = {"garrett": foe}
        self.d.roaming_spawn_times["p01"] = self.d.npc_last_spawned_at["garrett"] = self.now
        return foe

    async def test_missed_each_other(self) -> None:
        self.d._despawn_roaming = AsyncMock()
        foe = self.outlaw(300.0)
        self.assertFalse(await self.d._missed_each_other(foe, self.now + 1))
        self.assertTrue(await self.d._missed_each_other(foe, self.now + 17))
        self.assertEqual(self.d.active_roaming, {})
        self.assertNotIn("garrett", self.d.npc_last_spawned_at)
        due = await self.d._list_due_roaming_groups(self.now + 60, ["P01"])
        self.assertEqual(due, [], "a minute of peace")
        self.assertTrue(await self.d._list_due_roaming_groups(self.now + 80, ["P01"]), "then the next one")
        for _ in range(3):
            foe = self.outlaw(300.0)
            await self.d._missed_each_other(foe, self.now + 1)
            await self.d._missed_each_other(foe, self.now + 17)
        foe = self.outlaw(300.0)
        await self.d._missed_each_other(foe, self.now + 1)
        self.assertTrue(await self.d._missed_each_other(foe, self.now + 17))
        self.assertEqual(await self.d._list_due_roaming_groups(self.now + 400, ["P01"]), [], "five in a row: the full wait")

    async def test_whoever_met_him_is_no_miss(self) -> None:
        foe = self.outlaw(300.0)
        foe.warned_players.add("P01")
        self.assertFalse(await self.d._missed_each_other(foe, self.now + 500))
        foe = self.outlaw(40.0)
        self.assertFalse(await self.d._missed_each_other(foe, self.now + 60), "still on his way")
        foe.stance = "hostile"
        self.assertFalse(await self.d._missed_each_other(foe, self.now + 500))

    async def test_stops_following_after_his_word(self) -> None:
        foe = self.outlaw(18.0)
        foe.warned_at["P01"] = self.now
        await self.d._stops_following(foe, "P01", 18.0, self.now + 2)
        self.assertTrue(foe.follows)
        await self.d._stops_following(foe, "P01", 9.0, self.now + 4)
        self.assertFalse(foe.follows)
        self.assertEqual(self.rc.log[-1], "humanai quarry Garrett none")

    async def test_ten_paces(self) -> None:
        for dist, waited, want in ((3.0, 11.0, True), (3.0, 5.0, False), (9.0, 11.0, False), (9.0, 21.0, True), (11.0, 300.0, False)):
            self.assertEqual(await self.d._stands_too_close("P01", dist, waited, 10.0, 4.0), want, (dist, waited))
        self.d.post_death_grace_until["p01"] = time.time() + 500
        self.assertFalse(await self.d._stands_too_close("P01", 3.0, 60.0, 10.0, 4.0), "who just died is left alone")

    async def test_a_boss_call_costs_five_minutes(self) -> None:
        self.d._mark_roaming_spawn_clock("P01", self.now)
        self.d._shorten_wait("P01", self.now, 300.0)
        self.assertEqual(await self.d._list_due_roaming_groups(self.now + 200, ["P01"]), [])
        self.assertTrue(await self.d._list_due_roaming_groups(self.now + 310, ["P01"]))

    async def test_report(self) -> None:
        self.d.roaming_spawn_times["p01"] = time.time() - 600
        text = await self.d._outlaw_report("P01")
        self.assertIn("in 10m", text)
        self.outlaw(30.0)
        self.assertIn("(30 blocks)", await self.d._outlaw_report("P01"))
        self.d.player_positions["P01"] = (0.0, 20.0, 0.0, "minecraft:overworld")
        self.assertIn("below height 52", await self.d._outlaw_report("P01"))
        self.assertTrue(math.isfinite(self.d._stride("P01")[0]))


if __name__ == "__main__":
    unittest.main()
