"""Merchants who serve a base come to the base: those who hire out workers and fighters or sell what a base needs.

Home is where a player wakes up again (his bed). Near it they visit, much more often when a Bell hangs there; away from it they
do not come by themselves at all. A letter, a finished task or a bounty still brings them anywhere, and the wanderers with
their potions, tomes and trials, and those of the Nether and the End, come as often as ever, with a clock and a slot of their own.
"""

from __future__ import annotations

import math
import random
import re
from typing import TYPE_CHECKING

from .guardrails import sanitize_player

if TYPE_CHECKING:
    from .world_director import WorldDirector

HOME_MERCHANTS = frozenset({"barnaby", "orin", "aldric", "cedric", "thorne", "freya"})
NEAR_HOME = 128.0
WITH_BELL = 0.6      # of the usual wait between two visits
WITHOUT_BELL = 4.0   # also for a player who has no bed yet
_OVERWORLD = "minecraft:overworld"
_LOOK_AGAIN_SEC = 60.0


class HomeVisitMixin:
    """Mixed into WorldDirector."""

    def _init_home_visits(self: WorldDirector) -> None:
        self.home_visit_times: dict[str, float] = {}
        self._homes: dict[str, tuple[float, tuple[float, float, float, str] | None, bool]] = {}  # player -> seen at, bed, Bell there

    def _home_share(self: WorldDirector) -> float:
        """Which part of all visits in the Overworld was theirs, so that the others come neither more nor less often than before."""
        weights = {n: int(c.get("visit_weight", 25)) for n, c in self.role_cfgs.items() if c.get("dimension", _OVERWORLD) == _OVERWORLD}
        return sum(w for n, w in weights.items() if n in HOME_MERCHANTS) / max(1, sum(weights.values()))

    async def _home_of(self: WorldDirector, player: str, now: float) -> tuple[tuple[float, float, float, str] | None, bool]:
        """His bed and whether a Bell hangs near it."""
        from .world_director import BELL_SPAWN_RADIUS

        seen = self._homes.get(player.lower())
        if seen and now - seen[0] < _LOOK_AGAIN_SEC:
            return seen[1], seen[2]
        raw = await self.rcon.command(f"data get entity {sanitize_player(player)} respawn") or ""
        at = re.search(r"pos: \[I; (-?\d+), (-?\d+), (-?\d+)\]", raw)
        world = re.search(r'dimension: "([a-z0-9_.:-]+)"', raw)
        bed = (*(float(v) for v in at.groups()), world[1] if world else _OVERWORLD) if at else None
        bell = False
        if bed:
            dist = await self._nearest_bell_distance(bed[3], *bed[:3])
            bell = dist is not None and dist <= BELL_SPAWN_RADIUS
        self._homes[player.lower()] = (now, bed, bell)
        return bed, bell

    async def _home_wait(self: WorldDirector, player: str, now: float) -> float | None:
        """How many times the usual wait a visit takes for him here; None: not here."""
        pos = self.player_positions[player]
        bed, bell = await self._home_of(player, now)
        if bed is None:
            return WITHOUT_BELL
        if bed[3] != pos[3] or math.hypot(bed[0] - pos[0], bed[2] - pos[2]) > NEAR_HOME:
            return None
        return WITH_BELL if bell else WITHOUT_BELL

    async def _maybe_visit_a_home(self: WorldDirector, now: float) -> bool:
        from .world_director import cluster_players

        if not self._visitor_slot_free() or 0.0 < now - self._last_global_special_spawn_at < 60.0:
            return False
        if now - self.first_player_seen_at < self.settings.special_first_visit_delay_sec and self._last_global_special_spawn_at == 0.0:
            return False
        taken = self._merchants_taken()
        there = [n for n in self.role_cfgs if n in HOME_MERCHANTS and n not in taken]
        above = {p: at for p, at in self.player_positions.items() if at[3] == _OVERWORLD and at[1] >= 52.0}
        if not there or not above:
            return False
        usual = self.settings.special_visit_interval_sec / max(0.01, self._home_share())
        for group in cluster_players(above, radius=96.0):
            if self._group_in_retry_backoff(group, self.special_retry_after, now):
                continue
            last = self._group_recent_clock(group, self.home_visit_times)
            if last and now - last < usual * WITH_BELL:
                continue  # too early for anybody: his bed is not looked up
            waits = {p: w for p in group if (w := await self._home_wait(p, now)) is not None}
            if not last and waits:  # the clock of somebody new starts now, or everybody would be visited at once
                for p in group:
                    self.home_visit_times[p.lower()] = now - usual * min(waits.values()) + 120.0
                continue
            hosts = [p for p, w in waits.items() if now - last >= usual * w]
            if not hosts:
                continue
            is_night = 12500 <= await self._query_daytime() <= 23200
            weights = [max(4, int(c.get("visit_weight", 25) * (0.35 if c.get("preferred_time") == "day" and is_night else 1.0)))
                       for c in (self.role_cfgs[n] for n in there)]
            chosen = random.choices(there, weights=weights, k=1)[0]
            random.shuffle(hosts)
            for host in hosts:
                if await self.spawn_single_role_npc_near(host, chosen, permanent=False, now=now):
                    self._mark_visit(host, chosen, now)
                    self._clear_spawn_retry_backoff(group, self.special_retry_after)
                    return True
            self._mark_spawn_retry_backoff(group, self.special_retry_after, now, 300.0)
        return False

    def _mark_visit(self: WorldDirector, player: str, npc_id: str, ts: float) -> None:
        """Each kind has its own clock: a visit of one does not put off the other."""
        if npc_id not in HOME_MERCHANTS:
            self._mark_special_spawn_clock(player, ts)
            return
        self._last_global_special_spawn_at = ts
        for member in self._cluster_members_for(player):
            self.home_visit_times[member.lower()] = self.player_last_seen_at[member.lower()] = ts

    def _wanderer_slot_free(self: WorldDirector) -> bool:
        """The merchants of the base never take the place of a wanderer, only of each other."""
        visitors = [n for n in self.active_roles if n not in self._residents]
        return self._visitor_slot_free() or (
            all(n in HOME_MERCHANTS for n in visitors) and len(visitors) < self.settings.special_hard_cap
        )
