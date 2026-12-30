"""Regression tests for separate Rowan friendly roaming clock and away-from-Bell spawn spot retries."""

from __future__ import annotations

import logging
import math
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.world_director import BELL_SPAWN_RADIUS
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestPvpSpawnClockAndBellRetry(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        logging.disable(logging.NOTSET)

    async def _director(self, *, bell_reply: str = ""):
        replies = default_rcon_replies(players=["P01"])
        if bell_reply:
            replies["execute in minecraft:overworld positioned"] = bell_reply
        director, mem, rcon, _ = await make_director(Path(self._tmp.name), rcon=FakeRcon(replies=replies))
        director.online_players = {"P01"}
        director.player_positions["P01"] = (80.0, 64.0, 0.0, "minecraft:overworld")
        director.player_joined_at["p01"] = 1.0
        self.addAsyncCleanup(mem.close)
        return director, mem, rcon

    async def test_rowan_near_bell_does_not_consume_pvp_20m_clock(self) -> None:
        now = 10_000.0
        bell_near = "The nearest minecraft:meeting is at [0, ~, 0] (20 blocks away)"
        bell_far = "The nearest minecraft:meeting is at [0, ~, 0] (200 blocks away)"
        director, _mem, rcon = await self._director(bell_reply=bell_near)
        director.rcon.replies["humanai activity P01"] = (
            "ACTIVITY state=ACTIVE idle_sec=0 stationary_sec=0 in_combat=false hostile_near=false sanctuary=true bell=0,64,0"
        )
        spawned: list[str] = []

        async def fake_body(**kw):
            cfg = kw["cfg"]
            spawned.append(cfg["id"])
            # Mirror real _spawn_adaptive_fake_player clock marking inside fake_body?
            # Test the real spawn_roaming_near_player path instead.
            from tests.test_bell_loot_xp import _npc
            return _npc(cfg["id"], int(cfg.get("tier", 1)), bandit=bool(cfg.get("is_bandit", True)))

        director._spawn_adaptive_fake_player = fake_body
        director._query_daytime = AsyncMock(return_value=6000)

        # Near Bell: spawns Rowan (friendly), sets ONLY friendly clock, leaves PvP 20m clock untouched
        self.assertTrue(await director._maybe_spawn_roaming_npc(now))
        self.assertEqual(spawned, ["rowan"])
        self.assertIn("p01", director.friendly_roaming_spawn_times)
        self.assertGreater(director.friendly_roaming_spawn_times["p01"], 0.0)
        self.assertNotIn("p01", director.roaming_spawn_times)
        self.assertEqual(director._last_global_roaming_spawn_at, 0.0)

        # 60s later, player leaves Bell range: PvP NPC MUST spawn immediately!
        director.player_positions["P01"] = (220.0, 64.0, 0.0, "minecraft:overworld")
        director._bell_probe.clear()
        director.rcon.replies["execute in minecraft:overworld positioned"] = bell_far
        director.rcon.replies["humanai activity P01"] = (
            "ACTIVITY state=ACTIVE idle_sec=0 stationary_sec=0 in_combat=false hostile_near=false sanctuary=false bell=none"
        )
        self.assertTrue(await director._maybe_spawn_roaming_npc(now + 60.0))
        self.assertEqual(len(spawned), 2)
        self.assertTrue(director.roaming_cfgs[spawned[1]].get("is_bandit", True))
        self.assertEqual(director.roaming_spawn_times["p01"], now + 60.0)
        self.assertEqual(director._last_global_roaming_spawn_at, now + 60.0)

    async def test_pvp_slot_never_picks_rowan_and_friendly_clock_persists_and_prunes(self) -> None:
        now = 20_000.0
        bell_far = "The nearest minecraft:meeting is at [0, ~, 0] (200 blocks away)"
        director, mem, _rcon = await self._director(bell_reply=bell_far)
        director.online_players = {"P01", "OldOff"}
        director.player_positions["P01"] = (220.0, 64.0, 0.0, "minecraft:overworld")
        picked: list[str] = []

        async def fake_body(**kw):
            cfg = kw["cfg"]
            picked.append(cfg["id"])
            from tests.test_bell_loot_xp import _npc
            return _npc(cfg["id"], int(cfg.get("tier", 1)), bandit=bool(cfg.get("is_bandit", True)))

        director._spawn_adaptive_fake_player = fake_body
        director._query_daytime = AsyncMock(return_value=6000)

        for i in range(40):
            director.npc_last_spawned_at.clear()
            await director.spawn_roaming_near_player("P01", now=now + i * 3000.0, friendly_only=False)
        self.assertTrue(picked)
        self.assertNotIn("rowan", picked)

        # Persistence & 24h offline pruning for friendly_roaming clock
        director.friendly_roaming_spawn_times = {"p01": now, "oldoff": now - 90_000.0}
        director.player_last_seen_at = {"p01": now, "oldoff": now - 90_000.0}
        director._last_global_friendly_roaming_spawn_at = now
        director.online_players = {"P01"}
        await director._persist_spawn_clocks(now)

        director2, mem2, _, _ = await make_director(Path(self._tmp.name))
        self.addAsyncCleanup(mem2.close)
        director2.online_players = {"P01"}
        await director2._load_and_prune_spawn_clocks(now)
        self.assertEqual(director2.friendly_roaming_spawn_times.get("p01"), now)
        self.assertNotIn("oldoff", director2.friendly_roaming_spawn_times)
        self.assertEqual(director2._last_global_friendly_roaming_spawn_at, now)

    async def test_pvp_spawn_retries_away_from_bell_and_succeeds(self) -> None:
        director, _mem, rcon = await self._director()
        director.player_positions["P01"] = (80.0, 64.0, 0.0, "minecraft:overworld")
        director.rcon.replies["player "] = ""
        director.rcon.replies["humanai attach"] = "Attached"
        director.rcon.replies["data get entity"] = "Pos: [80.0d, 64.0d, 0.0d]"

        place_calls: list[dict] = []
        spots = [(49.0, 64.0, 0.0), (125.0, 64.0, 4.0)]

        async def fake_place(dim, px, py, pz, min_d, max_d, tag, attempts=6, preferred_angle=None, angle_spread=math.pi):
            place_calls.append({"preferred_angle": preferred_angle, "angle_spread": angle_spread, "attempts": attempts})
            return spots.pop(0) if spots else None

        async def fake_bell_dist(dim, x, y, z):
            director._last_bell_xz = (0.0, 0.0)
            return float(round(math.hypot(x - 0.0, z - 0.0)))

        director._place_on_safe_ground = fake_place
        director._nearest_bell_distance = fake_bell_dist
        director._cast_arrives = AsyncMock()
        director._promise_mercy = AsyncMock()
        from src.combat_harness import PlayerGearProfile
        gear = PlayerGearProfile(
            gear_tier=2, has_netherite=False, has_diamond=False, has_elytra=False,
            has_shield=True, has_bow=False, has_totem=False, max_prot=0, max_weapon_ench=0,
        )

        with patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=gear)):
            act = await director._spawn_adaptive_fake_player(
                player="P01",
                cfg=director.roaming_cfgs["garrett"],
                dim="minecraft:overworld",
                anchor=(80.0, 64.0, 0.0),
                min_d=45.0,
                max_d=80.0,
                gear=gear,
            )

        self.assertIsNotNone(act)
        self.assertGreater(len(place_calls), 1)
        # First retry must aim away from Bell (0,0) relative to player (80,0) -> angle ≈ 0.0
        retry_angle = place_calls[1]["preferred_angle"]
        self.assertIsNotNone(retry_angle)
        self.assertAlmostEqual(retry_angle, 0.0, delta=0.05)
        self.assertGreater(math.hypot(act.x, act.z), BELL_SPAWN_RADIUS)
        # Marker probe cleaned up
        self.assertTrue(any(c == "kill @e[tag=mc1_probe_garrett]" for c in rcon.log))

    async def test_pvp_spawn_skips_and_cleans_probe_when_all_retries_inside_bell(self) -> None:
        director, _mem, rcon = await self._director()
        place_count = 0

        async def fake_place(dim, px, py, pz, min_d, max_d, tag, attempts=6, preferred_angle=None, angle_spread=math.pi):
            nonlocal place_count
            place_count += 1
            return (30.0, 64.0, 0.0)

        async def fake_bell_dist(dim, x, y, z):
            director._last_bell_xz = (0.0, 0.0)
            return 30.0

        director._place_on_safe_ground = fake_place
        director._nearest_bell_distance = fake_bell_dist
        from src.combat_harness import PlayerGearProfile
        gear = PlayerGearProfile(
            gear_tier=2, has_netherite=False, has_diamond=False, has_elytra=False,
            has_shield=True, has_bow=False, has_totem=False, max_prot=0, max_weapon_ench=0,
        )

        act = await director._spawn_adaptive_fake_player(
            player="P01",
            cfg=director.roaming_cfgs["garrett"],
            dim="minecraft:overworld",
            anchor=(40.0, 64.0, 0.0),
            min_d=45.0,
            max_d=80.0,
            gear=gear,
        )

        self.assertIsNone(act)
        self.assertEqual(place_count, 5)  # 1 initial + 4 Bell-away retries
        self.assertTrue(any(c == "kill @e[tag=mc1_probe_garrett]" for c in rcon.log))


if __name__ == "__main__":
    unittest.main()
