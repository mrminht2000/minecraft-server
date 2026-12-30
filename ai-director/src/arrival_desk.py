"""How an outlaw really meets the player he comes for.

He appears 45 to 80 blocks away. He used to wait there until somebody came within 22 blocks: a player on the way never saw
him, and still the twenty minutes until the next one began anew. Now he appears ahead of a walking player, walks up to him,
and when they miss each other he goes and the next one comes soon.
"""

from __future__ import annotations

import logging
import math
import time
from typing import TYPE_CHECKING

from .guardrails import sanitize_player

if TYPE_CHECKING:
    from .world_director import ActiveRoamingNpc, WorldDirector

log = logging.getLogger("mc1.arrival")

TEN_PACES = 10.0            # what every outlaw says: closer than that is a challenge
WALKING = 1.5               # blocks a second from which on a player has a direction
TOO_FAST = 9.0              # gliding or on a fast horse: nobody could walk up to him
LOST_AT = 110.0             # blocks between them
LOST_SEC = 15.0
NEVER_MET_SEC = 120.0
AGAIN_SEC = 60.0            # until the next one after two who missed each other
MISSES = 4                  # in a row; then the full wait
_CLOSE_IN_SEC = 12.0        # so long he still comes nearer after his greeting
_AHEAD_SEC = 5.0            # his arrival takes about that long


