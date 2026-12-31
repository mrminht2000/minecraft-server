"""Brawls: some players and their hired fighters against as many outlaws, each equipped like the player it is dealt to.

One player calls it at Valen, Orin or God, or with `!brawl`; for 45 seconds the others say "join". It can be fought as
often as they like, the prize comes once a day. What must survive a restart (who still has to be paid, which NPCs have
to go) lives in one KV entry.
"""

from __future__ import annotations

import logging
import math
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

from .combat_harness import inspect_player_gear
from .guardrails import sanitize_player
from .personality import is_guild_traitor
from .trial_desk import _ANYWAY, _CHASE_REACH, _FIELD_RADIUS, _plain
from .worker_chat import is_asking, is_declining

log = logging.getLogger("mc1.brawl")

SIGN_UP_SEC = 45.0
BRAWL_SEC = 900.0
JOIN_REACH = 48.0
LEFT_GRACE_SEC = 10.0
MAX_FOES = 8  # more than walk around otherwise, as long as the server has time to spare
CALM_MSPT = 30.0
BRAWL_SHARE = 1.1  # strength of each foe; 1.0 = by the formula it alone holds its player to the target of its group. At 0.9 without a boss two people won 43 of 46, at 1.25 with one 6 of 25
ID = "brawl_"  # squad and trial ids: the mod gives these foes no extra health for company (SquadPolicy.BRAWL), the sides are even already
_STATE = "brawls"

ROLES: dict[str, tuple[str, ...]] = {
    "boss": ("kaelen", "ignis", "valkyr", "malrec"),
    "front": ("vanguard", "riven", "corvus", "zahir", "bjorn", "malakor", "thalassa", "talon", "brute"),
    "ranged": ("vexia", "duskshot", "kiana"),
    "healer": ("acolyte", "doc"),
    "caster": ("morrigan", "sylas"),
}
_TEAM = ("boss", "ranged", "healer", "front", "caster", "front", "ranged", "boss")  # from three foes on, as many as are needed
_HOSTS = {"valen": "valen", "orin": "orin", "god": "god_aetherion", "aetherion": "god_aetherion"}
_HOST_REACH = 16.0

_BRAWL = r"(?:brawls?|(?:team|group) (?:fight|battle)|loan chien|hon chien)"
_ORDER = re.compile(
    rf"\b(?:start|begin|open|call|hold|want|have|do|join|sign (?:me |us )?up|register|bat dau|mo|muon|goi|dang ky|danh|dau)\s+(?:\w+\s+){{0,4}}?{_BRAWL}\b"
    rf"|^(?:(?:valen|orin|god|aetherion|please|cho|xin|a|an) )*{_BRAWL}(?: (?:please|now|here|anyway|di|nao|o day|ngay))*$"
)
_JOIN = re.compile(r"^(?:i |we |me |toi |minh |cho (?:toi|minh) )?(?:join|im in|i m in|count me in|sign me up|tham gia|vao|dang ky)(?: (?:in|the|this|too|you|now|with|di|voi|nhe|luon|brawl|loan chien))*$")
_GO = re.compile(r"^(?:go|ready|start|begin|we are ready|lets go|let s go|bat dau|danh|san sang|di)(?: (?:now|brawl|the|di|thoi|luon|nao))*$")
_CANCEL = re.compile(r"^(?:cancel|stop|call it off|never mind|huy|thoi|bo di)(?: (?:it|the|brawl|di|loan chien))*$")


@dataclass
class SignUp:
    opener: str
    host: str
    dimension: str
    place: tuple[float, float, float]
    players: list[str]
    closes_at: float
    accepted: bool  # a home close by is fine with him


@dataclass
class Brawl:
    brawl_id: str
    players: list[str]
    allies: int
    dimension: str
    place: tuple[float, float, float]
    remaining: set[str]
    started_at: float
    total: int = 0
    beaten: int = 0  # those who fell, not those who walked off
    out: set[str] = field(default_factory=set)  # lower-case names: fell or left
    left: set[str] = field(default_factory=set)  # of these, who walked off: no share of the prize
    away_since: dict[str, float] = field(default_factory=dict)
    empty_since: float = 0.0
    opening: bool = True

    @property
    def player(self) -> str:
        return self.players[0]


