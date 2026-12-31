"""Play together or apart: one switch for everything that ties an NPC to one player.

Together (MC1_PLAY_TOGETHER, on unless told otherwise) every hired NPC serves all players: anybody gives orders, shows
chests, takes Dorin caving and lets Odette move villagers. Apart, each player has his own. In both, only the player who
hired an NPC, or an operator, ends the contract, and what is left is his.
Quests, reputation, ranks and Kestrel's trips are always each player's own.
"""

from __future__ import annotations

import logging
import re
import struct
import uuid
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from .guardrails import sanitize_player
from .log_watcher import LogEvent
from .server_files import operator_uuids

if TYPE_CHECKING:
    from .world_director import WorldDirector

log = logging.getLogger("mc1.together")

# What a hired worker has to say about his work: for whoever is there when his employer is not
_CREW_NEWS = {
    "worker_low_pay", "worker_produce_full", "worker_stop_reason", "odette_paybox_full", "odette_stop_reason",
    "dorin_stop_reason", "dorin_torch_missing", "dorin_ore_exposed", "odette_move",
}


class TogetherMixin:
    """Mixed into WorldDirector."""

    async def _load_together(self: WorldDirector) -> None:
        """What an operator chose last goes before the setting."""
        chosen = await self.memory.get_kv("play_together")
        if chosen is not None:
            self.together = bool(chosen)

    async def _is_op(self: WorldDirector, player: str) -> bool:
        """Named in OPS_USERS, or operator on the server under the UUID he plays with right now. In doubt he is none."""
        if player.lower() in {u.lower() for u in self.settings.ops_users}:
            return True
        ops = operator_uuids(self.settings.mc_data_dir)
        if not ops:
            return False
        try:
            p = sanitize_player(player)
            reply = await self.rcon.command(f"data get entity {p} UUID") or ""
            # With his name in it: the server sometimes hands out the reply to another command
            got = re.fullmatch(rf"(?i:(?:.*[^\w.+-])?{re.escape(p)}(?:[^\w.+-].*)?) has the following entity data: \[I; (-?\d+), (-?\d+), (-?\d+), (-?\d+)\]", reply.strip())
            return bool(got) and uuid.UUID(bytes=struct.pack(">4i", *map(int, got.groups()))) in ops
        except Exception as exc:  # noqa: BLE001
            log.info("Nobody could say whether %r is an operator: %s", player, exc)
            return False

    async def _handle_together(self: WorldDirector, player: str, lower: str) -> bool:
        """`!npc together [on|off]`: everybody may ask, operators change it, at once and for good."""
        words = lower.split()
        if words[:2] != ["!npc", "together"]:
            return False
        if words[2:] in (["on"], ["off"]):
            if not await self._is_op(player):
                await self.rcon.system_notice(player, self._msg("together_ops_only"), "red")
                return True
            wanted = words[2] == "on"
            reply = await self.rcon.command(f"humanai together {str(wanted).lower()}") or ""
            if not reply.startswith("TOGETHER"):
                await self.rcon.system_notice(player, self._msg("together_failed"), "red")
                return True
            self.together = wanted
            await self.memory.set_kv("play_together", wanted)
        await self.rcon.system_notice(player, self._msg("together_on" if self.together else "together_off"), "gold")
        return True

    async def _may_end(self: WorldDirector, hirer: str, player: str) -> bool:
        return hirer.lower() == player.lower() or await self._is_op(player)

    # ------------------------------------------------------------------ Bram

    def _bram_boss(self: WorldDirector, player: str) -> str:
        """Whose contract Bram works under for this player: his own, or among friends the one there is. "" for none."""
        key = player.lower()
        return key if key in self.active_builders else next(iter(self.active_builders), "") if self.together else ""

    def _job_boss(self: WorldDirector, job_owner: str) -> str:
        """The contract under which this player's job runs; "" when it is there no more."""
        if key := next((k for k, info in self.active_builders.items() if info.get("job_by") == job_owner), ""):
            return key
        return job_owner if job_owner in self.active_builders else ""

    # ------------------------------------------------------------------ news

    def _crew_hears(self: WorldDirector, employer: str, contract_id: str) -> list[str]:
        """Who hears a worker's news: his employer and who gave the last order; when both are away, everybody."""
        wanted = {employer.lower(), self._crew_spoke.get(contract_id, "")}
        return [p for p in self.online_players if p.lower() in wanted] or list(self.online_players)

    async def _handle_worker_event(self: WorldDirector, ev: LogEvent) -> bool:
        if not self.together or ev.kind not in _CREW_NEWS:
            return await self._worker_event(ev)
        wid = ev.text.split("|")[0].strip().lower()
        hears = self._crew_hears(ev.player, f"{self._worker_char(wid).get('worker_type', wid)}-{ev.player.lower()}")
        for player in hears or [ev.player]:  # nobody is there: kept for the employer, as always
            await self._worker_event(replace(ev, player=player))
        return True

    @staticmethod
    def _end_job(info: dict[str, Any]) -> tuple[int | None, str]:
        """Forgets the job of this contract. Returns its fee, None when there was none, and who paid when not the employer."""
        info.pop("job_by", None)
        return info.pop("job_fee", None), str(info.pop("job_payer", ""))