class ArrivalDeskMixin:
    """Mixed into WorldDirector."""

    def _init_arrivals(self: WorldDirector) -> None:
        self._strides: dict[str, tuple[float, float, str, float, float, float]] = {}  # player -> x, z, world, time, speed x, speed z
        self._missed: dict[str, int] = {}

    def _note_strides(self: WorldDirector, now: float) -> None:
        """Which way everybody walks, smoothed over a few seconds."""
        for p, (x, _, z, dim) in self.player_positions.items():
            old = self._strides.get(p.lower())
            if old is None or old[2] != dim or now - old[3] > 30.0:
                self._strides[p.lower()] = (x, z, dim, now, 0.0, 0.0)
                continue
            dt = now - old[3]
            if dt < 1.0:
                continue
            vx, vz = (x - old[0]) / dt, (z - old[1]) / dt
            if math.hypot(vx, vz) > 60.0:  # a teleport is no direction
                vx = vz = 0.0
            self._strides[p.lower()] = (x, z, dim, now, (old[4] + vx) / 2, (old[5] + vz) / 2)

    def _stride(self: WorldDirector, player: str) -> tuple[float, float]:
        s = self._strides.get(player.lower())
        return (s[4], s[5]) if s else (0.0, 0.0)

    def _is_too_fast(self: WorldDirector, player: str) -> bool:
        return math.hypot(*self._stride(player)) > TOO_FAST

    def _way_ahead(self: WorldDirector, player: str) -> tuple[float, float, float] | None:
        """(direction, blocks ahead x, blocks ahead z) of a walking player; None for one who stays."""
        vx, vz = self._stride(player)
        if math.hypot(vx, vz) < WALKING:
            return None
        return math.atan2(vz, vx), vx * _AHEAD_SEC, vz * _AHEAD_SEC

    async def _sets_out(self: WorldDirector, active: ActiveRoamingNpc, player: str) -> None:
        """He knows whom he came for."""
        if active.is_bandit and active.stance == "warning":
            active.came_for = player
            active.follows = (await self.rcon.command(f"humanai quarry {active.mc_name} {sanitize_player(player)}") or "").startswith("QUARRY")

    async def _stops_following(self: WorldDirector, active: ActiveRoamingNpc, player: str, dist: float, now: float) -> None:
        """He has greeted and come near: from here on it is the player's choice to stay or to walk off."""
        self._missed.pop(active.came_for.lower(), None)
        if active.follows and (dist <= TEN_PACES or now - active.warned_at.get(player, now) >= _CLOSE_IN_SEC):
            active.follows = False
            await self.rcon.command(f"humanai quarry {active.mc_name} none")

    async def _missed_each_other(self: WorldDirector, active: ActiveRoamingNpc, now: float) -> bool:
        """True when he was sent home because they never met."""
        if not active.came_for or active.stance != "warning" or active.warned_players or active.trial_id:
            return False
        pos = self.player_positions.get(active.came_for)
        far = pos is None or pos[3] != active.dimension or self._dist(pos[:3], (active.x, active.y, active.z)) > LOST_AT
        active.lost_since = (active.lost_since or now) if far else 0.0
        if not (far and now - active.lost_since >= LOST_SEC) and now - active.spawned_at < NEVER_MET_SEC:
            return False
        player = active.came_for
        self.active_roaming.pop(active.npc_id, None)
        await self._despawn_roaming(active)
        for mate in self._mates_of(active):
            self.active_roaming.pop(mate.npc_id, None)
            await self._despawn_roaming(mate)
        n = self._missed[player.lower()] = self._missed.get(player.lower(), 0) + 1
        if n <= MISSES:
            self._shorten_wait(player, now, AGAIN_SEC)
            self.npc_last_spawned_at.pop(active.npc_id, None)
        else:
            self._missed.pop(player.lower(), None)
        await self._persist_spawn_clocks(now)
        log.info("'%s' and %s missed each other (%d in a row, far=%s): %s", active.npc_id, player, n, far, "again soon" if n <= MISSES else "full wait")
        return True

    def _shorten_wait(self: WorldDirector, player: str, now: float, seconds: float) -> None:
        """The next outlaw may come in so many seconds, whatever grudges and friendships do to the interval."""
        for member in self._cluster_members_for(player):
            self.roaming_spawn_times[member.lower()] = now - 1.5 * self.settings.roaming_spawn_interval_sec
            self.roaming_retry_after[member.lower()] = now + seconds

    def _somebody_close(self: WorldDirector, active: ActiveRoamingNpc) -> bool:
        return any(at[3] == active.dimension and self._dist(at[:3], (active.x, active.y, active.z)) <= TEN_PACES for at in self.player_positions.values())

    async def _stands_too_close(self: WorldDirector, player: str, dist: float, waited: float, patience: float, reach: float) -> bool:
        """Close by for as long as his patience lasts, or within ten paces for twice as long."""
        if not (dist <= reach and waited >= patience or dist <= TEN_PACES and waited >= 2 * patience):
            return False
        protected, why = await self._is_player_protected_from_pvp_spawn(player, time.time())
        return not protected or why == "join_grace"  # that one only keeps new outlaws from coming

    async def _outlaw_report(self: WorldDirector, player: str) -> str:
        """`!npc pvp`: when the next outlaw may come, and what keeps him away."""
        now = time.time()
        protected, reason = await self._is_player_protected_from_pvp_spawn(player, now)
        pos = self.player_positions.get(player)
        here = [f"{a.display_name} ({round(self._dist(pos[:3], (a.x, a.y, a.z)))} blocks)" for a in self.active_roaming.values()
                if pos and a.is_bandit and a.dimension == pos[3]]
        last = self._group_recent_clock(self._cluster_members_for(player), self.roaming_spawn_times)
        wait = max(0.0, last + self.settings.roaming_spawn_interval_sec - now) if last else 0.0
        why = (
            self._msg("pvp_why_protected", reason=reason.split("(")[0].replace("_", " ")) if protected
            else self._msg("pvp_why_bell") if await self._is_player_near_bell(player, now)
            else self._msg("pvp_why_deep") if pos and pos[3] == "minecraft:overworld" and pos[1] < 52.0
            else self._msg("pvp_why_fast") if self._is_too_fast(player)
            else self._msg("pvp_why_none")
        )
        lines = [self._msg("pvp_next", time=self._companion_span(wait)) if wait else self._msg("pvp_next_now"), why]
        lines.append(self._msg("pvp_kit", points=round(await self.player_power(player))))
        return "\n".join([*lines, self._msg("pvp_here", names=", ".join(here))] if here else lines)