def brawl_prize(foes: int) -> list[tuple[str, int, str]]:
    """What each player wins. Netherite and the Heavy Core are for trials alone."""
    prize = [("minecraft:emerald", 4 + 2 * foes, f"{4 + 2 * foes}x Emerald"), ("minecraft:golden_apple", max(1, foes // 2), f"{max(1, foes // 2)}x Golden Apple")]
    return prize + ([("minecraft:diamond", foes // 2, f"{foes // 2}x Diamond")] if foes >= 3 else [])


def weapon_of(cfg: dict[str, Any]) -> str:
    """What he fights with, for a mixed team."""
    style = str(cfg.get("combat_style", ""))
    if style in {"archer", "cleric", "hexblade", "smasher"}:
        return style
    return str(cfg.get("equipment", {}).get("mainhand", "")).partition("[")[0].rpartition(":")[2].rpartition("_")[2]


def pick_team(size: int, free: set[str], cfgs: dict[str, dict[str, Any]], rng: random.Random | None = None) -> list[str]:
    """As many foes as wanted, or as many as are free: by role, and with different weapons as long as there are some."""
    rng = rng or random.Random()
    roles = {1: (rng.choice(("front", "ranged", "caster")),), 2: ("boss", rng.choice(("front", "ranged", "caster")))}.get(size, _TEAM[:size])
    out: list[str] = []
    known = {n for ids in ROLES.values() for n in ids}
    for role in roles:
        left = [n for n in ROLES[role] if n in free and n not in out] or sorted((free & known) - set(out))
        if not left:
            break
        seen = {weapon_of(cfgs[n]) for n in out}
        out.append(rng.choice([n for n in left if weapon_of(cfgs[n]) not in seen] or left))
    return out


class BrawlMixin:
    """Mixed into WorldDirector, next to TrialDeskMixin, whose ground check, opener and arena it uses."""

    def _init_brawl_desk(self: Any) -> None:
        self.brawl_signups: dict[str, SignUp] = {}  # opener (lower case)
        self.active_brawls: dict[str, Brawl] = {}
        self._brawl_state: dict[str, Any] = {"foes": [], "pay": {}, "rest": []}

    async def _load_brawl_desk(self: Any) -> None:
        """After a restart nobody leads those foes any more: they go. Who had won is paid now."""
        saved = await self.memory.get_kv(_STATE) or {}
        self._brawl_state = {"foes": list(saved.get("foes", [])), "pay": dict(saved.get("pay", {})), "rest": list(saved.get("rest", []))}
        for nid in self._brawl_state["foes"]:
            if nid in self.roaming_cfgs:
                mc = self._foe_name(nid)
                await self.rcon.command(f"humanai detach {mc}")
                await self.rcon.command(f"player {mc} kill")
        if self._brawl_state["foes"]:
            await self._sweep_minions()
            await self._note_brawl_foes()
        await self._pay_brawls()

    async def _note_brawl_foes(self: Any) -> None:
        self._brawl_state["foes"] = sorted(n for b in self.active_brawls.values() for n in b.remaining)
        await self.memory.set_kv(_STATE, self._brawl_state)

    async def _park_brawls(self: Any) -> None:
        """The NPCs are being switched off."""
        self.brawl_signups.clear()
        self.active_brawls.clear()
        await self._note_brawl_foes()

    # ------------------------------------------------------------------ who is where

    def _brawl_of(self: Any, player: str) -> Brawl | None:
        low = player.lower()
        return next((b for b in self.active_brawls.values() if low in {p.lower() for p in b.players} - b.out), None)

    def _signup_of(self: Any, player: str) -> SignUp | None:
        low = player.lower()
        return next((s for s in self.brawl_signups.values() if low in {p.lower() for p in s.players}), None)

    def _brawl_status(self: Any, player: str) -> str:
        if b := self._brawl_of(player):
            left = max(1, math.ceil((b.started_at + BRAWL_SEC - time.time()) / 60))
            return self._msg("brawl_progress", count=b.total - len(b.remaining), n=b.total, time="1 minute" if left == 1 else f"{left} minutes")
        if s := self._signup_of(player):
            return self._msg("brawl_waiting", n=len(s.players), sec=max(1, round(s.closes_at - time.time())))
        return ""

    def _brawl_host(self: Any, player: str, message: str) -> str:
        """The one it is said to: named, or standing right here. "" when nobody is meant."""
        words = re.findall(r"@?\w+", message.lower())
        named = next((h for w in words if (h := _HOSTS.get(w.lstrip("@"))) and (h == "god_aetherion" or h in self.role_cfgs)), "")
        if named or any(w.startswith("@") for w in words):
            return named
        pos = self.player_positions.get(player)
        near = [n for n in ("valen", "orin") if pos and self._host_is_near(n, pos)]
        return near[0] if near else ""

    def _host_is_near(self: Any, host: str, pos: tuple[float, float, float, str]) -> bool:
        there = self.active_roles.get(host)
        return bool(there) and there.dimension == pos[3] and self._dist(pos[:3], (there.x, there.y, there.z)) <= _HOST_REACH

    # ------------------------------------------------------------------ words

    async def _brawl_talk(self: Any, player: str, message: str) -> bool:
        """An order, a question or an answer about a brawl. True when it was one."""
        plain, low = _plain(message), player.lower()
        if message.strip().lower().split()[:1] == ["!brawl"]:
            word = plain.partition(" ")[2]
            if not word or _ANYWAY.search(word):
                await self.open_brawl(player, "", bool(word))
            elif not await self._brawl_answer(player, word):
                await self.rcon.send_lines(sanitize_player(player), self._msg("brawl_explained").splitlines())
            return True
        tags = set(re.findall(r"@(\w+)", message.lower()))
        if tags - set(_HOSTS):
            return False
        if self.brawl_signups:
            words = " ".join(w for w in plain.split() if w not in _HOSTS)
            mine = self.brawl_signups.get(low)
            # Another NPC may have asked him something meanwhile: that "cancel" is for that one
            free = bool(mine) and self._asked_last_at.get(low, 0.0) <= mine.closes_at - SIGN_UP_SEC
            if (free or _JOIN.match(words)) and await self._brawl_answer(player, words):
                return True
        if re.search(rf"\b{_BRAWL}\b", plain) and (host := self._brawl_host(player, message)):
            if host == "valen" and is_guild_traitor(await self.memory.get_reputation(player)):
                return False  # he has other words for him
            if is_declining(message):
                return False
            if is_asking(message):
                await self._opener_says(host, player, self._msg("brawl_explained"))
                return True
            if _ORDER.search(plain):
                pos = self.player_positions.get(player)
                if host != "god_aetherion" and not (pos and self._host_is_near(host, pos)):
                    await self.rcon.system_notice(player, self._msg("brawl_host_absent", npc=str(self.role_cfgs[host].get("mc_name", host))), "yellow")
                    return True
                await self.open_brawl(player, host, bool(_ANYWAY.search(plain)))
                return True
        return False

    async def _brawl_answer(self: Any, player: str, words: str) -> bool:
        mine = self.brawl_signups.get(player.lower())
        if _JOIN.match(words):
            return await self._join_brawl(player)
        if mine and _CANCEL.match(words):
            del self.brawl_signups[mine.opener.lower()]
            await self._tell_brawlers(mine.players, self._msg("brawl_cancelled"), "yellow")
            return True
        if mine and _GO.match(words):
            await self._begin_brawl(mine)
            return True
        return False

    async def _tell_brawlers(self: Any, players: list[str], text: str, color: str = "gold") -> None:
        for p in players:
            await self.rcon.system_notice(p, text, color)

    def _brawl_refusal(self: Any, player: str) -> str:
        if self._brawl_of(player):
            return self._msg("brawl_in_fight")
        return self._msg("brawl_busy") if self._trial_of(player) or self._spar_of(player) else ""

    async def open_brawl(self: Any, player: str, host: str, accepted: bool) -> None:
        p = sanitize_player(player)
        if self._spawn_suppressed:
            return
        if refusal := self._brawl_refusal(p):
            await self._opener_says(host, p, refusal)
            return
        if s := self._signup_of(p):
            await self.rcon.system_notice(p, self._msg("brawl_waiting", n=len(s.players), sec=max(1, round(s.closes_at - time.time()))), "gold")
            return
        pos = await self.get_player_pos(p)
        if not pos:
            await self._opener_says(host, p, self._msg("trial_unseen"))
            return
        near = next((s for s in self.brawl_signups.values() if s.dimension == pos[3] and self._dist(s.place, pos[:3]) <= JOIN_REACH), None)
        if near:
            await self._opener_says(host, p, self._msg("brawl_other_open", player=near.opener))
            return
        if problem := await self._ground_problem(pos[:3], pos[3], accepted=accepted):
            await self._opener_says(host, p, problem)
            return
        self.brawl_signups[p.lower()] = SignUp(p, host, pos[3], tuple(pos[:3]), [p], time.time() + SIGN_UP_SEC, accepted)
        await self.rcon.system_notice_near(p, int(JOIN_REACH), self._msg("brawl_opens", player=p, sec=int(SIGN_UP_SEC)), "gold")
        await self.rcon.command(f"execute at {p} run playsound minecraft:block.bell.use master @a[distance=..48] ~ ~ ~ 1.0 0.8")

    async def _join_brawl(self: Any, player: str) -> bool:
        p = sanitize_player(player)
        if self._signup_of(p):
            await self.rcon.system_notice(p, self._brawl_status(p), "gold")
            return True
        pos = await self.get_player_pos(p)
        s = next((s for s in self.brawl_signups.values() if pos and s.dimension == pos[3] and self._dist(s.place, pos[:3]) <= JOIN_REACH), None)
        if not s:
            return False  # "join" was meant for somebody else
        if refusal := self._brawl_refusal(p):
            await self.rcon.system_notice(p, refusal, "yellow")
        elif len(s.players) >= MAX_FOES:
            await self.rcon.system_notice(p, self._msg("brawl_full"), "yellow")
        else:
            s.players.append(p)
            await self._tell_brawlers(s.players, self._msg("brawl_joined", player=p, n=len(s.players)))
        return True

    # ------------------------------------------------------------------ the fight

    async def _brawl_allies(self: Any, s: SignUp) -> int:
        """Hired fighters who are here and were not told to stay out of fights. Among friends they fight for everybody."""
        mine, n = {p.lower() for p in s.players}, 0
        for a in self.active_roaming.values():
            if not a.is_companion or a.dimension != s.dimension or not (self.together or a.owner_player.lower() in mine):
                continue
            at = await self.get_roaming_pos(a)
            n += bool(at) and self._dist(s.place, at) <= JOIN_REACH and self._tactic_of(a.owner_player, a.npc_id) != "evade"
        return n

    def _free_for_brawl(self: Any) -> set[str]:
        event = self.active_world_event
        return {
            n for ids in ROLES.values() for n in ids
            if n in self.roaming_cfgs and not self._awaited_in_trial(n) and not (event and n in event.ambusher_ids)
            and not ((a := self.active_roaming.get(n)) and (a.trial_id or a.squad_id or a.spar_player or a.is_companion or a.stance not in {"warning", "friendly"}))
        }

    def _brawl_cap(self: Any) -> int:
        calm = self._latest_mspt is None or self._latest_mspt <= CALM_MSPT
        return max(self.settings.roaming_hard_cap, MAX_FOES) if calm else self.settings.roaming_hard_cap

    def _brawl_room(self: Any) -> int:
        """How many foes fit: idle outlaws make room, those in a fight do not."""
        busy = sum(1 for a in self.active_roaming.values() if not a.is_companion and (a.trial_id or a.squad_id or a.stance == "hostile"))
        return min(MAX_FOES, self._brawl_cap() - busy)

    async def _begin_brawl(self: Any, s: SignUp) -> None:
        async with self._trial_lock:
            if self.brawl_signups.pop(s.opener.lower(), None) is s and not self._spawn_suppressed:
                await self._begin_brawl_locked(s)

    async def _begin_brawl_locked(self: Any, s: SignUp) -> None:
        here = []
        for p in s.players:  # who walked off or went into another fight meanwhile does not count
            pos = await self.get_player_pos(p)
            if pos and pos[3] == s.dimension and self._dist(s.place, pos[:3]) <= JOIN_REACH and not self._brawl_refusal(p):
                here.append((p, tuple(pos[:3])))
        if not here:
            return
        s.players = [p for p, _ in here]
        s.place = here[0][1]
        if problem := await self._ground_problem(s.place, s.dimension, accepted=s.accepted):
            await self._tell_brawlers(s.players, problem, "yellow")
            return
        allies = await self._brawl_allies(s)
        wanted = len(here) + allies
        team = pick_team(max(0, min(wanted, self._brawl_room())), self._free_for_brawl(), self.roaming_cfgs)
        if not team or not await self._make_room_for(set(team), cap=self._brawl_cap()):
            await self._tell_brawlers(s.players, self._msg("brawl_none"), "yellow")
            return
        b = Brawl(f"{ID}{s.opener.lower()}_{int(time.time()) % 100000}", s.players, allies, s.dimension, s.place, set(team), time.time())
        self.active_brawls[b.brawl_id] = b
        await self._note_brawl_foes()  # before the first one comes: a crash now must not leave him behind
        await self._hold_ground(b, BRAWL_SEC + 60)
        for k, nid in enumerate(team):
            await self._bring_brawler(b, nid, *here[k % len(here)])
        b.opening = False
        if not b.remaining:
            await self._end_brawl(b, "brawl_no_ground")
            return
        b.total = len(b.remaining) + b.beaten
        names = [self._foe_name(n) for n in team if n in b.remaining]
        text = self._msg("brawl_begins", n=wanted, count=b.total, foes=f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else "".join(names))
        if b.total < wanted:
            text += "\n" + self._msg("brawl_short", count=b.total)
        prize = self._msg("brawl_prize_told", items=", ".join(label for _, _, label in brawl_prize(b.total)))
        for p in b.players:
            rests = await self._reward_rests(p, "brawl")
            await self.rcon.system_notice(p, f"{text}\n{self._msg('brawl_rests', time=rests) if rests else prize}", "gold")
        await self.rcon.command(f"execute at {b.player} run playsound minecraft:event.raid.horn master @a[distance=..48] ~ ~ ~ 0.9 0.8")
        log.info("Brawl %s: %s and %d hired against %s", b.brawl_id, ", ".join(b.players), allies, ", ".join(team))

    async def _bring_brawler(self: Any, b: Brawl, npc_id: str, player: str, at: tuple[float, float, float]) -> None:
        if there := self.active_roaming.pop(npc_id, None):
            await self._despawn_roaming(there)
        await self.player_power(player)  # what he wears now decides what his foe wears
        act = await self._spawn_adaptive_fake_player(
            player=player, cfg=self.roaming_cfgs[npc_id], dim=b.dimension, anchor=at, min_d=14, max_d=24,
            gear=await inspect_player_gear(self.rcon, player), forced_stance="hostile", squad_id=b.brawl_id, trial_id=b.brawl_id,
            ascension_tier=2, share=BRAWL_SHARE,
        )
        self._trial_fights[npc_id] = player.lower()  # changes no odds elsewhere
        if act and b.brawl_id not in self.active_brawls:  # it ended while this one was on the way
            self.active_roaming.pop(npc_id, None)
            await self._despawn_roaming(act)
            act = None
        if not act:
            b.remaining.discard(npc_id)

    async def _settle_brawl_foe(self: Any, b: Brawl, npc_id: str, *, left: bool) -> tuple[str, int, str] | None:
        """One foe is out, by whoever's hand: hired fighters count. Returns (notice, radius, winner) when that won the brawl."""
        if npc_id not in b.remaining:
            return None
        b.remaining.discard(npc_id)
        b.beaten += not left
        await self._note_brawl_foes()
        if b.opening:
            return None
        if b.remaining:
            for p in b.players:
                if p.lower() not in b.out:
                    await self.rcon.action_bar(p, self._brawl_status(p), "gold")
            return None
        if not b.beaten:
            await self._end_brawl(b, "brawl_withdrew")
            return None
        self.active_brawls.pop(b.brawl_id, None)
        await self._sweep_minions(b)
        await self._hold_ground(b, 0)
        return await self._win_brawl(b)

    async def _win_brawl(self: Any, b: Brawl) -> tuple[str, int, str]:
        """Who fell on the way has his share, who walked off has not."""
        winners = [p for p in b.players if p.lower() not in b.left]
        for p in winners:
            if rests := await self._reward_rests(p, "brawl"):
                await self.rcon.system_notice(p, self._msg("brawl_unpaid", time=rests), "yellow")
            else:
                self._brawl_state["pay"][p.lower()] = {"player": p, "n": b.total}
        await self._note_brawl_foes()  # the win and what it earned, in one entry
        await self._pay_brawls()
        await self.memory.log_world_event("brawl_won", f"{', '.join(winners)} won a brawl against {b.total} foes!", b.player)
        for p in winners:
            await self.rcon.command(f"execute at {p} run playsound minecraft:ui.toast.challenge_complete master {p} ~ ~ ~ 0.9 1.0")
        return self._msg("brawl_won", names=winners[0] if len(winners) == 1 else f"{winners[0]} and {len(winners) - 1} more", n=b.total), 64, b.player

    async def _pay_brawls(self: Any) -> None:
        """Each prize leaves the list in the same commit in which it is owed, so it is paid exactly once, also after a crash."""
        state = self._brawl_state
        for low, due in list(state["pay"].items()):
            prize = brawl_prize(int(due["n"]))
            del state["pay"][low]
            state["rest"].append(low)
            await self.memory.add_owed(due["player"], [(item, count) for item, count, _ in prize], kv={_STATE: state})
            await self._rest_brawlers()
            await self.rcon.system_notice(due["player"], self._msg("brawl_prize", items=", ".join(label for _, _, label in prize)), "gold")
            await self._deliver_owed_items(due["player"] if due["player"] in self.online_players else "")
        await self._rest_brawlers()

    async def _rest_brawlers(self: Any) -> None:
        """Who was paid waits a day; noted until that is written down as well."""
        for low in self._brawl_state["rest"]:
            await self.memory.set_cooldown(f"trial:{low}:brawl", max(1, int(self.settings.trial_cooldown_sec)))
        if self._brawl_state["rest"]:
            self._brawl_state["rest"] = []
            await self.memory.set_kv(_STATE, self._brawl_state)

    async def _end_brawl(self: Any, b: Brawl, key: str) -> None:
        """Nobody won: the foes go."""
        if self.active_brawls.pop(b.brawl_id, None) is None:
            return
        await self._tell_brawlers(b.players, self._msg(key), "red")
        for nid in list(b.remaining):
            act = self.active_roaming.get(nid)
            if act and act.trial_id == b.brawl_id:
                self.active_roaming.pop(nid, None)
                await self._despawn_roaming(act)
        await self._sweep_minions(b)
        await self._hold_ground(b, 0)
        await self._note_brawl_foes()

    async def _brawler_out(self: Any, player: str, *, left: bool) -> None:
        """He fell or walked off. The brawl goes on as long as one of them stands."""
        b = self._brawl_of(player)
        if not b:
            return
        b.out.add(player.lower())
        if left:
            b.left.add(player.lower())
        stand = len(b.players) - len(b.out)
        await self._tell_brawlers(b.players, self._msg("brawl_left" if left else "brawl_fell", player=player, n=stand), "yellow")
        if not stand:
            await self._end_brawl(b, "brawl_lost")

    async def _tick_brawls(self: Any, now: float) -> None:
        if self._trial_lock.locked():
            return
        for s in list(self.brawl_signups.values()):
            if now >= s.closes_at:
                await self._begin_brawl(s)
        for b in list(self.active_brawls.values()):
            if now - b.started_at >= BRAWL_SEC:
                await self._end_brawl(b, "brawl_over")
                continue
            foes = [a for a in self.active_roaming.values() if a.trial_id == b.brawl_id]
            if not foes:
                b.empty_since = b.empty_since or now
                if now - b.empty_since >= 30.0:
                    await self._end_brawl(b, "brawl_withdrew")
                continue
            b.empty_since = 0.0
            spots = {k.lower(): v for k, v in self.player_positions.items()}
            for p in [p for p in b.players if p.lower() not in b.out]:
                pos = spots.get(p.lower())
                near = pos and pos[3] == b.dimension and (
                    self._dist(pos[:3], b.place) <= _FIELD_RADIUS or any(self._dist(pos[:3], (a.x, a.y, a.z)) <= _CHASE_REACH for a in foes))
                if near:
                    b.away_since.pop(p.lower(), None)
                elif now - b.away_since.setdefault(p.lower(), now) >= LEFT_GRACE_SEC:
                    await self._brawler_out(p, left=True)
