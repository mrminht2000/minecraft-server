"""A11 tests: SQLite VACUUM INTO backup integrity, 3 new indexes, daily retention pruning preserving pinned, conditional FTS."""

from __future__ import annotations

import contextlib
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from src.memory_store import MemoryStore


class TestA11DatabaseHygiene(unittest.IsolatedAsyncioTestCase):
    async def test_backup_to_produces_valid_sqlite_snapshot_matching_reputation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mem = MemoryStore(root / "live.db")
            await mem.init()
            try:
                await mem.adjust_reputation("P01", 25)
                await mem.adjust_reputation("P02", 10)
                snap_path = await mem.backup_to(root / "backup")
                self.assertTrue(snap_path.exists())
                with contextlib.closing(sqlite3.connect(str(snap_path))) as conn:
                    rows = conn.execute("SELECT player, score FROM reputation ORDER BY player").fetchall()
                self.assertEqual(rows, [("p01", 25), ("p02", 10)])

                # Verify all 3 new indexes exist
                with contextlib.closing(sqlite3.connect(str(snap_path))) as conn:
                    idxs = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()}
                self.assertIn("idx_mem_player_imp", idxs)
                self.assertIn("idx_events_type_actor", idxs)
                self.assertIn("idx_bounties_player_claimed", idxs)
            finally:
                await mem.close()

    async def test_prune_old_records_deletes_expired_but_keeps_pinned_and_recent(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mem = MemoryStore(Path(td) / "live.db")
            await mem.init()
            try:
                now = time.time()
                old_95d = now - 95 * 86400
                old_65d = now - 65 * 86400
                old_10d = now - 10 * 86400

                assert mem._db is not None
                await mem._db.execute(
                    "INSERT INTO world_events(event_type, actor, summary, created_at) VALUES (?, ?, ?, ?)",
                    ("old_ev", "p01", "ancient", old_95d),
                )
                await mem._db.execute(
                    "INSERT INTO world_events(event_type, actor, summary, created_at) VALUES (?, ?, ?, ?)",
                    ("new_ev", "p01", "recent", now - 3600),
                )
                await mem._db.execute(
                    "INSERT INTO kv_state(key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("daily_mythic:eldrin:2026-01-01", "{}", old_10d),
                )
                await mem._db.execute(
                    "INSERT INTO kv_state(key, value_json, updated_at) VALUES (?, ?, ?)",
                    ("world_era", '"diamond"', old_95d),
                )
                await mem._db.execute(
                    "INSERT INTO memories(npc_id, player, note, importance, pinned, search_text, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("cedric", "p01", "trivial old", 3, 0, "trivial old", old_65d),
                )
                await mem._db.execute(
                    "INSERT INTO memories(npc_id, player, note, importance, pinned, search_text, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("cedric", "p01", "pinned oath", 3, 1, "pinned oath", old_65d),
                )
                await mem._db.commit()

                counts = await mem.prune_old_records(now)
                self.assertEqual(counts["world_events"], 1)
                self.assertEqual(counts["kv_state"], 1)
                self.assertEqual(counts["memories"], 1)

                # Verify pinned memory & non-ephemeral KV survived intact!
                async with mem._db.execute("SELECT note FROM memories") as cur:
                    notes = [r["note"] for r in await cur.fetchall()]
                self.assertEqual(notes, ["pinned oath"])
                self.assertEqual(await mem.get_kv("world_era"), "diamond")
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
