"""Async SQLite store for NPC conversations, long-term memory, reputation, bounties & world chronicle."""

from __future__ import annotations

import asyncio
import functools
import json
import math
import os
import random
import re
import secrets
import time
import unicodedata
from pathlib import Path
from typing import Any

import aiosqlite

from .rcon_client import PLAYER_NAME

FTS_TOKEN_RE = re.compile(r"[a-z0-9_]{2,28}")
FTS_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "you", "your", "have",
    "are", "was", "were", "can", "will", "not", "but", "what", "who", "how",
    "hey", "hello", "please", "thanks", "god", "aetherion", "cua", "cho", "voi",
    "nay", "kia", "mot", "nhung", "cac", "khong", "duoc", "nhu", "khi", "thi",
}


NEMESIS_WEAKNESS_LABELS: dict[str, str] = {
    "fire": "Pyrophobia (+50% Fire/Lava dmg)",
    "ranged": "Arrow-Bane (+45% Bow/Crossbow dmg)",
    "water": "Hydrophobia (+40% dmg in Water/Rain)",
    "crit": "Brittle Guard (+35% Jump-Crit/Axe dmg)",
    "daylight": "Sun-Cursed (+35% dmg under Open Sky)",
}


@functools.lru_cache(maxsize=8192)  # the same few hundred trigger words, for every line of chat
def normalize_fts_text(text: str) -> str:
    """Normalize Vietnamese & English text (NFD accent strip + đ->d) for bilingual FTS5 recall."""
    if not text:
        return ""
    nfd = unicodedata.normalize("NFD", text.lower())
    stripped = "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d")


def _atomic_write(fn):
    """Serialize read-modify-write SQLite mutations per MemoryStore instance (non-reentrant)."""

    @functools.wraps(fn)
    async def wrapper(self: "MemoryStore", *args: Any, **kwargs: Any) -> Any:
        async with self._write_lock:
            return await fn(self, *args, **kwargs)

    return wrapper


async def await_owned_write(coro):
    """Drain a bounded SQLite operation before propagating cancellation; never detach it."""
    task = asyncio.create_task(coro)
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    result = task.result()
    if cancelled:
        raise asyncio.CancelledError
    return result


class MemoryStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._db: aiosqlite.Connection | None = None
        self._write_lock = asyncio.Lock()

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._db = await aiosqlite.connect(str(self.db_path))
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(
            """
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;

            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                npc_id TEXT NOT NULL,
                player TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_conv_npc_player
                ON conversations(npc_id, player, id DESC);

            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                npc_id TEXT NOT NULL,
                player TEXT,
                note TEXT NOT NULL,
                importance INTEGER NOT NULL DEFAULT 5,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_mem_npc ON memories(npc_id, id DESC);
            CREATE INDEX IF NOT EXISTS idx_mem_player_imp ON memories(player, importance);

            CREATE TABLE IF NOT EXISTS reputation (
                player TEXT NOT NULL,
                faction TEXT NOT NULL,
                score INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL,
                PRIMARY KEY (player, faction)
            );

            CREATE TABLE IF NOT EXISTS world_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                actor TEXT,
                summary TEXT NOT NULL,
                meta_json TEXT,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_events_time ON world_events(id DESC);
            CREATE INDEX IF NOT EXISTS idx_events_type_actor ON world_events(event_type, actor);

            CREATE TABLE IF NOT EXISTS bounties (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player TEXT NOT NULL,
                bandit_id TEXT NOT NULL,
                bandit_name TEXT NOT NULL,
                tier INTEGER NOT NULL,
                claimed INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_bounties_player_claimed ON bounties(player, claimed);

            CREATE TABLE IF NOT EXISTS cooldowns (
                key TEXT PRIMARY KEY,
                expires_at REAL NOT NULL,
                count_today INTEGER NOT NULL DEFAULT 0,
                day_key TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS kv_state (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS npc_tactics (
                npc_id TEXT NOT NULL,
                player TEXT NOT NULL,
                adaptation_level INTEGER NOT NULL DEFAULT 0,
                wins INTEGER NOT NULL DEFAULT 0,
                losses INTEGER NOT NULL DEFAULT 0,
                best_fitness REAL NOT NULL DEFAULT 0.0,
                last_fitness REAL NOT NULL DEFAULT 0.0,
                policy_json TEXT NOT NULL,
                prev_policy_json TEXT,
                lesson_note TEXT NOT NULL DEFAULT '',
                custom_taunt TEXT NOT NULL DEFAULT '',
                updated_at REAL NOT NULL,
                PRIMARY KEY (npc_id, player)
            );

            CREATE TABLE IF NOT EXISTS nemesis_records (
                npc_id TEXT NOT NULL,
                player TEXT NOT NULL,
                rank INTEGER NOT NULL DEFAULT 1,
                kills_on_player INTEGER NOT NULL DEFAULT 1,
                title_suffix TEXT NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                updated_at REAL NOT NULL,
                PRIMARY KEY (npc_id, player)
            );

            CREATE TABLE IF NOT EXISTS reflection_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                npc_id TEXT NOT NULL,
                npc_name TEXT NOT NULL,
                player TEXT NOT NULL,
                match_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                attempts INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS ascension_records (
                player TEXT PRIMARY KEY,
                highest_tier INTEGER NOT NULL DEFAULT 0,
                total_clears INTEGER NOT NULL DEFAULT 0,
                last_clear_at REAL NOT NULL DEFAULT 0.0
            );

            CREATE TABLE IF NOT EXISTS match_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                npc_id TEXT NOT NULL,
                player TEXT NOT NULL,
                won INTEGER NOT NULL,
                fitness REAL NOT NULL,
                report_json TEXT NOT NULL,
                policy_json TEXT NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_match_hist_npc_player
                ON match_history(npc_id, player, id DESC);

            CREATE TABLE IF NOT EXISTS pvp_ranks (
                player TEXT PRIMARY KEY,
                level INTEGER NOT NULL,
                progress REAL NOT NULL,
                beaten TEXT NOT NULL,
                recent TEXT NOT NULL,
                peace_until REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS pvp_mercy (
                npc_id TEXT NOT NULL,
                player TEXT NOT NULL,
                spared_at REAL NOT NULL DEFAULT 0.0,
                never_until REAL NOT NULL DEFAULT 0.0,
                PRIMARY KEY(npc_id, player)
            );

            CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                note,
                npc_id UNINDEXED,
                player UNINDEXED,
                content='memories',
                content_rowid='id',
                tokenize='unicode61'
            );

            CREATE TABLE IF NOT EXISTS npc_relationships (
                npc_id TEXT NOT NULL,
                player TEXT NOT NULL,
                interactions INTEGER NOT NULL DEFAULT 0,
                mood TEXT NOT NULL DEFAULT 'neutral',
                impression_summary TEXT NOT NULL DEFAULT '',
                trust_score INTEGER NOT NULL DEFAULT 0,
                known_facts_json TEXT NOT NULL DEFAULT '[]',
                last_consolidated_at INTEGER NOT NULL DEFAULT 0,
                last_seen_at REAL NOT NULL DEFAULT 0.0,
                PRIMARY KEY (npc_id, player)
            );

            CREATE TABLE IF NOT EXISTS pvp_tricks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player TEXT NOT NULL,
                trick TEXT NOT NULL,
                npc_id TEXT NOT NULL,
                faction TEXT NOT NULL DEFAULT '',
                won INTEGER NOT NULL DEFAULT 0,
                used_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_pvp_tricks_player ON pvp_tricks(player, used_at);

            CREATE TABLE IF NOT EXISTS match_draws (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                npc_id TEXT NOT NULL,
                player TEXT NOT NULL,
                reason TEXT NOT NULL,
                report_json TEXT NOT NULL,
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS faction_intel (
                faction TEXT NOT NULL,
                player TEXT NOT NULL,
                shared_policy_json TEXT NOT NULL DEFAULT '{}',
                shared_lessons_json TEXT NOT NULL DEFAULT '[]',
                last_source_npc TEXT NOT NULL DEFAULT '',
                defeats_count INTEGER NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL,
                PRIMARY KEY (faction, player)
            );

            CREATE TABLE IF NOT EXISTS active_quests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player TEXT NOT NULL,
                npc_id TEXT NOT NULL,
                npc_name TEXT NOT NULL,
                quest_type TEXT NOT NULL,
                target TEXT NOT NULL,
                required_count INTEGER NOT NULL DEFAULT 1,
                progress INTEGER NOT NULL DEFAULT 0,
                reward_emeralds INTEGER NOT NULL DEFAULT 6,
                summary TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL DEFAULT 0.0
            );
            CREATE INDEX IF NOT EXISTS idx_quests_player_status
                ON active_quests(player, status);

            CREATE TABLE IF NOT EXISTS player_dossiers (
                player TEXT PRIMARY KEY,
                summary TEXT NOT NULL DEFAULT '',
                playstyle_tags_json TEXT NOT NULL DEFAULT '[]',
                updated_at REAL NOT NULL DEFAULT 0.0
            );

            -- quest_id set: a turn-in is still taking `item` from the player. NULL: `item` is owed to the player.
            CREATE TABLE IF NOT EXISTS owed_items (
                token TEXT PRIMARY KEY,
                player TEXT NOT NULL,
                item TEXT NOT NULL,
                count INTEGER NOT NULL,
                quest_id INTEGER,
                created_at REAL NOT NULL
            );
            """
        )
        # Safe migrations for live production DBs upgrading from v2 -> v3
        migrations = [
            "ALTER TABLE reflection_queue ADD COLUMN job_type TEXT NOT NULL DEFAULT 'combat'",
            "ALTER TABLE memories ADD COLUMN category TEXT NOT NULL DEFAULT 'episodic'",
            "ALTER TABLE memories ADD COLUMN tags TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE memories ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE memories ADD COLUMN search_text TEXT NOT NULL DEFAULT ''",
            "ALTER TABLE npc_relationships ADD COLUMN trust_score INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE active_quests ADD COLUMN expires_at REAL NOT NULL DEFAULT 0.0",
            "ALTER TABLE npc_relationships ADD COLUMN known_facts_json TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE npc_relationships ADD COLUMN grudge_score INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE npc_relationships ADD COLUMN grudge_reasons_json TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE nemesis_records ADD COLUMN weakness TEXT NOT NULL DEFAULT ''",
        ]
        for stmt in migrations:
            try:
                await self._db.execute(stmt)
            except Exception:  # noqa: BLE001
                pass

        # Backfill bilingual normalized search_text for any legacy memories & upgrade FTS5 table
        async with self._db.execute(
            "SELECT id, note, tags FROM memories WHERE search_text = '' OR search_text IS NULL"
        ) as cur:
            legacy_rows = await cur.fetchall()
        for r in legacy_rows:
            st = normalize_fts_text(f"{r['note']} {r['tags'] or ''}")
            await self._db.execute("UPDATE memories SET search_text = ? WHERE id = ?", (st, int(r["id"])))

        # Ensure memories_fts indexes `search_text` (bilingual NFD)
        try:
            async with self._db.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='memories_fts'"
            ) as cur:
                fts_def = await cur.fetchone()
            fts_recreated = False
            if not fts_def or "search_text" not in (fts_def["sql"] or ""):
                await self._db.execute("DROP TABLE IF EXISTS memories_fts")
                await self._db.execute(
                    """
                    CREATE VIRTUAL TABLE memories_fts USING fts5(
                        search_text,
                        npc_id UNINDEXED,
                        player UNINDEXED,
                        content='memories',
                        content_rowid='id',
                        tokenize='unicode61'
                    )
                    """
                )
                fts_recreated = True
            need_rebuild = fts_recreated or bool(legacy_rows)
            if not need_rebuild:
                async with self._db.execute("SELECT COUNT(*) FROM memories") as c1:
                    mem_cnt = int((await c1.fetchone())[0])
                async with self._db.execute("SELECT COUNT(*) FROM memories_fts") as c2:
                    fts_cnt = int((await c2.fetchone())[0])
                need_rebuild = (mem_cnt != fts_cnt)
            if need_rebuild:
                await self._db.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
        except Exception:  # noqa: BLE001
            pass
        await self._db.commit()

    @_atomic_write
    async def backup_to(self, dest_dir: Path, filename: str = "memory.db") -> Path:
        """Create a consistent point-in-time SQLite snapshot via VACUUM INTO + atomic os.replace."""
        assert self._db is not None
        dest_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = dest_dir / f"{filename}.tmp"
        final_path = dest_dir / filename
        if tmp_path.exists():
            tmp_path.unlink()
        await self._db.commit()
        await self._db.execute("VACUUM INTO ?", (str(tmp_path),))
        os.replace(tmp_path, final_path)
        return final_path

    @_atomic_write
    async def prune_old_records(self, now: float | None = None) -> dict[str, int]:
        """Daily retention cleanup: events >90d, ephemeral KV >7d, unpinned low-importance memories >60d."""
        assert self._db is not None
        ts = time.time() if now is None else float(now)
        c1 = await self._db.execute("DELETE FROM world_events WHERE created_at < ?", (ts - 90.0 * 86400.0,))
        c2 = await self._db.execute(
            "DELETE FROM kv_state WHERE (key LIKE 'daily_mythic:%' OR key LIKE 'special_deal:%') AND updated_at < ?",
            (ts - 7.0 * 86400.0,),
        )
        c3 = await self._db.execute(
            "DELETE FROM memories WHERE pinned = 0 AND importance <= 4 AND created_at < ?",
            (ts - 60.0 * 86400.0,),
        )
        pruned_mems = c3.rowcount or 0
        if pruned_mems > 0:
            try:
                await self._db.execute("INSERT INTO memories_fts(memories_fts) VALUES('rebuild')")
            except Exception:  # noqa: BLE001
                pass
        await self._db.commit()
        return {
            "world_events": c1.rowcount or 0,
            "kv_state": c2.rowcount or 0,
            "memories": pruned_mems,
        }

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None

    # --- Conversations ---
    async def add_turn(self, npc_id: str, player: str, role: str, content: str) -> None:
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO conversations(npc_id, player, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (npc_id, player.lower(), role, content, time.time()),
        )
        # Keep up to 80 latest turns per (npc, player) for rich multi-session continuity
        await self._db.execute(
            """
            DELETE FROM conversations
            WHERE npc_id = ? AND player = ?
              AND id NOT IN (
                SELECT id FROM conversations
                WHERE npc_id = ? AND player = ?
                ORDER BY id DESC LIMIT 80
              )
            """,
            (npc_id, player.lower(), npc_id, player.lower()),
        )
        await self._db.commit()

    async def get_recent_turns(self, npc_id: str, player: str, limit: int = 10) -> list[dict[str, str]]:
        assert self._db is not None
        async with self._db.execute(
            """
            SELECT role, content, created_at FROM conversations
            WHERE npc_id = ? AND player = ?
            ORDER BY id DESC LIMIT ?
            """,
            (npc_id, player.lower(), limit),
        ) as cur:
            rows = await cur.fetchall()
        turns: list[dict[str, str]] = []
        said: set[str] = set()
        for r in rows:  # newest first
            text = str(r["content"])
            if r["role"] == "assistant":
                if text in said:
                    continue  # a line he sees twice in the talk so far, the language model says a third time
                said.add(text)
            elif (age := int((time.time() - float(r["created_at"])) // 60)) >= 15:
                text = f"({f'{age} minutes' if age < 120 else f'{age // 60} hours'} ago) {text}"
            if turns and turns[-1]["role"] == r["role"]:
                turns[-1]["content"] = f"{text}\n{turns[-1]['content']}"
            else:
                turns.append({"role": r["role"], "content": text})
        return turns[::-1]

    # --- Long-Term Episodic Memories (Bilingual NFD FTS5 + Categories + Pinned + Recency) ---
    async def add_memory(
        self,
        npc_id: str,
        player: str | None,
        note: str,
        importance: int = 5,
        *,
        category: str = "episodic",
        tags: list[str] | str | None = None,
        pinned: bool = False,
    ) -> None:
        assert self._db is not None
        note_clean = note.strip()
        if not note_clean or len(note_clean) < 4:
            return
        if isinstance(tags, list):
            tag_str = " ".join(str(t).strip().lower() for t in tags if str(t).strip())[:160]
        else:
            tag_str = str(tags or "").strip().lower()[:160]
        cat = (category or "episodic").strip().lower()[:24]
        search_txt = normalize_fts_text(f"{note_clean} {tag_str}")[:480]
        pin_int = 1 if (pinned or importance >= 9 or cat == "promise") else 0

        cur = await self._db.execute(
            """
            INSERT INTO memories(npc_id, player, note, importance, created_at, category, tags, pinned, search_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                npc_id.lower(),
                player.lower() if player else None,
                note_clean[:340],
                int(importance),
                time.time(),
                cat,
                tag_str,
                pin_int,
                search_txt,
            ),
        )
        rowid = cur.lastrowid
        try:
            await self._db.execute(
                "INSERT INTO memories_fts(rowid, search_text, npc_id, player) VALUES (?, ?, ?, ?)",
                (rowid, search_txt, npc_id.lower(), player.lower() if player else ""),
            )
        except Exception:  # noqa: BLE001
            pass
        await self._db.commit()

    async def recall_memories(
        self,
        npc_id: str,
        player: str | None = None,
        query_text: str = "",
        limit: int = 10,
    ) -> list[str]:
        """Hierarchical bilingual associative memory recall combining:
        1. Pinned core memories (promises, betrayals, nemesis oaths)
        2. Bilingual NFD SQLite FTS5 BM25 relevance (English + Vietnamese with/without accents + tags)
        3. Importance + recency decay baseline
        """
        assert self._db is not None
        now = time.time()
        candidates: dict[int, tuple[float, str]] = {}

        def fmt_note(row: Any) -> str:
            cat = (row["category"] if "category" in row.keys() else "episodic") or "episodic"
            prefix = f"[{cat.upper()}] " if cat != "episodic" else ""
            return f"{prefix}{row['note']}"

        # 0. Pinned memories always surface first!
        if player:
            sql_pin = """
                SELECT id, note, category, importance, created_at FROM memories
                WHERE npc_id = ? AND (player = ? OR player IS NULL) AND pinned = 1
                ORDER BY id DESC LIMIT 4
            """
            args_pin: tuple[Any, ...] = (npc_id.lower(), player.lower())
        else:
            sql_pin = "SELECT id, note, category, importance, created_at FROM memories WHERE npc_id = ? AND pinned = 1 ORDER BY id DESC LIMIT 4"
            args_pin = (npc_id.lower(),)
        async with self._db.execute(sql_pin, args_pin) as cur:
            for r in await cur.fetchall():
                candidates[int(r["id"])] = (1.35 + min(10.0, float(r["importance"])) * 0.02, fmt_note(r))

        # 1. Associative Bilingual NFD FTS5 recall matching keywords in player's current message
        norm_query = normalize_fts_text(query_text or "")
        tokens = [
            t
            for t in FTS_TOKEN_RE.findall(norm_query)
            if t not in FTS_STOPWORDS and len(t) >= 3
        ][:8]
        if tokens:
            fts_query = " OR ".join(dict.fromkeys(tokens))
            try:
                if player:
                    sql = """
                        SELECT m.id, m.note, m.category, m.importance, m.created_at, bm25(memories_fts) AS rank
                        FROM memories_fts
                        JOIN memories m ON m.id = memories_fts.rowid
                        WHERE memories_fts MATCH ? AND m.npc_id = ? AND (m.player = ? OR m.player IS NULL)
                        ORDER BY rank ASC LIMIT 14
                    """
                    args: tuple[Any, ...] = (fts_query, npc_id.lower(), player.lower())
                else:
                    sql = """
                        SELECT m.id, m.note, m.category, m.importance, m.created_at, bm25(memories_fts) AS rank
                        FROM memories_fts
                        JOIN memories m ON m.id = memories_fts.rowid
                        WHERE memories_fts MATCH ? AND m.npc_id = ?
                        ORDER BY rank ASC LIMIT 14
                    """
                    args = (fts_query, npc_id.lower())
                async with self._db.execute(sql, args) as cur:
                    for r in await cur.fetchall():
                        mid = int(r["id"])
                        age_hours = max(0.0, (now - float(r["created_at"])) / 3600.0)
                        recency = math.exp(-age_hours / 96.0)
                        imp = min(10.0, float(r["importance"])) / 10.0
                        # SQLite FTS5 bm25() returns negative scores where more negative = better match
                        bm25_mag = abs(float(r["rank"] or 0.0))
                        bm25_score = 0.65 * (bm25_mag / (bm25_mag + 2.0))
                        score = 0.45 + bm25_score + 0.25 * imp + 0.15 * recency
                        if mid not in candidates or score > candidates[mid][0]:
                            candidates[mid] = (score, fmt_note(r))
            except Exception:  # noqa: BLE001
                pass

        # 2. Recent & high-importance baseline memories
        if player:
            sql2 = """
                SELECT id, note, category, importance, created_at FROM memories
                WHERE npc_id = ? AND (player = ? OR player IS NULL)
                ORDER BY importance DESC, id DESC LIMIT 16
            """
            args2: tuple[Any, ...] = (npc_id.lower(), player.lower())
        else:
            sql2 = "SELECT id, note, category, importance, created_at FROM memories WHERE npc_id = ? ORDER BY id DESC LIMIT 16"
            args2 = (npc_id.lower(),)
        async with self._db.execute(sql2, args2) as cur:
            for r in await cur.fetchall():
                mid = int(r["id"])
                if mid in candidates:
                    continue
                age_hours = max(0.0, (now - float(r["created_at"])) / 3600.0)
                recency = math.exp(-age_hours / 72.0)
                imp = min(10.0, float(r["importance"])) / 10.0
                score = 0.55 * imp + 0.45 * recency
                candidates[mid] = (score, fmt_note(r))

        # 3. Always reserve at least 3 slots for the newest memories so fresh context is never crowded out!
        newest_notes: list[str] = []
        if player:
            sql_new = """
                SELECT id, note, category, importance, created_at FROM memories
                WHERE npc_id = ? AND (player = ? OR player IS NULL)
                ORDER BY id DESC LIMIT 3
            """
            args_new: tuple[Any, ...] = (npc_id.lower(), player.lower())
        else:
            sql_new = "SELECT id, note, category, importance, created_at FROM memories WHERE npc_id = ? ORDER BY id DESC LIMIT 3"
            args_new = (npc_id.lower(),)
        async with self._db.execute(sql_new, args_new) as cur:
            for r in await cur.fetchall():
                newest_notes.append(fmt_note(r))

        ranked = sorted(candidates.values(), key=lambda x: x[0], reverse=True)
        out: list[str] = []
        seen: set[str] = set()
        reserve_slots = min(3, limit, len(newest_notes))
        main_cap = max(0, limit - reserve_slots)

        for _, note in ranked:
            if len(out) >= main_cap:
                break
            key = note.lower().strip()
            if key not in seen:
                seen.add(key)
                out.append(note)

        for note in newest_notes:
            key = note.lower().strip()
            if key not in seen and len(out) < limit:
                seen.add(key)
                out.append(note)

        # Fill any leftover slots (if some newest were already in top ranked)
        for _, note in ranked:
            if len(out) >= limit:
                break
            key = note.lower().strip()
            if key not in seen:
                seen.add(key)
                out.append(note)
        return out

    async def get_realm_gossip(self, player: str, exclude_npc_id: str, limit: int = 3) -> list[str]:
        """Cross-NPC Realm Gossip: high-importance deeds heard from OTHER NPCs in Valoria."""
        assert self._db is not None
        async with self._db.execute(
            """
            SELECT npc_id, note FROM memories
            WHERE player = ? AND npc_id != ? AND importance >= 8
            ORDER BY id DESC LIMIT ?
            """,
            (player.lower(), exclude_npc_id.lower(), limit),
        ) as cur:
            rows = await cur.fetchall()
        return [f"(Heard from {r['npc_id'].capitalize()}): {r['note']}" for r in rows]

    # --- Per-NPC Social Relationship, Trust Score & Biographical Profile ---
    @_atomic_write
    async def touch_relationship(
        self, npc_id: str, player: str, *, trust_delta: int = 0, force_consolidate: bool = False
    ) -> tuple[dict[str, Any], bool]:
        """Increment interaction count, adjust per-NPC trust_score, and check consolidation trigger."""
        assert self._db is not None
        now = time.time()
        await self._db.execute(
            """
            INSERT INTO npc_relationships(npc_id, player, interactions, mood, impression_summary, trust_score, known_facts_json, last_consolidated_at, last_seen_at)
            VALUES (?, ?, 1, 'neutral', '', ?, '[]', 0, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                interactions = npc_relationships.interactions + 1,
                trust_score = MAX(-100, MIN(100, npc_relationships.trust_score + excluded.trust_score)),
                last_seen_at = excluded.last_seen_at
            """,
            (npc_id.lower(), player.lower(), int(trust_delta), now),
        )
        await self._db.commit()
        rel = await self.get_relationship(npc_id, player)
        needs_consolidation = force_consolidate or ((rel["interactions"] - rel["last_consolidated_at"]) >= 4)
        return rel, needs_consolidation

    async def get_relationship(self, npc_id: str, player: str) -> dict[str, Any]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM npc_relationships WHERE npc_id = ? AND player = ?",
            (npc_id.lower(), player.lower()),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return {
                "npc_id": npc_id.lower(),
                "player": player.lower(),
                "interactions": 0,
                "familiarity": "Stranger",
                "mood": "neutral",
                "trust_score": 0,
                "grudge_score": 0,
                "grudge_reasons": [],
                "known_facts": [],
                "impression_summary": "",
                "last_consolidated_at": 0,
            }
        d = dict(row)
        d["grudge_score"] = int(d.get("grudge_score") or 0)
        try:
            d["grudge_reasons"] = list(json.loads(d.get("grudge_reasons_json") or "[]"))
        except Exception:  # noqa: BLE001
            d["grudge_reasons"] = []
        n = int(d["interactions"])
        d["familiarity"] = (
            "Confidant" if n >= 12 else ("Familiar" if n >= 5 else ("Acquaintance" if n >= 2 else "Stranger"))
        )
        d["trust_score"] = int(d.get("trust_score") or 0)
        try:
            d["known_facts"] = json.loads(d.get("known_facts_json") or "[]")
        except Exception:  # noqa: BLE001
            d["known_facts"] = []
        return d

    async def update_relationship_impression(
        self,
        npc_id: str,
        player: str,
        mood: str,
        impression_summary: str,
        *,
        known_facts: list[str] | None = None,
        trust_delta: int = 0,
    ) -> None:
        assert self._db is not None
        rel = await self.get_relationship(npc_id, player)
        merged_facts = list(rel.get("known_facts") or [])
        if known_facts:
            seen_f = {f.lower().strip() for f in merged_facts}
            for f in known_facts:
                fs = str(f).strip()[:140]
                if len(fs) >= 5 and fs.lower() not in seen_f:
                    merged_facts.append(fs)
                    seen_f.add(fs.lower())
        merged_facts = merged_facts[-8:]
        new_trust = max(-100, min(100, int(rel.get("trust_score", 0)) + int(trust_delta)))

        await self._db.execute(
            """
            INSERT INTO npc_relationships(npc_id, player, interactions, mood, impression_summary, trust_score, known_facts_json, last_consolidated_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                mood = excluded.mood,
                impression_summary = excluded.impression_summary,
                trust_score = excluded.trust_score,
                known_facts_json = excluded.known_facts_json,
                last_consolidated_at = excluded.last_consolidated_at,
                last_seen_at = excluded.last_seen_at
            """,
            (
                npc_id.lower(),
                player.lower(),
                max(1, int(rel["interactions"])),
                mood[:32],
                impression_summary[:450],
                new_trust,
                json.dumps(merged_facts, ensure_ascii=False),
                int(rel["interactions"]),
                time.time(),
            ),
        )
        await self._db.commit()

    async def set_relationship_mood(self, npc_id: str, player: str, mood: str) -> None:
        assert self._db is not None
        await self._db.execute(
            """
            INSERT INTO npc_relationships(npc_id, player, interactions, mood, impression_summary, trust_score, known_facts_json, last_consolidated_at, last_seen_at)
            VALUES (?, ?, 0, ?, '', 0, '[]', 0, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                mood = excluded.mood,
                last_seen_at = excluded.last_seen_at
            """,
            (npc_id.lower(), player.lower(), (mood or "neutral")[:32], time.time()),
        )
        await self._db.commit()

    @_atomic_write
    async def adjust_grudge(
        self,
        npc_id: str,
        player: str,
        delta: int,
        reason: str = "",
    ) -> dict[str, Any]:
        """Update hidden PvP NPC enmity (`grudge_score`: 0..100) and record concrete grievances (cheese, insults, kills)."""
        assert self._db is not None
        rel = await self.get_relationship(npc_id, player)
        old_g = int(rel.get("grudge_score", 0))
        new_g = max(0, min(100, old_g + int(delta)))
        reasons: list[str] = list(rel.get("grudge_reasons") or [])
        clean_reason = reason.strip()[:120]
        if delta > 0 and clean_reason:
            reasons = [r for r in reasons if r.lower() != clean_reason.lower()]
            reasons.append(clean_reason)
            reasons = reasons[-6:]
        elif new_g <= 5 and delta < 0:
            reasons = reasons[-2:]

        now = time.time()
        mood = str(rel.get("mood", "neutral"))
        if new_g >= 70:
            mood = "furious"
        elif new_g >= 40:
            mood = "hostile"
        elif delta < 0 and new_g <= 15 and mood in {"furious", "hostile", "wary"}:
            mood = "neutral"

        await self._db.execute(
            """
            INSERT INTO npc_relationships(
                npc_id, player, interactions, mood, impression_summary,
                trust_score, known_facts_json, grudge_score, grudge_reasons_json,
                last_consolidated_at, last_seen_at
            )
            VALUES (?, ?, 1, ?, '', 0, '[]', ?, ?, 0, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                grudge_score = excluded.grudge_score,
                grudge_reasons_json = excluded.grudge_reasons_json,
                mood = excluded.mood,
                last_seen_at = excluded.last_seen_at
            """,
            (npc_id.lower(), player.lower(), mood, new_g, json.dumps(reasons, ensure_ascii=False), now),
        )
        await self._db.commit()
        if delta >= 10 and clean_reason:
            await self.add_memory(
                npc_id,
                player,
                f"Grudge against {player}: {clean_reason}",
                importance=8,
                category="episodic",
                tags=["grudge", "rivalry", "cheese" if any(w in clean_reason.lower() for w in ("coward", "trap", "boat", "hound", "explosive")) else "combat"],
                pinned=(delta >= 20),
            )
        return {"grudge_score": new_g, "grudge_reasons": reasons, "mood": mood}

    async def get_player_pvp_grudges(self, player: str, bandit_ids: set[str]) -> dict[str, dict[str, Any]]:
        """Return hidden grudge_score + trust_score map across PvP NPCs for a player."""
        assert self._db is not None
        out: dict[str, dict[str, Any]] = {}
        async with self._db.execute(
            "SELECT npc_id, grudge_score, trust_score, grudge_reasons_json FROM npc_relationships WHERE player = ?",
            (player.lower(),),
        ) as cur:
            for r in await cur.fetchall():
                nid = str(r["npc_id"])
                if nid in bandit_ids:
                    try:
                        reasons = list(json.loads(r["grudge_reasons_json"] or "[]"))
                    except Exception:  # noqa: BLE001
                        reasons = []
                    out[nid] = {
                        "grudge_score": int(r["grudge_score"] or 0),
                        "trust_score": int(r["trust_score"] or 0),
                        "grudge_reasons": reasons,
                    }
        return out

    async def list_player_relationships(self, player: str, limit: int = 8) -> list[dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM npc_relationships WHERE player = ? ORDER BY ABS(trust_score) DESC, interactions DESC LIMIT ?",
            (player.lower(), limit),
        ) as cur:
            rows = await cur.fetchall()
        out = []
        for row in rows:
            d = dict(row)
            n = int(d["interactions"])
            d["familiarity"] = (
                "Confidant" if n >= 12 else ("Familiar" if n >= 5 else ("Acquaintance" if n >= 2 else "Stranger"))
            )
            out.append(d)
        return out

    # --- Multi-Faction Reputation (valoria_guild, wild_rangers, shadow_syndicate) ---
    async def get_reputation(self, player: str, faction: str = "valoria") -> int:
        assert self._db is not None
        fac = "valoria" if faction in {"valoria", "valoria_guild"} else faction.lower()
        async with self._db.execute(
            "SELECT score FROM reputation WHERE player = ? AND faction = ?",
            (player.lower(), fac),
        ) as cur:
            row = await cur.fetchone()
        return int(row["score"]) if row else 0

    async def get_all_reputations(self, player: str) -> dict[str, int]:
        return {
            "valoria_guild": await self.get_reputation(player, "valoria"),
            "wild_rangers": await self.get_reputation(player, "wild_rangers"),
            "shadow_syndicate": await self.get_reputation(player, "shadow_syndicate"),
        }

    async def get_divine_favor(self, player: str) -> int:
        return await self.get_reputation(player, "divine_favor")

    async def adjust_divine_favor(self, player: str, delta: int) -> int:
        return await self.adjust_reputation(player, delta, faction="divine_favor")

    @staticmethod
    def favor_rank(score: int) -> str:
        if score >= 60:
            return "Radiant Chosen (Second Wind Ready)"
        if score >= 40:
            return "Chosen (-25% Blessing CD)"
        if score >= 15:
            return "Devout"
        if score <= -20:
            return "Forsaken (Atonement Required)"
        return "Neutral"

    async def reduce_all_grudges(self, player: str, amount: int) -> int:
        """Reduce hidden PvP grudge scores across all NPCs for a player (used by Absolution ritual)."""
        assert self._db is not None
        dec = max(1, int(amount))
        cur = await self._db.execute(
            "UPDATE npc_relationships SET grudge_score = MAX(0, grudge_score - ?) WHERE player = ? AND grudge_score > 0",
            (dec, player.lower()),
        )
        await self._db.commit()
        return cur.rowcount or 0

    @_atomic_write
    async def adjust_reputation(self, player: str, delta: int, faction: str = "valoria") -> int:
        assert self._db is not None
        fac = "valoria" if faction in {"valoria", "valoria_guild"} else faction.lower()
        current = await self.get_reputation(player, fac)
        new_score = max(-100, min(100, current + delta))
        await self._db.execute(
            """
            INSERT INTO reputation(player, faction, score, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(player, faction) DO UPDATE SET score = excluded.score, updated_at = excluded.updated_at
            """,
            (player.lower(), fac, new_score, time.time()),
        )
        await self._db.commit()
        return new_score

    @staticmethod
    def reputation_rank(score: int) -> str:
        if score <= -30:
            return "Despised"
        if score <= -10:
            return "Wary"
        if score < 15:
            return "Neutral"
        if score < 40:
            return "Friendly"
        return "Champion of Valoria"

    # --- World Chronicle Events ---
    async def log_world_event(
        self, event_type: str, summary: str, actor: str | None = None, meta: dict[str, Any] | None = None
    ) -> None:
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO world_events(event_type, actor, summary, meta_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (event_type, actor, summary[:300], json.dumps(meta or {}, ensure_ascii=False), time.time()),
        )
        await self._db.commit()

    async def get_recent_events(self, limit: int = 8) -> list[dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT event_type, actor, summary, created_at FROM world_events ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_events_for_actor(
        self,
        actor: str,
        event_types: tuple[str, ...],
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Query exact-actor world events by event_type (case-insensitive exact match)."""
        assert self._db is not None
        if not event_types:
            return []
        placeholders = ",".join("?" for _ in event_types)
        sql = (
            f"SELECT event_type, actor, summary, created_at FROM world_events "
            f"WHERE LOWER(actor) = ? AND event_type IN ({placeholders}) "
            f"ORDER BY id DESC LIMIT ?"
        )
        args: tuple[Any, ...] = (actor.lower(), *event_types, limit)
        async with self._db.execute(sql, args) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def get_death_leaderboard(self, limit: int = 5) -> list[tuple[str, int]]:
        assert self._db is not None
        async with self._db.execute(
            """
            SELECT actor, COUNT(*) AS cnt FROM world_events
            WHERE event_type = 'player_death' AND actor IS NOT NULL
            GROUP BY actor ORDER BY cnt DESC LIMIT ?
            """,
            (limit,),
        ) as cur:
            rows = await cur.fetchall()
        return [(r["actor"], int(r["cnt"])) for r in rows]

    # --- Bandit Bounties (for Orin Ironforge) ---
    async def record_bandit_kill(self, player: str, bandit_id: str, bandit_name: str, tier: int) -> None:
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO bounties(player, bandit_id, bandit_name, tier, claimed, created_at) VALUES (?, ?, ?, ?, 0, ?)",
            (player.lower(), bandit_id, bandit_name, tier, time.time()),
        )
        await self._db.commit()

    async def pop_unclaimed_bounties(self, player: str) -> list[dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT id, bandit_id, bandit_name, tier FROM bounties WHERE player = ? AND claimed = 0",
            (player.lower(),),
        ) as cur:
            rows = [dict(r) for r in await cur.fetchall()]
        if rows:
            ids = [r["id"] for r in rows]
            placeholders = ",".join("?" for _ in ids)
            await self._db.execute(f"UPDATE bounties SET claimed = 1 WHERE id IN ({placeholders})", ids)
            await self._db.commit()
        return rows

    async def count_unclaimed_bounties(self, player: str) -> int:
        assert self._db is not None
        async with self._db.execute(
            "SELECT COUNT(*) AS cnt FROM bounties WHERE player = ? AND claimed = 0",
            (player.lower(),),
        ) as cur:
            row = await cur.fetchone()
        return int(row["cnt"]) if row else 0

    # --- Cooldowns & Daily Caps ---
    async def check_cooldown(self, key: str, daily_limit: int | None = None) -> tuple[bool, int]:
        """Returns (is_allowed, remaining_seconds_if_blocked)."""
        assert self._db is not None
        now = time.time()
        today = time.strftime("%Y-%m-%d", time.gmtime(now))
        async with self._db.execute(
            "SELECT expires_at, count_today, day_key FROM cooldowns WHERE key = ?",
            (key,),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return True, 0
        if row["expires_at"] > now:
            return False, int(row["expires_at"] - now)
        if daily_limit is not None and row["day_key"] == today and row["count_today"] >= daily_limit:
            return False, -1  # -1 indicates daily cap reached
        return True, 0

    @_atomic_write
    async def set_cooldown(self, key: str, duration_sec: int) -> None:
        assert self._db is not None
        now = time.time()
        today = time.strftime("%Y-%m-%d", time.gmtime(now))
        async with self._db.execute("SELECT count_today, day_key FROM cooldowns WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        count = (int(row["count_today"]) + 1) if (row and row["day_key"] == today) else 1
        await self._db.execute(
            """
            INSERT INTO cooldowns(key, expires_at, count_today, day_key)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                expires_at = excluded.expires_at,
                count_today = excluded.count_today,
                day_key = excluded.day_key
            """,
            (key, now + duration_sec, count, today),
        )
        await self._db.commit()

    async def get_daily_count(self, key: str, now: float | None = None) -> int:
        assert self._db is not None
        ts = time.time() if now is None else now
        today = time.strftime("%Y-%m-%d", time.gmtime(ts))
        async with self._db.execute(
            "SELECT count_today, day_key FROM cooldowns WHERE key = ?",
            (key,),
        ) as cur:
            row = await cur.fetchone()
        if not row or row["day_key"] != today:
            return 0
        return int(row["count_today"] or 0)

    @_atomic_write
    async def increment_daily_counter(self, key: str, now: float | None = None) -> int:
        """Atomically increment a UTC daily counter in `cooldowns` and return the 1-based count for today."""
        assert self._db is not None
        ts = time.time() if now is None else now
        today = time.strftime("%Y-%m-%d", time.gmtime(ts))
        async with self._db.execute("SELECT count_today, day_key FROM cooldowns WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        count = (int(row["count_today"]) + 1) if (row and row["day_key"] == today) else 1
        await self._db.execute(
            """
            INSERT INTO cooldowns(key, expires_at, count_today, day_key)
            VALUES (?, 0.0, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                expires_at = 0.0,
                count_today = excluded.count_today,
                day_key = excluded.day_key
            """,
            (key, count, today),
        )
        await self._db.commit()
        return count

    # --- Generic KV state (e.g. saved base coords / trader spawn coords / VIP discounts) ---
    async def get_kv(self, key: str, default: Any = None) -> Any:
        assert self._db is not None
        async with self._db.execute("SELECT value_json FROM kv_state WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return json.loads(row["value_json"]) if row else default

    async def recent_results(self, player: str, limit: int = 12) -> list[int]:
        """Return recent match outcomes (`won` = 1 if NPC won, 0 if player won) for Dynamic Elo. Trials do not count: they are meant to be lost more often."""
        assert self._db is not None
        async with self._db.execute(
            "SELECT won FROM match_history WHERE lower(player) = lower(?) AND report_json NOT LIKE '%\"trial\": true%' ORDER BY id DESC LIMIT ?",
            (player, max(1, int(limit))),
        ) as cur:
            rows = await cur.fetchall()
        return [int(r["won"]) for r in rows]

    @_atomic_write
    async def set_kv(self, key: str, value: Any) -> None:
        await self._put_kv(key, value)
        await self._db.commit()

    async def _put_kv(self, key: str, value: Any) -> None:
        assert self._db is not None
        await self._db.execute(
            """
            INSERT INTO kv_state(key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value, ensure_ascii=False), time.time()),
        )

    # --- Item ledger: what is being taken from, or owed to, a player ---
    async def _insert_owed(self, player: str, items: list[tuple[str, int]], quest_id: int | None = None) -> list[str]:
        assert self._db is not None
        tokens: list[str] = []
        for item, count in items:
            if count <= 0:
                continue
            tokens.append(self.new_token())
            await self._db.execute(
                "INSERT INTO owed_items(token, player, item, count, quest_id, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (tokens[-1], player, item, int(count), quest_id, time.time()),
            )
        return tokens

    @staticmethod
    def new_token() -> str:
        return "t" + secrets.token_hex(8)

    @_atomic_write
    async def add_owed(
        self,
        player: str,
        items: list[tuple[str, int]],
        *,
        quest_id: int | None = None,
        replaces: str = "",
        kv: dict[str, Any] | None = None,
    ) -> list[str]:
        """Write ledger rows, remove the row `replaces` and save the `kv` state they came from, in one commit."""
        assert self._db is not None
        for key, value in (kv or {}).items():
            await self._put_kv(key, value)
        if replaces:
            await self._db.execute("DELETE FROM owed_items WHERE token = ?", (replaces,))
        tokens = await self._insert_owed(player, items, quest_id)
        await self._db.commit()
        return tokens

    async def get_purchase_claims(self) -> list[tuple[str, dict[str, Any]]]:
        assert self._db is not None
        async with self._db.execute("SELECT key, value_json FROM kv_state WHERE key GLOB 'npc_purchase:*'") as cur:
            return [(row["key"], json.loads(row["value_json"])) for row in await cur.fetchall()]

    async def get_pending_odette_credits(self) -> list[tuple[str, dict[str, Any]]]:
        assert self._db is not None
        async with self._db.execute("SELECT key, value_json FROM kv_state WHERE key GLOB 'odette_daily:*'") as cur:
            states = [(row["key"].split(":", 1)[1], json.loads(row["value_json"])) for row in await cur.fetchall()]
        return [(player, state) for player, state in states if state.get("status") == "crediting"]

    @_atomic_write
    async def finish_purchase(self, key: str, refunds: list[tuple[str, str, int]], *, kv=None, committed=None) -> None:
        """Claim -> owed/contract transfer in one transaction; repeated recovery cannot mint refunds."""
        assert self._db is not None
        try:
            claim = await self.get_kv(key)
            if claim is not None:
                for player, item, count in refunds:
                    await self._insert_owed(player, [(item, count)])
                await self._db.execute("DELETE FROM kv_state WHERE key = ?", (key,))
            for state_key, value in (kv or {}).items():
                await self._put_kv(state_key, value)
            await self._db.commit()
            if committed is not None:
                committed()
        except BaseException:
            async def resolve_outcome():
                # aiosqlite executes queued COMMIT even if its waiter is cancelled.
                # FIFO rollback/readback confirms which side owns the debit while
                # _write_lock remains held. A failed await is not proof of rollback.
                await self._db.rollback()
                transferred = await self.get_kv(key) is None
                for state_key, value in (kv or {}).items():
                    transferred = transferred and await self.get_kv(state_key) == value
                if transferred and committed is not None:
                    committed()
            await await_owned_write(resolve_outcome())
            raise

    @_atomic_write
    async def cancel_spawn_contracts(self, epoch: int) -> None:
        """Cancel old population contracts + refund unused prepaid companion turns atomically.

        Java settles workers/Bram escrow separately. Already-used companion time is not
        refunded (same as ordinary dismissal). Long-term progression/economy is untouched.
        Letters on their way and the fee of a building job cut short are paid back as well.
        """
        assert self._db is not None
        try:
            if await self.get_kv("spawn_settled_epoch") == epoch:
                return
            for key in ("active_companions", "paused_companions"):
                records = await self.get_kv(key, {})
                if not isinstance(records, dict):
                    raise ValueError("Malformed companion contracts; refusing to discard them")
                for meta in records.values():
                    owner = str(meta.get("owner", ""))
                    amount = int(meta.get("prepaid_emeralds", 0))
                    if amount > 0:
                        if not re.fullmatch(PLAYER_NAME, owner):
                            raise ValueError("Invalid companion refund owner")
                        blocks, loose = divmod(amount, 9)
                        await self._insert_owed(owner, [("minecraft:emerald_block", blocks), ("minecraft:emerald", loose)])
                await self._put_kv(key, {})
            fees: dict[str, int] = {}
            for key in ("active_builders", "bram_v2_contracts"):  # never both for one job
                for owner, info in (await self.get_kv(key, {}) or {}).items():
                    owner = str(info.get("owner") or owner)
                    fees[owner] = max(fees.get(owner, 0), int(info.get("job_fee") or 0))
            for letter in (await self.get_kv("guild_letters", {}) or {}).values():
                fees[str(letter["player"])] = fees.get(str(letter["player"]), 0) + int(letter["fee"])
            for owner, amount in fees.items():
                if amount > 0:
                    if not re.fullmatch(PLAYER_NAME, owner):
                        raise ValueError("Invalid refund owner")
                    blocks, loose = divmod(amount, 9)
                    await self._insert_owed(owner, [("minecraft:emerald_block", blocks), ("minecraft:emerald", loose)])
            for key in ("active_builders", "bram_v2_contracts", "odette_offers", "guild_letters", "guild_residents"):
                await self._put_kv(key, {})
            await self._put_kv("spawn_settled_epoch", epoch)
            await self._db.commit()
        except BaseException:
            await self._db.rollback()
            raise

    async def get_owed(self) -> list[dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute("SELECT * FROM owed_items ORDER BY created_at") as cur:
            return [dict(r) for r in await cur.fetchall()]

    @_atomic_write
    async def renew_owed_token(self, token: str) -> None:
        assert self._db is not None
        await self._db.execute("UPDATE owed_items SET token = ? WHERE token = ?", (self.new_token(), token))
        await self._db.commit()

    # =========================================================================
    # Self-Learning Combat Harness Tactics, Nemesis & Ascension Persistence
    # =========================================================================
    async def get_npc_tactics(self, npc_id: str, player: str) -> dict[str, Any] | None:
        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM npc_tactics WHERE npc_id = ? AND player = ?",
            (npc_id.lower(), player.lower()),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["policy"] = json.loads(d["policy_json"])
        d["prev_policy"] = json.loads(d["prev_policy_json"]) if d.get("prev_policy_json") else None
        return d

    async def upsert_npc_tactics(
        self,
        npc_id: str,
        player: str,
        *,
        adaptation_level: int,
        wins: int,
        losses: int,
        best_fitness: float,
        last_fitness: float,
        policy: dict[str, Any],
        prev_policy: dict[str, Any] | None,
        lesson_note: str,
        custom_taunt: str,
    ) -> None:
        assert self._db is not None
        await self._db.execute(
            """
            INSERT INTO npc_tactics(
                npc_id, player, adaptation_level, wins, losses,
                best_fitness, last_fitness, policy_json, prev_policy_json,
                lesson_note, custom_taunt, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                adaptation_level = excluded.adaptation_level,
                wins = excluded.wins,
                losses = excluded.losses,
                best_fitness = excluded.best_fitness,
                last_fitness = excluded.last_fitness,
                policy_json = excluded.policy_json,
                prev_policy_json = excluded.prev_policy_json,
                lesson_note = excluded.lesson_note,
                custom_taunt = excluded.custom_taunt,
                updated_at = excluded.updated_at
            """,
            (
                npc_id.lower(),
                player.lower(),
                int(adaptation_level),
                int(wins),
                int(losses),
                float(best_fitness),
                float(last_fitness),
                json.dumps(policy, ensure_ascii=False),
                json.dumps(prev_policy, ensure_ascii=False) if prev_policy else None,
                lesson_note[:280],
                custom_taunt[:220],
                time.time(),
            ),
        )
        await self._db.commit()

    # --- Nemesis Records (with Shadow-of-Mordor Weaknesses!) ---
    @_atomic_write
    async def promote_nemesis(self, npc_id: str, player: str) -> dict[str, Any]:
        assert self._db is not None
        now = time.time()
        existing = await self.get_nemesis(npc_id, player)
        kills = (existing["kills_on_player"] + 1) if existing else 1
        prev_rank = int(existing["rank"]) if existing else 0
        prev_updated = float(existing.get("updated_at", 0.0)) if existing else 0.0
        # Cap Nemesis promotion to at most +1 rank per (npc_id, player) per 24 hours (prevents suicide rank-4 farming!)
        if prev_rank >= 1 and (now - prev_updated) < 86400.0:
            rank = prev_rank
            eff_updated = prev_updated
        else:
            rank = min(4, prev_rank + 1)
            eff_updated = now
        titles = {
            1: f"Bane of {player}",
            2: f"Slayer of {player}",
            3: f"Dread Nemesis of {player}",
            4: f"Immortal Scourge of {player}",
        }
        suffix = titles[rank]
        weakness = (existing.get("weakness") if existing else "") or random.choice(list(NEMESIS_WEAKNESS_LABELS.keys()))
        await self._db.execute(
            """
            INSERT INTO nemesis_records(npc_id, player, rank, kills_on_player, title_suffix, weakness, active, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                rank = excluded.rank,
                kills_on_player = excluded.kills_on_player,
                title_suffix = excluded.title_suffix,
                weakness = CASE WHEN nemesis_records.weakness != '' THEN nemesis_records.weakness ELSE excluded.weakness END,
                active = 1,
                updated_at = excluded.updated_at
            """,
            (npc_id.lower(), player.lower(), rank, kills, suffix, weakness, eff_updated),
        )
        await self._db.commit()
        return {
            "npc_id": npc_id.lower(),
            "player": player.lower(),
            "rank": rank,
            "rank_up": rank > prev_rank,
            "kills_on_player": kills,
            "title_suffix": suffix,
            "weakness": weakness,
            "weakness_label": NEMESIS_WEAKNESS_LABELS.get(weakness, weakness),
            "active": 1,
        }

    async def get_nemesis(self, npc_id: str, player: str) -> dict[str, Any] | None:
        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM nemesis_records WHERE npc_id = ? AND player = ? AND active = 1",
            (npc_id.lower(), player.lower()),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    async def get_active_nemeses_for_player(self, player: str) -> list[dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM nemesis_records WHERE player = ? AND active = 1 ORDER BY rank DESC, updated_at DESC",
            (player.lower(),),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def clear_nemesis(self, npc_id: str, player: str) -> dict[str, Any] | None:
        assert self._db is not None
        rec = await self.get_nemesis(npc_id, player)
        if not rec:
            return None
        await self._db.execute(
            "UPDATE nemesis_records SET active = 0, updated_at = ? WHERE npc_id = ? AND player = ?",
            (time.time(), npc_id.lower(), player.lower()),
        )
        await self._db.commit()
        return rec

    async def forgive_nemeses(self, npc_ids: list[str]) -> None:
        """Friendly NPCs hold no feud: drop the ones recorded before that rule existed."""
        assert self._db is not None
        marks = ",".join("?" * len(npc_ids))
        await self._db.execute(f"UPDATE nemesis_records SET active = 0 WHERE active = 1 AND npc_id IN ({marks})", npc_ids)
        await self._db.commit()

    # --- Deferred Reasoning Queue (Combat Harness + Deep Memory Consolidation) ---
    async def enqueue_reflection(
        self,
        npc_id: str,
        npc_name: str,
        player: str,
        match_data: dict[str, Any],
        job_type: str = "combat",
    ) -> None:
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO reflection_queue(npc_id, npc_name, player, match_json, status, attempts, created_at, job_type) VALUES (?, ?, ?, ?, 'pending', 0, ?, ?)",
            (npc_id.lower(), npc_name, player, json.dumps(match_data, ensure_ascii=False), time.time(), job_type),
        )
        # Keep queue bounded (max 25 latest pending jobs)
        await self._db.execute(
            """
            DELETE FROM reflection_queue
            WHERE status = 'pending' AND id NOT IN (
                SELECT id FROM reflection_queue WHERE status = 'pending' ORDER BY id DESC LIMIT 25
            )
            """
        )
        await self._db.commit()

    async def pop_next_reflection(self) -> dict[str, Any] | None:
        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM reflection_queue WHERE status = 'pending' AND attempts < 3 ORDER BY id DESC LIMIT 1"
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["match"] = json.loads(d["match_json"])
        return d

    async def mark_reflection_done(self, job_id: int) -> None:
        assert self._db is not None
        async with self._db.execute(
            "SELECT npc_id, player, job_type FROM reflection_queue WHERE id = ?", (job_id,)
        ) as cur:
            row = await cur.fetchone()
        if row:
            # Mark this job AND older pending jobs of the SAME (npc_id, player, job_type) as done
            await self._db.execute(
                "UPDATE reflection_queue SET status = 'done' "
                "WHERE npc_id = ? AND player = ? AND job_type = ? AND id <= ? AND status = 'pending'",
                (row["npc_id"], row["player"], row["job_type"], job_id),
            )
        else:
            await self._db.execute("UPDATE reflection_queue SET status = 'done' WHERE id = ?", (job_id,))
        await self._db.commit()

    async def mark_reflection_attempt(self, job_id: int) -> None:
        assert self._db is not None
        await self._db.execute("UPDATE reflection_queue SET attempts = attempts + 1 WHERE id = ?", (job_id,))
        await self._db.commit()

    async def count_pending_reflections(self) -> int:
        assert self._db is not None
        async with self._db.execute("SELECT COUNT(*) AS cnt FROM reflection_queue WHERE status = 'pending' AND attempts < 3") as cur:
            row = await cur.fetchone()
        return int(row["cnt"]) if row else 0

    # --- Multi-Match Telemetry History (for Core LLM Strategic Reasoning) ---
    async def record_match_history(
        self,
        npc_id: str,
        player: str,
        won: bool,
        fitness: float,
        report: dict[str, Any],
        policy: dict[str, Any],
    ) -> None:
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO match_history(npc_id, player, won, fitness, report_json, policy_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                npc_id.lower(),
                player.lower(),
                1 if won else 0,
                float(fitness),
                json.dumps(report, ensure_ascii=False),
                json.dumps(policy, ensure_ascii=False),
                time.time(),
            ),
        )
        await self._db.execute(
            """
            DELETE FROM match_history
            WHERE npc_id = ? AND player = ?
              AND id NOT IN (
                SELECT id FROM match_history WHERE npc_id = ? AND player = ? ORDER BY id DESC LIMIT 15
              )
            """,
            (npc_id.lower(), player.lower(), npc_id.lower(), player.lower()),
        )
        await self._db.commit()

    async def get_recent_match_history(self, npc_id: str, player: str, limit: int = 12) -> list[dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT won, fitness, report_json, policy_json, created_at FROM match_history WHERE npc_id = ? AND player = ? ORDER BY id DESC LIMIT ?",
            (npc_id.lower(), player.lower(), limit),
        ) as cur:
            rows = await cur.fetchall()
        out = []
        for r in reversed(rows):
            out.append({
                "won": bool(r["won"]),
                "fitness": float(r["fitness"]),
                "report": json.loads(r["report_json"]),
                "policy": json.loads(r["policy_json"]),
            })
        return out

    async def get_player_all_match_history(self, player: str, limit: int = 12) -> list[dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT npc_id, won, fitness, report_json, policy_json, created_at FROM match_history WHERE player = ? ORDER BY id DESC LIMIT ?",
            (player.lower(), limit),
        ) as cur:
            rows = await cur.fetchall()
        return [
            {
                "npc_id": r["npc_id"],
                "won": bool(r["won"]),
                "fitness": float(r["fitness"]),
                "report": json.loads(r["report_json"]),
            }
            for r in reversed(rows)
        ]

    async def record_match_draw(self, npc_id: str, player: str, reason: str, report: dict[str, Any]) -> None:
        """Nobody won. Kept apart from match_history, which only knows wins and losses."""
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO match_draws(npc_id, player, reason, report_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (npc_id.lower(), player.lower(), reason, json.dumps(report, ensure_ascii=False), time.time()),
        )
        await self._db.execute("DELETE FROM match_draws WHERE id NOT IN (SELECT id FROM match_draws ORDER BY id DESC LIMIT 500)")
        await self._db.commit()

    async def add_pvp_trick(self, player: str, trick: str, npc_id: str, faction: str, won: bool, now: float) -> int:
        """Book one use of a trick; returns how often it won this player a fight in the last seven days, this one included."""
        assert self._db is not None
        await self._db.execute("DELETE FROM pvp_tricks WHERE used_at < ?", (now - 60 * 86400,))
        await self._db.execute(
            "INSERT INTO pvp_tricks(player, trick, npc_id, faction, won, used_at) VALUES (?, ?, ?, ?, ?, ?)",
            (player.lower(), trick, npc_id.lower(), faction.lower(), 1 if won else 0, now),
        )
        await self._db.commit()
        async with self._db.execute(
            "SELECT COUNT(*) AS n FROM pvp_tricks WHERE player = ? AND trick = ? AND won = 1 AND used_at > ?",
            (player.lower(), trick, now - 7 * 86400),
        ) as cur:
            row = await cur.fetchone()
        return int(row["n"])

    async def pvp_tricks_of(self, player: str) -> list[tuple[str, str, str, float]]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT trick, npc_id, faction, used_at FROM pvp_tricks WHERE player = ?", (player.lower(),)
        ) as cur:
            rows = await cur.fetchall()
        return [(r["trick"], r["npc_id"], r["faction"], float(r["used_at"])) for r in rows]

    # --- PvP rank ladder and mercy ---
    async def load_ranks(self) -> dict[str, dict[str, Any]]:
        assert self._db is not None
        async with self._db.execute("SELECT * FROM pvp_ranks") as cur:
            rows = await cur.fetchall()
        return {
            r["player"]: {
                "level": int(r["level"]), "progress": float(r["progress"]), "beaten": set(json.loads(r["beaten"])),
                "recent": [bool(w) for w in json.loads(r["recent"])], "peace_until": float(r["peace_until"]),
            }
            for r in rows
        }

    @_atomic_write
    async def save_ranks(self, ranks: dict[str, dict[str, Any]], *, kv: dict[str, Any] | None = None) -> None:
        assert self._db is not None
        for player, r in ranks.items():
            await self._db.execute(
                "INSERT OR REPLACE INTO pvp_ranks(player, level, progress, beaten, recent, peace_until) VALUES (?, ?, ?, ?, ?, ?)",
                (player.lower(), r["level"], r["progress"], json.dumps(sorted(r["beaten"])), json.dumps(r["recent"]), r["peace_until"]),
            )
        for key, value in (kv or {}).items():
            await self._put_kv(key, value)
        await self._db.commit()

    async def old_match_results(self) -> list[tuple[str, str, bool]]:
        """(player, NPC, the player won) of every fight still on record, oldest first."""
        assert self._db is not None
        async with self._db.execute("SELECT player, npc_id, won FROM match_history ORDER BY id") as cur:
            return [(str(r["player"]).lower(), str(r["npc_id"]), not r["won"]) for r in await cur.fetchall()]

    async def get_mercy(self, npc_id: str, player: str) -> tuple[float, float]:
        """(when this NPC last spared him, until when it never will)."""
        assert self._db is not None
        async with self._db.execute(
            "SELECT spared_at, never_until FROM pvp_mercy WHERE npc_id = ? AND player = ?", (npc_id, player.lower())
        ) as cur:
            row = await cur.fetchone()
        return (float(row["spared_at"]), float(row["never_until"])) if row else (0.0, 0.0)

    @_atomic_write
    async def set_mercy(self, npc_id: str, player: str, *, spared_at: float = 0.0, never_until: float = 0.0) -> None:
        """Each time only moves forward."""
        assert self._db is not None
        await self._db.execute(
            """
            INSERT INTO pvp_mercy(npc_id, player, spared_at, never_until) VALUES (?, ?, ?, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                spared_at = max(spared_at, excluded.spared_at), never_until = max(never_until, excluded.never_until)
            """,
            (npc_id, player.lower(), spared_at, never_until),
        )
        await self._db.commit()

    # --- Faction Hive-Mind Combat Intelligence ---
    async def get_faction_intel(self, faction: str, player: str) -> dict[str, Any] | None:
        assert self._db is not None
        if not faction:
            return None
        async with self._db.execute(
            "SELECT * FROM faction_intel WHERE faction = ? AND player = ?",
            (faction.lower(), player.lower()),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        d = dict(row)
        d["shared_policy"] = json.loads(d.get("shared_policy_json") or "{}")
        d["shared_lessons"] = json.loads(d.get("shared_lessons_json") or "[]")
        return d

    async def upsert_faction_intel(
        self,
        faction: str,
        player: str,
        *,
        shared_policy: dict[str, Any],
        lesson: str,
        source_npc: str,
        increment_defeat: bool = False,
    ) -> dict[str, Any]:
        assert self._db is not None
        existing = await self.get_faction_intel(faction, player)
        if existing:
            # Every member adds what it learned; it does not wipe out what the others found out before
            old = existing["shared_policy"]
            shared_policy = {**old, **{
                k: (v or old.get(k)) if isinstance(v, bool)
                else type(v)((v + old[k]) / 2) if isinstance(v, (int, float)) and isinstance(old.get(k), (int, float)) else v
                for k, v in shared_policy.items()
            }}
        lessons = list(existing["shared_lessons"]) if existing else []
        if lesson:
            lessons.append(f"[{source_npc}] {lesson}"[:200])
        lessons = lessons[-6:]
        defeats = (int(existing["defeats_count"]) if existing else 0) + (1 if increment_defeat else 0)
        await self._db.execute(
            """
            INSERT INTO faction_intel(faction, player, shared_policy_json, shared_lessons_json, last_source_npc, defeats_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(faction, player) DO UPDATE SET
                shared_policy_json = excluded.shared_policy_json,
                shared_lessons_json = excluded.shared_lessons_json,
                last_source_npc = excluded.last_source_npc,
                defeats_count = excluded.defeats_count,
                updated_at = excluded.updated_at
            """,
            (
                faction.lower(),
                player.lower(),
                json.dumps(shared_policy, ensure_ascii=False),
                json.dumps(lessons, ensure_ascii=False),
                source_npc,
                defeats,
                time.time(),
            ),
        )
        await self._db.commit()
        return {
            "faction": faction.lower(),
            "player": player.lower(),
            "shared_policy": shared_policy,
            "shared_lessons": lessons,
            "last_source_npc": source_npc,
            "defeats_count": defeats,
        }

    # --- Player Combat Dossier (Long-Term Multi-Match Profile) ---
    async def get_player_dossier(self, player: str) -> dict[str, Any]:
        assert self._db is not None
        async with self._db.execute("SELECT * FROM player_dossiers WHERE player = ?", (player.lower(),)) as cur:
            row = await cur.fetchone()
        if not row:
            return {"player": player.lower(), "summary": "", "playstyle_tags": []}
        d = dict(row)
        d["playstyle_tags"] = json.loads(d.get("playstyle_tags_json") or "[]")
        return d

    async def upsert_player_dossier(self, player: str, summary: str, playstyle_tags: list[str]) -> None:
        assert self._db is not None
        tags = [str(t).strip()[:32] for t in playstyle_tags if str(t).strip()][:8]
        await self._db.execute(
            """
            INSERT INTO player_dossiers(player, summary, playstyle_tags_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(player) DO UPDATE SET
                summary = excluded.summary,
                playstyle_tags_json = excluded.playstyle_tags_json,
                updated_at = excluded.updated_at
            """,
            (player.lower(), summary[:400], json.dumps(tags, ensure_ascii=False), time.time()),
        )
        await self._db.commit()

    # --- Dynamic Mini-Quests ---
    async def create_quest(
        self,
        player: str,
        npc_id: str,
        npc_name: str,
        quest_type: str,
        target: str,
        required_count: int,
        reward_emeralds: int,
        summary: str,
        expires_at: float = 0.0,
    ) -> int | None:
        assert self._db is not None
        active = await self.get_active_quests(player)
        if len(active) >= 2:
            return None
        if any(q["npc_id"] == npc_id.lower() for q in active):
            return None
        cur = await self._db.execute(
            """
            INSERT INTO active_quests(player, npc_id, npc_name, quest_type, target, required_count, progress, reward_emeralds, summary, status, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, 'active', ?, ?)
            """,
            (
                player.lower(),
                npc_id.lower(),
                npc_name,
                quest_type,
                target,
                max(1, int(required_count)),
                max(0, int(reward_emeralds)),
                summary[:220],
                time.time(),
                float(expires_at or 0.0),
            ),
        )
        await self._db.commit()
        return cur.lastrowid

    async def get_active_quests(self, player: str, npc_id: str | None = None) -> list[dict[str, Any]]:
        assert self._db is not None
        if npc_id:
            sql = "SELECT * FROM active_quests WHERE player = ? AND npc_id = ? AND status = 'active' ORDER BY id DESC"
            args: tuple[Any, ...] = (player.lower(), npc_id.lower())
        else:
            sql = "SELECT * FROM active_quests WHERE player = ? AND status = 'active' ORDER BY id DESC"
            args = (player.lower(),)
        async with self._db.execute(sql, args) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    @_atomic_write
    async def complete_quest(self, quest_id: int, player: str | None = None) -> bool:
        assert self._db is not None
        if player is not None:
            cur = await self._db.execute(
                "UPDATE active_quests SET status = 'completed' WHERE id = ? AND player = ? AND status = 'active'",
                (int(quest_id), player.lower()),
            )
        else:
            cur = await self._db.execute(
                "UPDATE active_quests SET status = 'completed' WHERE id = ? AND status = 'active'",
                (int(quest_id),),
            )
        await self._db.commit()
        return (cur.rowcount or 0) == 1

    async def get_quest(self, quest_id: int) -> dict[str, Any] | None:
        assert self._db is not None
        async with self._db.execute("SELECT * FROM active_quests WHERE id = ?", (int(quest_id),)) as cur:
            row = await cur.fetchone()
        return dict(row) if row else None

    @_atomic_write
    async def close_quest_owing(self, quest_id: int, player: str, taken_token: str, emeralds: int) -> bool:
        """Close an active quest, clear its take row and note the reward as owed, in one commit."""
        assert self._db is not None
        cur = await self._db.execute(
            "UPDATE active_quests SET status = 'completed' WHERE id = ? AND player = ? AND status = 'active'",
            (int(quest_id), player.lower()),
        )
        if (cur.rowcount or 0) != 1:
            await self._db.commit()
            return False
        await self._db.execute("DELETE FROM owed_items WHERE token = ?", (taken_token,))
        await self._insert_owed(player, [("minecraft:emerald", emeralds)])
        await self._db.commit()
        return True

    @_atomic_write
    async def abandon_quest(self, player: str, quest_id: int) -> bool:
        assert self._db is not None
        cur = await self._db.execute(
            "UPDATE active_quests SET status = 'abandoned' WHERE id = ? AND player = ? AND status = 'active'",
            (int(quest_id), player.lower()),
        )
        await self._db.commit()
        return (cur.rowcount or 0) == 1

    async def count_completed_quests(self, player: str) -> int:
        assert self._db is not None
        async with self._db.execute(
            "SELECT COUNT(*) AS cnt FROM active_quests WHERE player = ? AND status = 'completed'",
            (player.lower(),),
        ) as cur:
            row = await cur.fetchone()
        return int(row["cnt"]) if row else 0

    async def advance_bandit_quests(self, player: str, bandit_id: str) -> list[dict[str, Any]]:
        assert self._db is not None
        quests = await self.get_active_quests(player)
        updated: list[dict[str, Any]] = []
        for q in quests:
            if q["quest_type"] == "slay_bandit" and q["target"] in {"any", bandit_id.lower()}:
                new_prog = min(int(q["required_count"]), int(q["progress"]) + 1)
                await self._db.execute("UPDATE active_quests SET progress = ? WHERE id = ?", (new_prog, int(q["id"])))
                q["progress"] = new_prog
                updated.append(q)
        if updated:
            await self._db.commit()
        return updated

    # --- Ascension Trial Records ---
    async def get_ascension(self, player: str) -> dict[str, Any]:
        assert self._db is not None
        async with self._db.execute(
            "SELECT * FROM ascension_records WHERE player = ?",
            (player.lower(),),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return {"player": player.lower(), "highest_tier": 0, "total_clears": 0, "last_clear_at": 0.0}
        return dict(row)

    @_atomic_write
    async def record_ascension_clear(self, player: str, tier: int) -> dict[str, Any]:
        assert self._db is not None
        cur_rec = await self.get_ascension(player)
        new_high = max(int(cur_rec["highest_tier"]), int(tier))
        new_total = int(cur_rec["total_clears"]) + 1
        now = time.time()
        await self._db.execute(
            """
            INSERT INTO ascension_records(player, highest_tier, total_clears, last_clear_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(player) DO UPDATE SET
                highest_tier = excluded.highest_tier,
                total_clears = excluded.total_clears,
                last_clear_at = excluded.last_clear_at
            """,
            (player.lower(), new_high, new_total, now),
        )
        await self._db.commit()
        return {"player": player.lower(), "highest_tier": new_high, "total_clears": new_total, "last_clear_at": now}
