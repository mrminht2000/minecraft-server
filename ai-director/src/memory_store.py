"""Async SQLite store for NPC conversations, long-term memory, reputation, bounties & world chronicle."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import aiosqlite


class MemoryStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._db: aiosqlite.Connection | None = None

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

            CREATE TABLE IF NOT EXISTS bounties (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                player TEXT NOT NULL,
                bandit_id TEXT NOT NULL,
                bandit_name TEXT NOT NULL,
                tier INTEGER NOT NULL,
                claimed INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );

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
            """
        )
        await self._db.commit()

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
        # Keep only the latest 30 turns per (npc, player)
        await self._db.execute(
            """
            DELETE FROM conversations
            WHERE npc_id = ? AND player = ?
              AND id NOT IN (
                SELECT id FROM conversations
                WHERE npc_id = ? AND player = ?
                ORDER BY id DESC LIMIT 30
              )
            """,
            (npc_id, player.lower(), npc_id, player.lower()),
        )
        await self._db.commit()

    async def get_recent_turns(self, npc_id: str, player: str, limit: int = 8) -> list[dict[str, str]]:
        assert self._db is not None
        async with self._db.execute(
            """
            SELECT role, content FROM conversations
            WHERE npc_id = ? AND player = ?
            ORDER BY id DESC LIMIT ?
            """,
            (npc_id, player.lower(), limit),
        ) as cur:
            rows = await cur.fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

    # --- Long-Term Memories ---
    async def add_memory(self, npc_id: str, player: str | None, note: str, importance: int = 5) -> None:
        assert self._db is not None
        note_clean = note.strip()
        if not note_clean or len(note_clean) < 4:
            return
        await self._db.execute(
            "INSERT INTO memories(npc_id, player, note, importance, created_at) VALUES (?, ?, ?, ?, ?)",
            (npc_id, player.lower() if player else None, note_clean[:300], importance, time.time()),
        )
        await self._db.commit()

    async def get_memories(self, npc_id: str, player: str | None = None, limit: int = 6) -> list[str]:
        assert self._db is not None
        if player:
            sql = """
                SELECT note FROM memories
                WHERE npc_id = ? AND (player = ? OR player IS NULL)
                ORDER BY importance DESC, id DESC LIMIT ?
            """
            args: tuple[Any, ...] = (npc_id, player.lower(), limit)
        else:
            sql = "SELECT note FROM memories WHERE npc_id = ? ORDER BY id DESC LIMIT ?"
            args = (npc_id, limit)
        async with self._db.execute(sql, args) as cur:
            rows = await cur.fetchall()
        return [r["note"] for r in rows]

    # --- Reputation ---
    async def get_reputation(self, player: str, faction: str = "valoria") -> int:
        assert self._db is not None
        async with self._db.execute(
            "SELECT score FROM reputation WHERE player = ? AND faction = ?",
            (player.lower(), faction),
        ) as cur:
            row = await cur.fetchone()
        return int(row["score"]) if row else 0

    async def adjust_reputation(self, player: str, delta: int, faction: str = "valoria") -> int:
        assert self._db is not None
        current = await self.get_reputation(player, faction)
        new_score = max(-100, min(100, current + delta))
        await self._db.execute(
            """
            INSERT INTO reputation(player, faction, score, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(player, faction) DO UPDATE SET score = excluded.score, updated_at = excluded.updated_at
            """,
            (player.lower(), faction, new_score, time.time()),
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

    # --- Generic KV state (e.g. saved base coords / trader spawn coords / VIP discounts) ---
    async def get_kv(self, key: str) -> Any:
        assert self._db is not None
        async with self._db.execute("SELECT value_json FROM kv_state WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return json.loads(row["value_json"]) if row else None

    async def set_kv(self, key: str, value: Any) -> None:
        assert self._db is not None
        await self._db.execute(
            """
            INSERT INTO kv_state(key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value, ensure_ascii=False), time.time()),
        )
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

    async def update_tactics_reflection(self, npc_id: str, player: str, lesson_note: str, custom_taunt: str) -> None:
        assert self._db is not None
        await self._db.execute(
            """
            UPDATE npc_tactics
            SET lesson_note = ?, custom_taunt = ?, updated_at = ?
            WHERE npc_id = ? AND player = ?
            """,
            (lesson_note[:280], custom_taunt[:220], time.time(), npc_id.lower(), player.lower()),
        )
        await self._db.commit()

    # --- Nemesis Records ---
    async def promote_nemesis(self, npc_id: str, player: str) -> dict[str, Any]:
        assert self._db is not None
        existing = await self.get_nemesis(npc_id, player)
        kills = (existing["kills_on_player"] + 1) if existing else 1
        rank = min(3, kills)
        titles = {
            1: f"Bane of {player}",
            2: f"Slayer of {player}",
            3: f"Dread Nemesis of {player}",
        }
        suffix = titles[rank]
        await self._db.execute(
            """
            INSERT INTO nemesis_records(npc_id, player, rank, kills_on_player, title_suffix, active, updated_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(npc_id, player) DO UPDATE SET
                rank = excluded.rank,
                kills_on_player = excluded.kills_on_player,
                title_suffix = excluded.title_suffix,
                active = 1,
                updated_at = excluded.updated_at
            """,
            (npc_id.lower(), player.lower(), rank, kills, suffix, time.time()),
        )
        await self._db.commit()
        return {"npc_id": npc_id.lower(), "player": player.lower(), "rank": rank, "kills_on_player": kills, "title_suffix": suffix, "active": 1}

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

    # --- Deferred LLM Reflection Queue ---
    async def enqueue_reflection(self, npc_id: str, npc_name: str, player: str, match_data: dict[str, Any]) -> None:
        assert self._db is not None
        await self._db.execute(
            "INSERT INTO reflection_queue(npc_id, npc_name, player, match_json, status, attempts, created_at) VALUES (?, ?, ?, ?, 'pending', 0, ?)",
            (npc_id.lower(), npc_name, player, json.dumps(match_data, ensure_ascii=False), time.time()),
        )
        # Keep queue bounded (max 20 latest pending jobs)
        await self._db.execute(
            """
            DELETE FROM reflection_queue
            WHERE status = 'pending' AND id NOT IN (
                SELECT id FROM reflection_queue WHERE status = 'pending' ORDER BY id DESC LIMIT 20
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
        async with self._db.execute("SELECT npc_id, player FROM reflection_queue WHERE id = ?", (job_id,)) as cur:
            row = await cur.fetchone()
        if row:
            # Mark this job AND any older stale pending jobs for the same (npc_id, player) as done
            await self._db.execute(
                "UPDATE reflection_queue SET status = 'done' WHERE npc_id = ? AND player = ? AND id <= ? AND status = 'pending'",
                (row["npc_id"], row["player"], job_id),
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
                SELECT id FROM match_history WHERE npc_id = ? AND player = ? ORDER BY id DESC LIMIT 8
              )
            """,
            (npc_id.lower(), player.lower(), npc_id.lower(), player.lower()),
        )
        await self._db.commit()

    async def get_recent_match_history(self, npc_id: str, player: str, limit: int = 5) -> list[dict[str, Any]]:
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
