"""Practice duels: a player spars with a PvP NPC of his choice, at five levels, and loses nothing by losing.

The mod keeps both alive, keeps everybody else out and gives the player back what he had. A server without that
command refuses the duel: it never runs unprotected.
"""

from __future__ import annotations

import logging
import re
import textwrap
from typing import TYPE_CHECKING, Any

from .combat_harness import PlayerGearProfile
from .guardrails import sanitize_player
from .worker_chat import (
    _ASKING, _clean, is_declining, is_doubtful, is_polite_request, is_question, is_stop_order, mentions, strip_tags,
)

if TYPE_CHECKING:
    from .log_watcher import LogEvent
    from .world_director import ActiveRoamingNpc

log = logging.getLogger("mc1.spar")

SPAR_COOLDOWN_SEC = 60
SPAR_LOST_SEC = 420.0  # the mod ends a duel after 5 minutes; past this its report got lost
_DEFAULT_LEVEL = 2
_NEAR = 28.0

_SPAR = re.compile(
    r"\b(?:spar|sparring|(?:practice|friendly|training) (?:duel|fight|match)|dau tap|tap dau|luyen dau|tap danh)\b"
)
# The words that may stand before it in an order. Anything else ("he was sparring") is just talk.
_LEAD = frozenset(
    "please hey hi hello ok okay yes now so well then come on let us s me lets i we d want wanna to would like love need wish "
    "start begin have do try a an some one more another quick again can could will you for ready valen archon sir lord captain "
    "ta toi minh em anh chung muon cho hay nao xin di bat dau cung giup ong oi ngai lai nua".split()
)
_YIELD = ("yield", "surrender", "give up", "i give in", "enough", "end the spar", "đầu hàng", "chịu thua", "dừng lại", "đủ rồi")


def yields_spar(message: str) -> bool:
    """ "enough", "stop", "chịu thua"; "I will never surrender" is only big talk."""
    return is_stop_order(message) or (mentions(message, *_YIELD) and not is_doubtful(message))


def parse_spar(message: str, names: dict[str, str]) -> tuple[str, str, int] | None:
    """("order" or "ask", NPC id or "", level) for a message about a practice duel, else None.

    `names`: every word that names an opponent -> NPC id. The level is not checked here.
    """
    plain = _clean(strip_tags(message))
    hit = _SPAR.search(plain)
    if not hit or is_declining(message):
        return None
    npc_id = next((names[w] for w in plain.split() if w in names), "")
    number = re.search(r"\b\d{1,9}\b", plain)
    level = int(number.group()) if number else _DEFAULT_LEVEL
    if is_doubtful(message) or _ASKING.search(plain) or (is_question(message) and not is_polite_request(message)):
        return "ask", npc_id, level
    lead = plain[: hit.start()].split()
    return ("order", npc_id, level) if all(w in _LEAD or w in names for w in lead) else None


