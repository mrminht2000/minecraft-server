"""Shared test fakes and helpers for ai-director unittest suite (zero external dependencies)."""

from __future__ import annotations

import asyncio
import os
import re
import tempfile
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable

# Ensure env vars are set before importing src.config (Settings reads env on import/init)
PERSONAS_DIR = Path(__file__).resolve().parents[1] / "personas"
os.environ.setdefault("AI_PERSONAS_DIR", str(PERSONAS_DIR))
os.environ.setdefault("AI_DB_PATH", str(Path(tempfile.gettempdir()) / "mc1_test_bootstrap.db"))

from src.config import Settings  # noqa: E402
from src.llm_brain import NpcDecision  # noqa: E402
from src.memory_store import MemoryStore  # noqa: E402
from src.rcon_client import AsyncRconClient  # noqa: E402
from src.world_director import WorldDirector  # noqa: E402


def default_rcon_replies(
    players: list[str] | None = None,
    positions: dict[str, tuple[float, float, float]] | None = None,
    dimensions: dict[str, str] | None = None,
    inventories: dict[str, dict[str, int]] | None = None,
    activities: dict[str, str] | None = None,
) -> dict[str, str | Callable[[str], str]]:
    """Build realistic MC 26.4.1 Vanilla RCON responses for FakeRcon."""
    p_list = players if players is not None else ["P01", "P02"]
    pos_map = positions if positions is not None else {p: (0.5 + idx * 5.0, 70.0, 0.5) for idx, p in enumerate(p_list)}
    dim_map = dimensions if dimensions is not None else {p: "minecraft:overworld" for p in p_list}
    inv_map = inventories if inventories is not None else {p: {"minecraft:emerald": 64, "minecraft:gold_ingot": 64, "minecraft:ender_pearl": 16, "minecraft:golden_apple": 8, "minecraft:amethyst_shard": 32, "minecraft:lapis_lazuli": 64} for p in p_list}
    act_map = activities if activities is not None else {}

    def _handle_clear(cmd: str) -> str:
        parts = cmd.split()
        if len(parts) < 4:
            return ""
        player, item, amount_s = parts[1], parts[2], parts[3]
        try:
            amount = int(amount_s)
        except ValueError:
            return ""
        bag = inv_map.setdefault(player, {})
        have = bag.get(item, 0)
        if amount == 0:
            if have > 0:
                return f"Found {have} matching item(s) on player {player}"
            return f"No items were found on player {player}"
        removed = min(have, amount)
        bag[item] = have - removed
        if removed > 0:
            return f"Removed {removed} item(s) from player {player}"
        return f"No items were found on player {player}"

    def _handle_give(cmd: str) -> str:
        parts = cmd.split()
        if len(parts) >= 4:
            player, item = parts[1], parts[2].split("[", 1)[0]
            try:
                qty = int(parts[3])
            except ValueError:
                qty = 1
            bag = inv_map.setdefault(player, {})
            bag[item] = bag.get(item, 0) + qty
            return f"Gave {qty} [{item}] to {player}"
        return "Gave 1 [item]"

    def _handle_data_get(cmd: str) -> str:
        m = re.match(r"^data get entity (\S+)\s+(.+)$", cmd)
        if not m:
            return ""
        ent, path = m.group(1), m.group(2).strip()
        if path == "Pos":
            x, y, z = pos_map.get(ent, (0.5, 70.0, 0.5))
            return f"{ent} has the following entity data: [{x}d, {y}d, {z}d]"
        if path == "Dimension":
            dim = dim_map.get(ent, "minecraft:overworld")
            return f'{ent} has the following entity data: "{dim}"'
        if path == "Rotation":
            return f"{ent} has the following entity data: [0.0f, 0.0f]"
        if path == "Health":
            return f"{ent} has the following entity data: 20.0f"
        if path == "foodLevel":
            return f"{ent} has the following entity data: 20"
        if path == "XpLevel":
            return f"{ent} has the following entity data: 10"
        if path == "SelectedItem.id":
            return f'{ent} has the following entity data: "minecraft:iron_sword"'
        return ""

    def _handle_activity(cmd: str) -> str:
        parts = cmd.split()
        player = parts[2] if len(parts) >= 3 else "P01"
        return act_map.get(
            player,
            "ACTIVITY state=ACTIVE idle_sec=0 stationary_sec=0 in_combat=false hostile_near=false sanctuary=false bell=none responded=false",
        )

    return {
        "list": f"There are {len(p_list)} of a max of 20 players online: {', '.join(p_list)}",
        "data get entity ": _handle_data_get,
        "clear ": _handle_clear,
        "give ": _handle_give,
        "time query daytime": "The time is 6000",
        "time query day": "The time is 5",
        "difficulty": "The difficulty is Normal",
        "humanai activity ": _handle_activity,
        "humanai combatcheck ": "COMBAT false 999",
        "humanai biome ": "BIOME minecraft:plains",
        "humanai builder list": "BLUEPRINTS built-in=cottage,watchtower,storage_barn,bridge,wall_segment custom=none",
        "humanai builder status ": "IDLE",
        "humanai builder estimate ": "ESTIMATE ops=100 mats=100xCobblestone",
        "humanai builder start ": "STARTED job ops=100",
        "humanai recall ": "RECALLED 0 70 0",
        "humanai mend ": "MENDED Iron Sword +50",
        "humanai cleanse ": "CLEANSED Iron Sword",
    }


