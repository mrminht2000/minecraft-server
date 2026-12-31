"""NPC bots must never raise the number of players who have to sleep."""

from __future__ import annotations

import logging
import math
import re
import tempfile
import unittest
from pathlib import Path

from tests.fakes import FakeRcon, make_director


class TestSleepCount(unittest.IsolatedAsyncioTestCase):
    async def _sleepers_needed(self, players: int, bots: list[str], bot_dim: str = "minecraft:overworld") -> int:
        entries = [f"P:P{i:02d},1.0,70.0,1.0,minecraft:overworld,ACTIVE,0" for i in range(players)]
        entries += [f"B:{b},5.0,70.0,5.0,{bot_dim}" for b in bots]
        rcon = FakeRcon(replies={"humanai snapshot 1": "SNAPSHOT page=1/1 mspt=5.00 | " + " | ".join(entries)})
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            director, mem, _, _ = await make_director(Path(tmp), rcon=rcon, settings_overrides={"sync_sleep_percentage": True})
            try:
                await director.refresh_world_snapshot()
                await director._sync_real_player_sleep_percentage()
            finally:
                await mem.close()
        sent = [c for c in rcon.log if c.startswith("gamerule players_sleeping_percentage")]
        pct = int(re.search(r"(\d+)$", sent[-1]).group(1))
        in_overworld = players + (len(bots) if bot_dim == "minecraft:overworld" else 0)
        return max(1, math.ceil(in_overworld * pct / 100))  # vanilla rule

    async def test_only_real_players_have_to_sleep(self) -> None:
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        workers = ["dorin", "Mira", "Tomas", "Odette", "Kestrel", "Bram"]
        everyone = [*workers, "Barnaby", "Orin", "Riven", "Vexia", "Aetherion"]
        for players in (1, 2, 3, 5, 15):
            for bots in ([], ["dorin"], workers, everyone):
                with self.subTest(players=players, bots=len(bots)):
                    self.assertEqual(await self._sleepers_needed(players, bots), players)

    async def test_bots_in_other_dimensions_do_not_matter(self) -> None:
        self.assertEqual(await self._sleepers_needed(2, ["Kestrel"], "minecraft:the_nether"), 2)


if __name__ == "__main__":
    unittest.main()
