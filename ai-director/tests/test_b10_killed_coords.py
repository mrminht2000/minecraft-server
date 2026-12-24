import pathlib
import tempfile
import unittest
from unittest.mock import patch

from src.log_watcher import LogEvent, MinecraftLogWatcher
from src.world_director import ActiveRoamingNpc
from tests.fakes import FakeRcon, default_rcon_replies, make_director


class TestB10KilledCoordsRegex(unittest.IsolatedAsyncioTestCase):
    async def test_log_watcher_accepts_both_old_and_new_killed_formats(self):
        events: list[LogEvent] = []

        async def on_ev(ev: LogEvent) -> None:
            events.append(ev)

        watcher = MinecraftLogWatcher(pathlib.Path("/tmp/nonexistent.log"), on_ev)
        await watcher._handle_line("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] KILLED Riven BY P01 MODE FULL")
        await watcher._handle_line(
            "[12:00:01] [Server thread/INFO]: [MC1-HUMAN-AI] KILLED Riven BY P01 MODE FULL AT 123.5 64.0 -88.2 DIM minecraft:the_nether"
        )
        await watcher._handle_line("[12:00:02] [Server thread/INFO]: [MC1-HUMAN-AI] KILLED Riven BY P01")

        self.assertEqual(len(events), 3)
        self.assertEqual(events[0].text, "Riven|FULL")
        self.assertEqual(events[1].text, "Riven|FULL|123.5|64.0|-88.2|minecraft:the_nether")
        self.assertEqual(events[2].text, "Riven|FULL")

    async def test_loot_drops_at_exact_killed_coords_and_dim(self):
        rcon = FakeRcon()
        with tempfile.TemporaryDirectory() as tmp:
            director, _rcon, _brain, _mem = await make_director(pathlib.Path(tmp), rcon=rcon)
            try:
                cfg = director.roaming_cfgs["riven"]
                active = ActiveRoamingNpc(
                    npc_id="riven",
                    display_name=cfg["display_name"],
                    tag="mc1_roam_riven",
                    mc_name="Riven",
                    is_fake_player=True,
                    is_bandit=True,
                    tier=2,
                    dimension="minecraft:overworld",
                    stance="hostile",
                    x=0.0,
                    y=70.0,
                    z=0.0,
                    spawned_at=0.0,
                    last_interaction=0.0,
                )
                director.active_roaming["riven"] = active
                ev = LogEvent("npc_killed", "P01", "Riven|FULL|312.5|82.0|-44.5|minecraft:the_nether")
                with patch(
                    "src.world_director.roll_loot_drops",
                    return_value=[("minecraft:iron_ingot", 2, "2x Iron Ingot")],
                ):
                    await director.handle_log_event(ev)

                summons = [c for c in rcon.log if "summon minecraft:item" in c]
                self.assertTrue(summons, f"Expected loot summon commands, got: {rcon.log}")
                self.assertTrue(
                    all("execute in minecraft:the_nether run summon minecraft:item 312.50 82.60 -44.50" in c for c in summons),
                    f"Loot did not drop at exact KILLED coordinates: {summons}",
                )
            finally:
                await director.memory.close()

    async def test_cleanse_curse_charges_on_success_and_refunds_on_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            inv = {"P01": {"minecraft:emerald": 20}}
            replies = default_rcon_replies(inventories=inv)
            replies["humanai cleanse P01"] = "CLEANSED 1"
            rcon = FakeRcon(replies=replies)
            director, _rcon, _brain, _mem = await make_director(pathlib.Path(tmp), rcon=rcon)
            try:
                ok, _ = await director._cleanse_curse("P01")
                self.assertTrue(ok)
                self.assertEqual(inv["P01"]["minecraft:emerald"], 12)

                rcon.replies["humanai cleanse P01"] = "ERR no_curse"
                ok2, _ = await director._cleanse_curse("P01")
                self.assertFalse(ok2)
                self.assertEqual(inv["P01"]["minecraft:emerald"], 12)
            finally:
                await director.memory.close()


if __name__ == "__main__":
    unittest.main()
