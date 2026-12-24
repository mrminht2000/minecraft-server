"""Unit tests for Phase F (Bram MOVE audit command & safety invariants)."""

from __future__ import annotations

import unittest

from src.config import Settings
from src.rcon_client import is_readonly_command


class TestF1AuditAndDefaults(unittest.TestCase):
    def test_builder_audit_is_readonly_command(self) -> None:
        self.assertTrue(is_readonly_command("humanai builder audit Bram"))
        self.assertFalse(is_readonly_command("humanai builder start Bram P01 move journeyman none north"))

    def test_bram_move_enabled_defaults_false(self) -> None:
        self.assertFalse(Settings().bram_move_enabled)


if __name__ == "__main__":
    unittest.main()
