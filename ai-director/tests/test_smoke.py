"""Smoke tests confirming the isolated unittest harness boots cleanly with zero network calls."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.fakes import FakeBrain, FakeRcon, make_director


class TestHarnessSmoke(unittest.IsolatedAsyncioTestCase):
    async def test_director_initializes_all_personas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, rcon, _ = await make_director(Path(td))
            try:
                self.assertEqual(director.god_cfg["id"], "god_aetherion")
                self.assertEqual(len(director.roaming_cfgs), 24)
                self.assertEqual(len(director.role_cfgs), 11)
                res = await rcon.command("list")
                self.assertIn("P01", res)
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
