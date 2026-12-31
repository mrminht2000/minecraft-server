import pathlib
import tempfile
import time
import unittest

from tests.fakes import FakeRcon, make_director


class TestB8SnapshotPerformance(unittest.IsolatedAsyncioTestCase):
    async def test_15_players_zero_npcs_uses_at_most_5_rcon_cmds_per_tick(self):
        players = [f"P{i:02d}" for i in range(1, 16)]
        entries = [
            f"P:{p},{i * 10}.5,70.0,{i * 5}.5,minecraft:overworld,ACTIVE,0"
            for i, p in enumerate(players, 1)
        ]
        snap_reply = "SNAPSHOT page=1/1 | " + " | ".join(entries)
        rcon = FakeRcon(
            replies={
                "humanai snapshot 1": snap_reply,
                "gamerule ": "Gamerule players_sleeping_percentage is now set to: 100",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            director, _rcon, _brain, _mem = await make_director(
                pathlib.Path(tmp), rcon=rcon, settings_overrides={"sync_sleep_percentage": True})
            try:
                rcon.log.clear()
                used = await director.refresh_world_snapshot()
                self.assertTrue(used)
                self.assertEqual(len(director.online_players), 15)
                self.assertEqual(len(director.player_positions), 15)

                await director._sync_real_player_sleep_percentage()
                now = time.time()
                for p in players:
                    prot, _ = await director._is_player_protected_from_pvp_spawn(p, now)
                    self.assertFalse(prot)

                # Steady-state 3s tick: ONLY 1 RCON command (`humanai snapshot 1`) for all 15 players!
                rcon.log.clear()
                await director.refresh_world_snapshot()
                await director._sync_real_player_sleep_percentage()
                for p in players:
                    await director._is_player_protected_from_pvp_spawn(p, now)

                self.assertLessEqual(
                    len(rcon.log),
                    5,
                    f"Expected <= 5 RCON commands per 3s tick for 15 players, got {len(rcon.log)}: {rcon.log}",
                )
                self.assertEqual(len(rcon.log), 1)
            finally:
                await director.memory.close()

    async def test_fallback_when_old_jar_lacks_snapshot(self):
        rcon = FakeRcon(
            replies={
                "humanai snapshot 1": "Unknown or incomplete command",
                "list": "There are 3 of a max of 40 players online: [AFK] P01, P02, ✦ [God] Aetherion",
                "data get entity P01 Pos": "P01 has the following entity data: [1.0d, 70.0d, 2.0d]",
                "data get entity P01 Dimension": 'P01 has the following entity data: "minecraft:overworld"',
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            director, _rcon, _brain, _mem = await make_director(pathlib.Path(tmp), rcon=rcon)
            try:
                used = await director.refresh_world_snapshot()
                self.assertFalse(used)
                self.assertFalse(director._snapshot_supported)
                await director.refresh_online_players()
                self.assertEqual(director.online_players, {"P01", "P02"}, "a prefix is not part of the name, and NPCs are no players")
                pos = await director.get_player_pos("P01")
                self.assertIsNotNone(pos)
                self.assertEqual(pos[3], "minecraft:overworld")
            finally:
                await director.memory.close()

    async def test_god_live_world_snapshot_with_15_players_reuses_snapshot(self):
        players = [f"P{i:02d}" for i in range(1, 16)]
        entries = [
            f"P:{p},{i * 10}.5,70.0,{i * 5}.5,minecraft:overworld,ACTIVE,0"
            for i, p in enumerate(players, 1)
        ]
        snap_reply = "SNAPSHOT page=1/1 | " + " | ".join(entries)
        rcon = FakeRcon(
            replies={
                "humanai snapshot 1": snap_reply,
                "time query day": "The time is 5",
                "time query gametime": "The time is 6000",
                "data get entity P01 Health": "P01 has the following entity data: 20.0f",
                "data get entity P01 foodLevel": "P01 has the following entity data: 20",
                "data get entity P01 XpLevel": "P01 has the following entity data: 10",
                "data get entity P01 SelectedItem.id": 'P01 has the following entity data: "minecraft:iron_sword"',
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            director, _rcon, _brain, _mem = await make_director(pathlib.Path(tmp), rcon=rcon)
            try:
                rcon.log.clear()
                text, snap = await director._build_live_world_snapshot("P01", include_god_cds=True)
                self.assertIn("OtherPlayers=", text)
                self.assertEqual(len(snap["other_players"]), 14)
                other_pos_cmds = [c for c in rcon.log if c.startswith("data get entity P02")]
                self.assertEqual(other_pos_cmds, [], f"Should NOT query other players via data get: {rcon.log}")
                self.assertLessEqual(len(rcon.log), 10, f"Expected <= 10 RCON cmds for God snapshot, got {len(rcon.log)}: {rcon.log}")
            finally:
                await director.memory.close()


if __name__ == "__main__":
    unittest.main()
