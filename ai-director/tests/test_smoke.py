"""Smoke tests confirming the isolated unittest harness boots cleanly with zero network calls."""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

import yaml

from tests.fakes import PERSONAS_DIR, make_director


class TestHarnessSmoke(unittest.IsolatedAsyncioTestCase):
    async def test_director_initializes_all_personas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, rcon, _ = await make_director(Path(td))
            try:
                self.assertEqual(director.god_cfg["id"], "god_aetherion")
                self.assertEqual(len(director.roaming_cfgs), 29)
                self.assertEqual(len(director.role_cfgs), 11)
                res = await rcon.command("list")
                self.assertIn("P01", res)
            finally:
                await mem.close()


class TestEnglishOnly(unittest.TestCase):
    def test_no_persona_text_is_vietnamese(self) -> None:
        """NPCs understand Vietnamese but always answer in English; only trigger words and prompt examples may be Vietnamese."""
        letters = re.compile("[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.IGNORECASE)

        def spoken(node: object, key: str = "") -> list[str]:
            if key in {"triggers", "summon_triggers", "system_prompt"}:
                return []
            if isinstance(node, dict):
                return [t for k, v in node.items() for t in spoken(v, str(k))]
            if isinstance(node, list):
                return [t for v in node for t in spoken(v, key)]
            return [node] if isinstance(node, str) else []

        for path in sorted(PERSONAS_DIR.glob("*.yaml")):
            bad = [t for t in spoken(yaml.safe_load(path.read_text(encoding="utf-8"))) if letters.search(t)]
            self.assertEqual(bad, [], path.name)


if __name__ == "__main__":
    unittest.main()
