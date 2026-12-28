"""A short run of the simulation of new players; the whole one is `python -m tests.novice_sim 200 10`."""

import asyncio
import unittest

from tests.novice_sim import run


class TestNewPlayers(unittest.TestCase):
    def test_nobody_meets_a_locked_group_or_loses_without_end(self) -> None:
        for life in asyncio.run(run(range(6), 6.0)):
            self.assertEqual(life.wrong, [])
            self.assertLessEqual(life.worst_hour(), 3)
            self.assertGreater(len(life.fights), 3)


if __name__ == "__main__":
    unittest.main()
