"""New players in their first hours: the real director and its log events, with a fake server and dice for the fights.

    python -m tests.novice_sim 200 10

Every player is alone on his server, grows from leather to diamond and meets whoever the director sends. The odds of a
fight come from combat_power.win_chance; `skill` shifts them by player. It measures who meets whom, not how fights feel.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import random
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from unittest.mock import patch

from src.combat_power import win_chance
from src.log_watcher import LogEvent
from src.pvp_ranks import POWER_FLOOR
from tests.fakes import FakeRcon, default_rcon_replies, make_director

HOUR = 3600.0
STEP = 30.0
SKILL_SPREAD = 0.15  # standard deviation of ln(skill): one player in six fights like a kit 16 % better, one in six worse


def _kit(material: str, sword: str, prot: int, sharp: int) -> tuple[str, str]:
    enchants = f', components: {{"minecraft:enchantments": {{"minecraft:protection": {prot}}}}}' if prot else ""
    worn = ", ".join(
        f'{slot}: {{count: 1{enchants}, id: "minecraft:{material}_{piece}"}}'
        for slot, piece in (("head", "helmet"), ("chest", "chestplate"), ("legs", "leggings"), ("feet", "boots"))
    )
    blade = f', components: {{"minecraft:enchantments": {{"minecraft:sharpness": {sharp}}}}}' if sharp else ""
    bag = (f'{{count: 1, Slot: 0b{blade}, id: "minecraft:{sword}_sword"}}, {{count: 1, Slot: 1b, id: "minecraft:shield"}}, '
           '{count: 1, Slot: 2b, id: "minecraft:golden_apple"}, {count: 6, Slot: 12b, id: "minecraft:iron_ingot"}')
    return "{" + worn + "}", f"[{bag}]"


# hour of play from which a player of average speed wears it
KITS = ((0.0, _kit("leather", "stone", 0, 0)), (1.0, _kit("iron", "iron", 0, 0)), (3.0, _kit("iron", "iron", 2, 2)),
        (5.0, _kit("diamond", "diamond", 0, 0)), (7.5, _kit("diamond", "diamond", 3, 4)))


class Life:
    """One player, his server and what happened to him."""

    def __init__(self, n: int, hours: float) -> None:
        self.rng = random.Random(n)
        self.end = hours * HOUR
        self.skill = math.exp(self.rng.gauss(0.0, SKILL_SPREAD))
        self.speed = math.exp(self.rng.gauss(0.0, 0.3))
        self.start = 1_800_000_000.0
        self.now = self.start
        self.place = ("minecraft:overworld", "minecraft:plains")
        self.fights: list[tuple[float, str, bool]] = []  # when, group, won
        self.met: Counter[str] = Counter()
        self.spared = 0
        self.rises: dict[int, float] = {}
        self.wrong: list[str] = []

    @property
    def hour(self) -> float:
        return (self.now - self.start) / HOUR

    def kit(self) -> tuple[str, str]:
        return [k for h, k in KITS if h <= self.hour * self.speed][-1]

    def travel(self) -> None:
        if self.rng.random() < 0.004:  # a new place about every two hours
            dims = ["minecraft:overworld"] * 6 + (["minecraft:the_nether"] if self.hour > 3 else []) + (["minecraft:the_end"] if self.hour > 7 else [])
            dim = self.rng.choice(dims)
            biome = self.rng.choice(["plains", "forest", "swamp", "desert", "snowy_plains", "jungle", "beach"])
            self.place = (dim, f"minecraft:{biome}")

    async def live(self) -> Life:
        replies = default_rcon_replies(players=["P01"])
        replies.update({
            "data get entity P01 equipment": lambda _c: f"P01 has the following entity data: {self.kit()[0]}",
            "data get entity P01 Inventory": lambda _c: f"P01 has the following entity data: {self.kit()[1]}",
            "data get entity P01 SelectedItemSlot": "P01 has the following entity data: 0",
            "data get entity P01 Dimension": lambda _c: f'P01 has the following entity data: "{self.place[0]}"',
            "humanai biome ": lambda _c: f"BIOME {self.place[1]}",
            "time query daytime": lambda _c: f"The time is {int((self.now - self.start) * 20) % 24000}",
        })
        self.rcon = FakeRcon(replies=replies)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            self.d, mem, _, _ = await make_director(Path(tmp), rcon=self.rcon)
            await mem._db.execute("PRAGMA synchronous=OFF")
            try:
                self.d.online_players.add("P01")
                self.d.player_joined_at["p01"] = self.d.first_player_seen_at = self.now
                while self.now - self.start < self.end:
                    await self.step()
            finally:
                await mem.close()
        return self

    async def step(self) -> None:
        self.now += STEP
        self.travel()
        self.rcon.log.clear()
        self.d.player_positions["P01"] = (0.5, 70.0, 0.5, self.place[0])
        await self.d._maybe_spawn_roaming_npc(self.now)
        await self.d._maybe_trigger_world_event(self.now)
        if self.d._boss_dares:
            self.check(self.d._boss_dares["p01"]["npc_id"], dared=True)
            await self.d._handle_chat("P01", self.rng.choice(["accept", "no"]), bypass_cooldown=True)
        foes = [a for a in self.d.active_roaming.values() if a.is_bandit]
        for a in foes:
            self.check(a.npc_id)
        if foes:
            await self.fight(foes) if self.rng.random() < 0.9 else None
        self.d.active_roaming.clear()  # the others walk on
        self.d.active_roles.clear()
        self.d.active_world_event = None
        self.rises.setdefault(self.d.player_rank("P01"), self.hour)

    def check(self, npc_id: str, dared: bool = False) -> None:
        group, level = self.d._group_of(npc_id), self.d.player_rank("P01")
        best = max((p for _, p in self.d._power_seen.get("p01", [])), default=0.0)
        need = {"easy": 0, "medium": 1, "hard": 2, "boss": 3}[group]
        if level < need or best < POWER_FLOOR.get(group, 0.0):
            self.wrong.append(f"{npc_id} at rank {level}, power {best:.0f}")
        if not dared:
            self.met[group] += 1

    async def tell(self, kind: str, text: str, player: str = "P01") -> None:
        await self.d.handle_log_event(LogEvent(kind, player, text))

    async def fight(self, foes: list) -> None:
        self.now += self.rng.uniform(30, 120)
        power = await self.d.player_power("P01") * self.skill
        # power_factor makes up for what an NPC does better or worse than its kit says. Two with 57 % of their strength
        # each are taken as one at full strength: the design expects 57 % won against such a pair of medium foes.
        together = sum((a.power / float(self.d.roaming_cfgs[a.npc_id].get("power_factor", 1.0))) ** 1.25 for a in foes) ** 0.8
        kind = self.d._group_of(foes[0].npc_id) if len(foes) == 1 else "pair"
        won = self.rng.random() < win_chance(power, together)
        lead = foes[0]
        report = {"bot": lead.mc_name, "player": "P01", "won": not won, "duration": 40.0, "dmgDealt": 20.0, "hits": 5,
                  "meleeDmg": 30.0, "rangedDmg": 0.0, "otherDmg": 0.0}
        if won:
            await self.tell("match_report", json.dumps(report), "system")
            self.fights.append((self.now, kind, True))
            for a in foes:
                await self.tell("fight_shares", json.dumps({"bot": a.mc_name, "total": 40, "last": "P01", "own": {"P01": 40}}), "system")
                await self.tell("npc_killed", f"{a.mc_name}|FULL")
            return
        if f"humanai mercy arm {lead.mc_name} P01" in self.rcon.log:
            self.spared += 1
            await self.tell("mercy", f"{lead.mc_name}|SPARES")
            refuses = "p01" in self.d._mercies and self.d._mercies["p01"].asked and self.rng.random() < 0.3
            if self.d._mercies["p01"].asked:
                await self.d._handle_chat("P01", "refuse" if refuses else "give", bypass_cooldown=True)
            if not refuses:
                self.fights.append((self.now, kind, False))
                await self.tell("match_report", json.dumps(report), "system")
                await self.tell("npc_disengage_neutral", f"{lead.mc_name}|mercy")
                return
        self.fights.append((self.now, kind, False))
        await self.tell("match_report", json.dumps(report), "system")
        await self.tell("npc_victory", lead.mc_name)

    def worst_hour(self) -> int:
        """Most losses in a row within one hour."""
        worst, row = 0, []
        for at, _, won in self.fights:
            row = [] if won else [t for t in row if at - t <= HOUR] + [at]
            worst = max(worst, len(row))
        return worst


async def run(players: range, hours: float) -> list[Life]:
    out = []
    real_sleep = asyncio.sleep
    for n in players:
        life = Life(n, hours)
        random.seed(n)

        async def nap(sec: float = 0.0, *_a: object, _forever: asyncio.Event = asyncio.Event()) -> None:
            if sec == 15.0:  # the ransom clock: every player here answers in time
                await _forever.wait()
            await real_sleep(0)

        with patch.object(time, "time", lambda life=life: life.now), patch.object(asyncio, "sleep", nap), \
                contextlib.redirect_stdout(None):
            out.append(await life.live())
        del life.d, life.rcon  # only the record is kept
        for task in asyncio.all_tasks() - {asyncio.current_task()}:
            task.cancel()
    return out


def report(lives: list[Life]) -> dict:
    fights = [f for life in lives for f in life.fights]
    hours = sum(life.end for life in lives) / HOUR
    groups = {g: [won for _, group, won in fights if group == g] for g in ("easy", "medium", "hard", "boss", "pair")}

    def reached(level: int) -> str:
        at = sorted(life.rises[level] for life in lives if level in life.rises)
        return f"{len(at)}/{len(lives)}, median {at[len(at) // 2]:.1f} h" if at else f"0/{len(lives)}"

    return {
        "players": len(lives), "hours": hours, "fights per hour": round(len(fights) / hours, 2),
        "met out of turn": sorted({w for life in lives for w in life.wrong}),
        "losses in a row within an hour": dict(sorted(Counter(life.worst_hour() for life in lives).items())),
        "won": {g: f"{sum(w)}/{len(w)}" for g, w in groups.items()},
        "defeats per hour": round(sum(1 for f in fights if not f[2]) / hours, 2),
        "spared": sum(life.spared for life in lives),
        "met": dict(sum((life.met for life in lives), Counter())),
        "Warrior": reached(1), "Veteran": reached(2), "Legend": reached(3),
    }


def part(n: int, of: int, players: int, hours: float) -> list[Life]:
    logging.disable(logging.CRITICAL)
    return asyncio.run(run(range(n, players, of), hours))


if __name__ == "__main__":
    count, length = int(sys.argv[1]), float(sys.argv[2])
    with ProcessPoolExecutor(2) as pool:
        halves = list(pool.map(part, (0, 1), (2, 2), (count, count), (length, length)))
    print(json.dumps(report([life for half in halves for life in half]), indent=1))