class FakeRcon(AsyncRconClient):
    """One lock and a fixed latency per command, like the real AsyncRconClient."""

    def __init__(
        self,
        latency: float = 0.0,
        replies: dict[str, str | Callable[[str], str]] | None = None,
    ) -> None:
        super().__init__("fake", 0, "")
        self.latency = latency
        self.replies: dict[str, str | Callable[[str], str]] = (
            dict(replies) if replies is not None else default_rcon_replies()
        )
        self.log: list[str] = []
        self.storage: dict[str, int] = {}

    def _reply(self, cmd: str) -> str:
        # New Java command envelope; legacy unit assertions keep observing the inner command.
        if cmd.startswith("humanai npccommand "):
            return self._reply(cmd.split(" ", 3)[3])
        if cmd == "humanai spawntoggle status" and cmd not in self.replies:
            return "SPAWNMODE off epoch=0 pending=false healthy=true"
        if cmd.startswith("humanai spawnnames ") and "humanai spawnnames " not in self.replies:
            words = cmd.split(" ")[2:]
            if len(words) != 1 or not re.fullmatch(r"[0-9A-Za-z_.+-]+", words[0]):  # what a vanilla "word" may hold
                return "Expected whitespace to end one argument, but found trailing data"
            return "NPC_NAMES_OK"
        self.log.append(cmd)
        m = re.match(r"^execute unless data storage (\S+ \S+) (?:store result storage \S+ \S+ int 1 )?run (.+)$", cmd)
        if m:
            path, inner = m.group(1), m.group(2)
            if path in self.storage:
                return ""
            if inner.startswith("data modify storage "):
                self.storage[path] = int(inner.rsplit(" ", 1)[1])
                return ""
            reply = self._reply(inner)
            removed = re.match(r"Removed (\d+)", reply)
            failed = inner.startswith("clear ") or reply.startswith(("ERR", "No ", "Unknown"))
            cancelled = re.match(r"CANCELLED unbuilt=(\d+)", reply)  # the command's own result: 1 + the unbuilt share
            self.storage[path] = (
                int(removed.group(1)) if removed else 1 + int(cancelled.group(1)) if cancelled else int(not failed)
            )
            return reply
        if cmd.startswith("data get storage "):
            path = cmd[len("data get storage "):]
            if path in self.storage:
                return f"Storage {path.split()[0]} has the following contents: {self.storage[path]}"
            return f"Found no elements matching {path.split()[1]}"
        if cmd.startswith("data remove storage "):
            self.storage.pop(cmd[len("data remove storage "):], None)
            return ""
        for prefix in sorted(self.replies.keys(), key=len, reverse=True):
            if cmd.startswith(prefix):
                reply = self.replies[prefix]
                return reply(cmd) if callable(reply) else reply
        return ""

    async def command(self, cmd: str) -> str:
        t0 = time.monotonic()
        try:
            async with self._lock:
                if self.latency > 0:
                    await asyncio.sleep(self.latency)
                return self._reply(cmd)
        finally:
            self._record_metric(t0)


class FakeBrain:
    is_ready = False

    def __init__(
        self,
        delay: float = 0.0,
        decision: NpcDecision | Callable[..., NpcDecision] | None = None,
    ) -> None:
        self.delay = delay
        self.decision = decision
        self.calls: list[dict[str, Any]] = []
        self.metrics_llm_ms: deque[float] = deque(maxlen=500)
        self.metrics_fallback_outcomes: deque[int] = deque(maxlen=500)

    def get_router_status(self) -> str:
        return "FakeBrain"

    async def decide(self, **kwargs: Any) -> NpcDecision:
        self.calls.append(kwargs)
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        if callable(self.decision):
            return self.decision(**kwargs)
        return self.decision or NpcDecision("Aye.", "neutral", "none", {}, 0, "")


async def make_director(
    tmp_dir: Path,
    *,
    rcon: FakeRcon | None = None,
    brain: FakeBrain | None = None,
    ops_users: set[str] | None = None,
    settings_overrides: dict[str, Any] | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon, FakeBrain]:
    """Create a fully-initialized isolated WorldDirector with zero external network calls."""
    db_path = tmp_dir / "test_memory.db"
    settings = Settings(**{
        "db_path": db_path,
        "personas_dir": PERSONAS_DIR,
        "ops_users": ops_users if ops_users is not None else {"AdminOp"},
        "whitelist_users": {"P01", "P02", "AdminOp"},
        "chat_cooldown_sec": 0.0,
        **(settings_overrides or {}),
    })
    mem = MemoryStore(db_path)
    await mem.init()
    fake_rcon = rcon or FakeRcon()
    fake_brain = brain or FakeBrain()
    director = WorldDirector(settings, fake_rcon, mem, fake_brain)  # type: ignore[arg-type]

    # Stub out Mojang skin lookups and ground probe spawns to avoid external network/RCON noise
    async def _noop(*_args: Any, **_kwargs: Any) -> None:
        return None

    async def _fixed_ground(_dim: str, x: float, y: float, z: float, *_args: Any, **_kw: Any) -> tuple[float, float, float]:
        return (x, y, z)

    director._preseed_skinrestorer_file = _noop  # type: ignore[method-assign]
    director._wait_for_bot = _noop  # type: ignore[method-assign]
    director._place_on_safe_ground = _fixed_ground  # type: ignore[method-assign]
    return director, mem, fake_rcon, fake_brain
