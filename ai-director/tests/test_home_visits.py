"""Merchants of a base visit the base: near the bed, often with a Bell, never on the road. Wanderers and outlaws are not touched by that."""

from __future__ import annotations

import random
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.home_visits import HOME_MERCHANTS
from tests.fakes import FakeRcon, default_rcon_replies, make_director
from tests.test_c5_pvp_and_merchants import _foe


class TestHomeVisits(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.bed, self.bell = "[I; 10, 70, 10]", 20
        replies = default_rcon_replies(players=["P01"])
        replies["data get entity P01 respawn"] = lambda _c: (
            f'P01 has the following entity data: {{dimension: "minecraft:overworld", forced: 0b, pos: {self.bed}, yaw: 0.0f}}' if self.bed
            else "Found no elements matching respawn")
        replies["execute in minecraft:overworld positioned"] = lambda _c: f"The nearest minecraft:meeting is at [0, ~, 0] ({self.bell} blocks away)"
        self.d, self.mem, self.rc, _ = await make_director(Path(self._tmp.name), rcon=FakeRcon(replies=replies))
        self.d.online_players = {"P01"}
        self.d.first_player_seen_at = 1.0
        self.d._query_daytime = AsyncMock(return_value=6000)
        self.at(0.0)

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    def at(self, x: float) -> None:
        self.d.player_positions["P01"] = (x, 70.0, 0.0, "minecraft:overworld")

    async def visits(self, hours: float = 24.0) -> Counter:
        """Who comes in so many hours; every visitor leaves after five minutes."""
        random.seed(5)
        came: Counter = Counter()
        leaves: dict[str, float] = {}

        async def arrive(player, npc_id, permanent=False, *, now=None):
            self.d._mark_visit(player, npc_id, now)
            self.d.active_roles[npc_id] = object()  # type: ignore[assignment]
            leaves[npc_id] = now + 300
            came[npc_id] += 1
            return True

        with patch.object(self.d, "spawn_single_role_npc_near", side_effect=arrive):
            for t in range(10_000, int(10_000 + hours * 3600), 20):
                for n in [n for n, end in leaves.items() if t >= end]:
                    self.d.active_roles.pop(n, None)
                    leaves.pop(n)
                await self.d._maybe_spawn_natural_role_npc(float(t))
        return came

    async def count(self) -> tuple[int, int]:
        self.d._homes.clear()
        self.d.home_visit_times.clear()
        self.d.special_spawn_times.clear()
        self.d._last_global_special_spawn_at = 0.0
        came = await self.visits()
        home = sum(n for m, n in came.items() if m in HOME_MERCHANTS)
        return home, sum(came.values()) - home

    async def test_home_bell_and_road(self) -> None:
        bell_home, wander1 = await self.count()
        self.bell = 500
        plain_home, wander2 = await self.count()
        self.at(900.0)
        road, wander3 = await self.count()
        self.bed = ""
        no_bed, wander4 = await self.count()
        self.assertGreater(bell_home, 80)
        self.assertGreater(bell_home, 5 * plain_home)
        self.assertGreater(plain_home, 8)
        self.assertEqual(road, 0)
        self.assertGreater(no_bed, 8, "who has no bed yet still meets them now and then")
        for n in (wander1, wander2, wander3, wander4):
            self.assertTrue(22 <= n <= 26, (wander1, wander2, wander3, wander4))

    async def test_a_letter_or_a_bounty_brings_them_anywhere(self) -> None:
        self.at(900.0)
        self.d.priority_special_queue = ["orin"]
        with patch.object(self.d, "spawn_single_role_npc_near", new=AsyncMock(return_value=True)) as come:
            self.assertTrue(await self.d._maybe_spawn_natural_role_npc(10_000.0))
        self.assertEqual(come.await_args.args[1], "orin")

    async def test_two_guests_at_home_leave_room_for_a_wanderer(self) -> None:
        self.d.active_roles.update({"orin": object(), "freya": object()})  # type: ignore[dict-item]
        self.assertFalse(self.d._visitor_slot_free())
        self.assertTrue(self.d._wanderer_slot_free())
        self.d.active_roles["lyra"] = object()  # type: ignore[assignment]
        self.assertFalse(self.d._wanderer_slot_free())

    async def test_friends_and_merchants_take_no_outlaws_place(self) -> None:
        rowan = _foe("rowan", stance="friendly")
        rowan.is_bandit = False
        self.d.active_roaming = {"rowan": rowan, "riven": _foe("riven", stance="warning")}
        self.d.active_roles.update({n: object() for n in HOME_MERCHANTS})  # type: ignore[misc]
        self.assertTrue(self.d._can_spawn_roaming(1))
        self.d.active_roaming["garrett"] = _foe("garrett", stance="warning")
        self.assertFalse(self.d._can_spawn_roaming(1), "two outlaws at once are enough")


if __name__ == "__main__":
    unittest.main()