class SparMixin:
    def _spar_names(self: Any) -> dict[str, str]:
        out: dict[str, str] = {}
        for cfg in self._foes():
            out[cfg["id"]] = out[str(cfg["mc_name"]).lower()] = cfg["id"]
        return out

    def _foes(self: Any) -> list[dict[str, Any]]:
        return [cfg for cfg in self.roaming_cfgs.values() if cfg.get("is_bandit", True)]

    def _spar_of(self: Any, player: str) -> ActiveRoamingNpc | None:
        low = player.lower()
        return next((a for a in self.active_roaming.values() if a.spar_player.lower() == low), None)

    async def _handle_spar_command(self: Any, player: str, args: list[str]) -> None:
        """`!spar`, `!spar garrett 3`, `!spar stop`."""
        if args and args[0] in {"stop", "end", "yield", "off"}:
            if self._spar_of(player):
                await self.rcon.command(f"humanai spar stop {sanitize_player(player)}")
            else:
                await self.rcon.system_notice(player, self._msg("spar_none"), "yellow")
            return
        names = self._spar_names()
        npc_id = next((names[a.lstrip("@")] for a in args if a.lstrip("@") in names), "")
        level = next((int(a) for a in args if re.fullmatch(r"[0-9]{1,9}", a)), _DEFAULT_LEVEL)
        await self.start_spar(player, npc_id, level)

    async def _spar_by_words(self: Any, player: str, message: str, cfg: dict[str, Any], default_npc: str = "") -> bool:
        """An order or a question about a practice duel, said to Valen or to a PvP NPC. True when it was one."""
        wish = parse_spar(message, self._spar_names())
        if wish is None:
            return False
        kind, npc_id, level = wish
        if kind == "order":
            await self.start_spar(player, npc_id or default_npc, level)
            return True
        host = str(cfg.get("mc_name", cfg["id"]))
        await self.rcon.npc_say(
            player, cfg["display_name"], cfg["title"], cfg["chat_color"],
            self._msg("spar_explained", npc=(self.roaming_cfgs.get(default_npc) or next(iter(self._foes()), {})).get("mc_name", "Garrett")), cfg["icon"],
            to_player=player, origin=host, bubble_host=host,
        )
        return True

    async def _talk_in_spar(self: Any, player: str, active: ActiveRoamingNpc, message: str) -> None:
        if active.spar_player.lower() == player.lower() and yields_spar(message):
            await self.rcon.command(f"humanai spar stop {sanitize_player(player)}")
            return
        await self._spar_say(active, player, "spar_banter")

    async def _spar_say(self: Any, active: ActiveRoamingNpc, player: str, key: str) -> None:
        cfg = self.roaming_cfgs[active.npc_id]
        await self.rcon.npc_say(
            player, cfg["display_name"], cfg["title"], cfg["chat_color"], self._msg(key, player=player), cfg["icon"],
            to_player=player, origin=active.mc_name, radius=32, bubble_host=active.mc_name,
        )

    async def start_spar(self: Any, player: str, npc_id: str, level: int) -> None:
        p = sanitize_player(player)
        if npc_id not in self._spar_names().values() or not 1 <= level <= 5:
            names = ", ".join(sorted(str(self.roaming_cfgs[n].get("mc_name", n)) for n in set(self._spar_names().values())))
            await self.rcon.send_lines(p, [self._msg("spar_help"), *textwrap.wrap(names, 88)])
            return
        async with self._trial_lock:
            refusal = await self._start_spar_locked(p, npc_id, level)
        if refusal:
            await self.rcon.system_notice(p, refusal, "yellow")

    async def _start_spar_locked(self: Any, p: str, npc_id: str, level: int) -> str:
        """Returns why there is no duel, or ""."""
        cfg = self.roaming_cfgs[npc_id]
        npc = cfg["display_name"]
        if self._spar_of(p):
            return self._msg("spar_already")
        if self._trial_of(p):
            return self._msg("ascension_active")
        if self._brawl_of(p):
            return self._msg("brawl_in_fight")
        rested, wait = await self.memory.check_cooldown(f"spar:{p.lower()}")
        if not rested:  # before the check: the last blows of that duel still count as a fight for a moment
            return self._msg("spar_cooldown", time=f"{max(1, wait)} seconds")
        ready = await self.rcon.command(f"humanai spar check {p}")
        if ready != "SPAR_READY":
            return self._spar_refusal(ready)
        pos = await self.get_player_pos(p)
        if not pos:
            return self._msg("spar_no_ground")

        there = self.active_roaming.get(npc_id)
        event = self.active_world_event
        if there and (there.stance == "hostile" or there.trial_id or there.squad_id or there.spar_player
                      or (event and npc_id in event.ambusher_ids)):
            return self._msg("ascension_busy", npc=npc)
        if there and there.stance == "warning" and p.lower() in {w.lower() for w in there.warned_players}:
            return self._msg("spar_unsettled", npc=npc)  # no way around a toll
        if there and (there.dimension != pos[3] or self._dist(pos[:3], (there.x, there.y, there.z)) > _NEAR):
            return self._msg("spar_elsewhere", npc=npc)
        if not await self._make_room_for({npc_id}):
            return self._msg("spar_crowded")
        if there:  # he stands right here: he steps back and returns with practice steel
            self.active_roaming.pop(npc_id, None)
            await self._despawn_roaming(there)

        active: ActiveRoamingNpc | None = None
        try:
            active = await self._spawn_adaptive_fake_player(
                player=p,
                cfg=cfg,
                dim=pos[3],
                anchor=pos[:3],
                min_d=8,
                max_d=14,
                # The level alone decides how strong he is, not what the player wears
                gear=PlayerGearProfile(level, False, False, False, False, False, False, 0, 0),
                forced_stance="friendly",
                ascension_tier=level if level >= 3 else 0,
                ignore_bell=True,
                spar_player=p,
            )
            if active is None:
                return self._msg("spar_no_ground")
            started = await self.rcon.command(f"humanai spar start {active.mc_name} {p}")
        except Exception as exc:  # noqa: BLE001
            log.warning("Practice duel of %s could not start: %s", p, exc)
            started = ""
        if started != "SPAR_STARTED" or active is None:
            if active is not None:
                self.active_roaming.pop(npc_id, None)
                await self._despawn_roaming(active)
            return self._spar_refusal(started)
        active.stance = "hostile"
        active.fight_target = p
        await self._spar_say(active, p, "spar_begins")
        return ""

    def _spar_refusal(self: Any, reply: str) -> str:
        reason = reply[4:] if reply.startswith("ERR ") else ""
        key = {"ground": "spar_ground", "in_combat": "spar_in_combat", "already": "spar_already", "gamemode": "spar_gamemode",
               "too_far": "spar_no_ground"}
        return self._msg(key.get(reason, "spar_unavailable"))

    async def _on_spar_end(self: Any, ev: LogEvent) -> None:
        bot_name, _, result = ev.text.partition("|")
        active = self._find_active_roaming_by_bot(bot_name)
        if active is None or active.spar_player.lower() != ev.player.lower():
            return
        if active.offered:
            await self._duel_ends(active, result)
            return
        self.active_roaming.pop(active.npc_id, None)
        await self.memory.set_cooldown(f"spar:{ev.player.lower()}", SPAR_COOLDOWN_SEC)
        key = {"WON": "spar_won", "LOST": "spar_lost"}.get(result, "spar_left")
        await self._spar_say(active, active.spar_player, key)
        await self._despawn_roaming(active)

    async def _tick_spar(self: Any, active: ActiveRoamingNpc, now: float) -> None:
        if now - active.spawned_at >= SPAR_LOST_SEC:
            self.active_roaming.pop(active.npc_id, None)
            await self._despawn_roaming(active)

    async def _end_spars_after_restart(self: Any) -> None:
        """A duel of the previous run has no director any more: end it and send its NPC home."""
        reply = await self.rcon.command("humanai spar stop")
        if not reply.startswith("SPAR_STOPPED "):
            return
        for bot in reply.split(" ", 1)[1].split(","):
            if self._find_roaming_cfg_by_bot(bot)[0]:
                await self.rcon.command(f"humanai detach {bot}")
                await self.rcon.command(f"player {bot} kill")
