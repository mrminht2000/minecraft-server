"""Ascension Trials I..V: waves, rest between them, the place, going on after a defeat, and the prize.

A trial that is lost or left waits ten minutes at the wave it had reached; the state lives in one KV entry, so a
restart of the director costs nobody his progress.
"""

from __future__ import annotations

import asyncio
import math
import re
import time
from dataclasses import dataclass, replace
from typing import Any, Container

from .combat_harness import inspect_player_gear
from .combat_power import TARGET_WIN, ratio_for
from .guardrails import sanitize_player
from .loot_and_combat import BEST_NEEDS, INSTEAD, NOTHING, Standing, ascension_rewards, get_entity_health
from .memory_store import normalize_fts_text
from .spawn_toggle import npc_operation
from .worker_chat import is_asking, is_consent, is_declining, is_refusal, is_trial_order, strip_tags

TRIAL_SEC = 1200.0
TRIAL_REMINDER_SEC = 180.0
TRIAL_WAITS_SEC = 600.0
TRIAL_REST_SEC = 20.0
_GROUND_RADIUS = 12  # what the opener looks at; the foes appear 14-24 blocks away
_FIELD_RADIUS = 64  # further away from the middle the player has left; no NPC changes a block in here
_AWAY_GRACE_SEC = 10.0
_CHASE_REACH = 40.0  # as long as a foe is this near, the fight goes on wherever it leads
TRIAL_GEAR_SEC = 86400
_SAVES = "trial_saves"
_ROMAN = ("", "I", "II", "III", "IV", "V")


@dataclass(frozen=True)
class Wave:
    foes: tuple[str, ...]
    late: str = ""  # joins when the first foe is at half health
    rest: float = 0.0  # seconds to breathe before this wave


TRIALS: dict[int, tuple[Wave, ...]] = {
    1: (Wave(("kaelen",)),),
    2: (Wave(("vanguard",), late="duskshot"),),
    3: (Wave(("vanguard",)), Wave(("duskshot", "acolyte"))),
    4: (Wave(("ignis",)), Wave(("valkyr",), rest=TRIAL_REST_SEC)),
    5: (Wave(("vanguard", "acolyte")), Wave(("malrec",), rest=TRIAL_REST_SEC)),
}
TRIAL_WIN = {1: 0.20, 2: 0.17, 3: 0.14, 4: 0.10, 5: 0.06}  # how often a fair player alone wins; the higher, the harder
# Strength of each foe there; 1.0 = by the formula it alone would hold him to TRIAL_WIN. Set by measured trials.
# Duskshot's looks high because the score counts his sword, not the bow he fights with.
TRIAL_SHARE: dict[int, dict[str, float]] = {
    1: {"kaelen": 0.88},
    2: {"vanguard": 0.50, "duskshot": 0.71},
    3: {"vanguard": 0.52, "duskshot": 0.75, "acolyte": 0.40},
    4: {"ignis": 0.56, "valkyr": 0.53},
    5: {"vanguard": 0.36, "acolyte": 0.36, "malrec": 0.75},
}

# One on one: each alone, 20 s of rest between. Measured apart: the golden apples are gone when the last one comes.
DUEL_SHARE: dict[int, dict[str, float]] = {
    2: {"vanguard": 0.44, "duskshot": 0.645},
    3: {"vanguard": 0.48, "duskshot": 0.69, "acolyte": 0.42},
    4: TRIAL_SHARE[4],  # these two never came together
    5: {"vanguard": 0.40, "acolyte": 0.40, "malrec": 0.75},
}

WAVES, DUEL, TOGETHER = "waves", "duel", "together"
_WAYS = (  # the first that matches: "all of them one by one" is one on one
    (DUEL, re.compile(
        r"\b(?:one (?:on|vs|versus) one|1 ?(?:on|vs?|versus|choi) ?1|one (?:at a time|by one)|duel(?: them)?|"
        r"(?:tung|lan luot) (?:nguoi|ten|dua)|(?:danh )?tay doi|mot choi mot|mot (?:doi|chong) mot)\b")),
    (TOGETHER, re.compile(r"\b(?:all (?:at once|together|of them)|(?:all )?at the same time|tat ca|cung (?:mot )?luc|mot luot)\b")),
    (WAVES, re.compile(r"\b(?:in )?(?:waves?|turns)\b|\b(?:luan phien|(?:theo|tung) dot)\b")),
)
_ANSWER_SEC = 60.0
_ANYWAY = re.compile(r"\b(?:anyway|regardless|cu mo|van mo|ke no|mac ke)\b")


def _plain(message: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", normalize_fts_text(message or "")).strip()


def trial_way(message: str) -> str:
    """How the player wants to fight, "" when he did not say."""
    plain = _plain(message)
    return next((way for way, words in _WAYS if words.search(plain)), "")


def trial_tier(message: str) -> int | None:
    """The trial he names; the ones of "1 vs 1" are no number of a trial."""
    plain = re.sub(r"\b1 ?(?:on|vs?|versus|choi) ?1\b", " ", _plain(message))
    m = re.search(r"\b([1-5])\b", plain)
    return int(m[1]) if m else None


def trial_plan(tier: int, way: str = WAVES, there: Container[str] | None = None) -> tuple[Wave, ...]:
    """`there`: the NPCs of this server. Who is not among them is left out; () when nobody is left."""
    plan = TRIALS[tier]
    if there is not None:
        plan = tuple(w for w in (_who_is_there(w, there) for w in plan) if w.foes)
    foes = [n for w in plan for n in (*w.foes, w.late) if n]
    if way == TOGETHER and foes:
        return (Wave(tuple(foes)),)
    if way == DUEL:
        return tuple(Wave((n,), rest=TRIAL_REST_SEC if k else 0.0) for k, n in enumerate(foes))
    return plan


def _who_is_there(wave: Wave, there: Container[str]) -> Wave:
    foes, late = tuple(n for n in wave.foes if n in there), wave.late if wave.late in there else ""
    return replace(wave, foes=foes, late=late) if foes or not late else replace(wave, foes=(late,), late="")


def foe_share(tier: int, npc_id: str, difficulty: str, way: str = WAVES) -> float:
    """`share` for build_loadout: it knows only the target of the NPC's own group, a trial has its own."""
    share = (DUEL_SHARE if way == DUEL and tier in DUEL_SHARE else TRIAL_SHARE)[tier][npc_id]
    return share * ratio_for(TRIAL_WIN[tier]) / ratio_for(TARGET_WIN[difficulty])


@dataclass
class ActiveAscensionTrial:
    trial_id: str
    player: str
    tier: int
    dimension: str
    remaining_npc_ids: set[str]
    started_at: float
    beaten: bool = False  # the player defeated at least one of this wave
    empty_since: float = 0.0
    total: int = 0
    reminded: bool = False
    plan: tuple[Wave, ...] = ()
    wave: int = 0
    late: str = ""
    next_at: float = 0.0  # resting until then
    way: str = WAVES
    place: tuple[float, float, float] | None = None
    away_since: float = 0.0
    standing: Standing | None = None  # the weakest kit he fought any of the foes with, and the best armour among them: they decide the prize

    @property
    def last_wave(self) -> bool:
        return self.wave + 1 >= len(self.plan)


class TrialDeskMixin:
    """Mixed into WorldDirector, which provides rcon, memory, settings, spawning and texts."""

    def _init_trial_desk(self: Any) -> None:
        self.active_trials: dict[str, ActiveAscensionTrial] = {}
        self._trial_lock = asyncio.Lock()
        self._trial_asked: dict[str, dict[str, Any]] = {}  # player (lower case) -> the order that still lacks its way
        self._trial_fights: dict[str, str] = {}  # npc_id -> player of its last trial; those fights change no odds elsewhere
        # player (lower case) -> {player, tier, wave, way, until}; until 0 = being fought, "won" = prize noted
        self._trial_saves: dict[str, dict[str, Any]] = {}

    async def _load_trial_desk(self: Any) -> None:
        """After a restart nobody leads the foes any more: they go, and the trial waits at its wave."""
        self._trial_saves = {
            k: s for k, s in dict(await self.memory.get_kv(_SAVES) or {}).items()
            if int(s.get("tier", 0)) in TRIALS and (s.get("won") or (
                s.get("way") in (WAVES, DUEL, TOGETHER) and int(s["wave"]) < len(self._trial_plan(int(s["tier"]), s["way"]))))
        }
        for key, save in list(self._trial_saves.items()):
            if save.get("won"):
                await self._finish_win(key, save)
            elif not save["until"]:
                for nid in {n for w in self._trial_plan(int(save["tier"]), WAVES) for n in (*w.foes, w.late) if n}:
                    mc = str(self.roaming_cfgs[nid].get("mc_name", nid.capitalize()))
                    await self.rcon.command(f"humanai detach {mc}")
                    await self.rcon.command(f"player {mc} kill")
                await self._sweep_minions()
                save.update(until=time.time() + TRIAL_WAITS_SEC, tell=True)
                await self._save_trials()

    async def _save_trials(self: Any) -> None:
        now = time.time()
        self._trial_saves = {k: s for k, s in self._trial_saves.items() if s.get("won") or not s["until"] or s["until"] > now}
        await self.memory.set_kv(_SAVES, self._trial_saves)

    async def _note_wave(self: Any, tr: ActiveAscensionTrial, until: float = 0.0) -> dict[str, Any]:
        if until:  # this wave starts again, so only the kit of the waves before it stays noted
            before = self._trial_saves.get(tr.player.lower(), {}).get("standing") or ()
            tr.standing = tuple(before) if len(before) == 3 else None
        save = {"player": tr.player, "tier": tr.tier, "wave": tr.wave, "way": tr.way, "until": until, "standing": tr.standing}
        self._trial_saves[tr.player.lower()] = save
        await self._save_trials()
        return save

    async def _park_trials(self: Any) -> None:
        """The NPCs are being switched off: every trial waits like a lost one."""
        for tr in list(self.active_trials.values()):
            await self._note_wave(tr, time.time() + TRIAL_WAITS_SEC)
        self.active_trials.clear()

    def _trial_plan(self: Any, tier: int, way: str) -> tuple[Wave, ...]:
        return trial_plan(tier, way, self.roaming_cfgs)

    def _next_trial(self: Any, highest: int) -> int:
        """The first one above that which has foes here, 0 when there is none."""
        return next((t for t in TRIALS if t > highest and self._trial_plan(t, WAVES)), 0)

    def _waiting_trial(self: Any, player: str) -> dict[str, Any] | None:
        save = self._trial_saves.get(player.lower())
        return save if save and not save.get("won") and save["until"] > time.time() else None

    # ------------------------------------------------------------------ words

    def _trial_of(self: Any, player: str) -> ActiveAscensionTrial | None:
        return next((tr for tr in self.active_trials.values() if tr.player.lower() == player.lower()), None)

    def _trial_status(self: Any, player: str) -> str:
        """How the trial of this player stands, also one that waits for him; "" without one."""
        tr = self._trial_of(player)
        if tr:
            return self._trial_text(tr, "ascension_progress")
        save = self._waiting_trial(player)
        return self._brawl_status(player) or (self._trial_waits_text(save) if save else "")

    def _trial_waits_text(self: Any, save: dict[str, Any]) -> str:
        plan = self._trial_plan(int(save["tier"]), save["way"])
        left = max(1, math.ceil((save["until"] - time.time()) / 60))
        return self._msg(
            "trial_waits", tier=_ROMAN[int(save["tier"])], wave=int(save["wave"]) + 1, waves=len(plan),
            foes=self._wave_names(plan[int(save["wave"])]), **self._step(save["way"]), time="1 minute" if left == 1 else f"{left} minutes",
        )

    def _trial_text(self: Any, tr: ActiveAscensionTrial, key: str) -> str:
        minutes = max(1, math.ceil((tr.started_at + TRIAL_SEC - time.time()) / 60))
        if tr.next_at:
            return self._msg("trial_next", sec=max(1, round(tr.next_at - time.time())), foes=self._wave_names(tr.plan[tr.wave]))
        return self._msg(
            key, down=tr.total - len(tr.remaining_npc_ids), total=tr.total, wave=tr.wave + 1, waves=max(1, len(tr.plan)),
            time="1 minute" if minutes == 1 else f"{minutes} minutes", **self._step(tr.way),
        )

    @staticmethod
    def _step(way: str) -> dict[str, str]:
        return {"step": "foe", "Step": "Foe"} if way == DUEL else {"step": "wave", "Step": "Wave"}

    def _wave_names(self: Any, wave: Wave) -> str:
        names = [self._foe_name(n) for n in wave.foes]
        text = f"{', '.join(names[:-1])} and {names[-1]}" if len(names) > 1 else names[0]
        return f"{text}, joined by {self._foe_name(wave.late)} at half health" if wave.late else text

    def _foe_name(self: Any, npc_id: str) -> str:
        return str(self.roaming_cfgs[npc_id].get("mc_name", npc_id.capitalize()))

    async def _opener_says(self: Any, host: str, player: str, text: str, color: str = "yellow") -> None:
        """The one who was asked answers: God, Valen or Orin; after `!trial` it is a plain notice."""
        cfg = self.god_cfg if host == "god_aetherion" else self.role_cfgs.get(host)
        if not cfg:
            await self.rcon.system_notice(player, text, color)
            return
        here = self.god_active if host == "god_aetherion" else host in self.active_roles
        mc = str(cfg.get("mc_name", host)) if here else None
        await self.rcon.npc_say(
            player, cfg["display_name"], cfg["title"], cfg["chat_color"], text, cfg["icon"],
            to_player=player, origin=mc, radius=32, bubble_host=mc,
        )

    # ------------------------------------------------------------------ opening

    @npc_operation
    async def start_ascension_trial(
        self: Any, player: str, requested_tier: int | None = None, *, message: str = "", host: str = ""
    ) -> None:
        async with self._trial_lock:
            await self._start_ascension_trial_locked(player, requested_tier, message=message, host=host)

    async def _start_ascension_trial_locked(
        self: Any, player: str, requested_tier: int | None = None, *, message: str = "", host: str = ""
    ) -> None:
        if self._spawn_suppressed:
            return
        p = sanitize_player(player)

        async def refuse(key: str, **kw: Any) -> None:
            await self._opener_says(host, p, self._msg(key, **kw))

        running = self._trial_of(p)
        if running:
            await self.rcon.system_notice(p, self._trial_text(running, "ascension_progress"), "yellow")
            return
        if self._spar_of(p):
            await refuse("spar_already")
            return
        if self._brawl_of(p):
            await refuse("brawl_in_fight")
            return
        pos = await self.get_player_pos(p) or await self.get_player_pos(p)
        if not pos:  # the server's answer got lost twice: better a word than silence
            await refuse("trial_unseen")
            return
        px, py, pz, dim = pos
        if dim not in {"minecraft:overworld", "minecraft:the_nether", "minecraft:the_end"}:
            return

        plain = _plain(message)
        way = trial_way(message)
        highest = int((await self.memory.get_ascension(p))["highest_tier"])
        save = self._waiting_trial(p)
        upcoming = self._next_trial(highest)
        tier = requested_tier or (int(save["tier"]) if save else upcoming or max((t for t in TRIALS if self._trial_plan(t, WAVES)), default=1))
        if tier > max(highest + 1, upcoming):
            await refuse("ascension_locked")
            return
        foes = [n for w in self._trial_plan(tier, DUEL) for n in w.foes]
        if not foes:
            await refuse("trial_no_foes")
            return
        if way == TOGETHER and len(foes) < 2:
            await refuse("trial_one_foe")
            return
        resumed = save if save and int(save["tier"]) == tier and way in ("", save["way"]) else None
        if not way and not resumed and len(foes) > 1:
            self._new_question(p)
            self._trial_asked[p.lower()] = {"tier": tier, "words": message, "host": host, "at": time.time()}
            # In IV the two never come together, so waves and one on one are the same there
            key = "trial_one_or_all" if self._trial_plan(tier, DUEL) == self._trial_plan(tier, WAVES) else "trial_which_way"
            await self._opener_says(host, p, self._msg(key, tier=_ROMAN[tier], foes=self._wave_names(Wave(tuple(foes)))) + self._friend_hint(tier))
            return
        way = resumed["way"] if resumed else way or WAVES
        plan = self._trial_plan(tier, way)
        wave = int(resumed["wave"]) if resumed else 0

        # Reject if any required challenger is already busy in another Trial, Squad, or Hostile fight!
        needed = {n for w in plan for n in (*w.foes, w.late) if n}
        for nid in needed:
            existing = self.active_roaming.get(nid)
            if existing and (existing.trial_id or existing.stance == "hostile" or existing.squad_id or existing.is_companion):
                await refuse("ascension_busy", npc=existing.display_name)
                return
        problem = await self._ground_problem((px, py, pz), dim, accepted=bool(_ANYWAY.search(plain)))
        if problem:
            await self._opener_says(host, p, problem)
            return
        if not await self._make_room_for(needed):
            await refuse("ascension_cap")
            return

        tr = ActiveAscensionTrial(
            trial_id=f"trial_{p.lower()}_{tier}", player=p, tier=tier, dimension=dim, remaining_npc_ids=set(),
            started_at=time.time(), plan=plan, wave=wave, way=way, place=(px, py, pz),
            standing=tuple(resumed["standing"]) if resumed and len(resumed.get("standing") or ()) == 3 else None,
        )
        self.active_trials[tr.trial_id] = tr
        await self._hold_ground(tr, TRIAL_SEC + 60)
        if resumed:
            text = self._msg("trial_resumed", tier=_ROMAN[tier], wave=wave + 1, waves=len(plan), foes=self._wave_names(plan[wave]), **self._step(way))
        elif rests := await self._reward_rests(p, tier):
            text = self._msg("trial_opens_unpaid", tier=_ROMAN[tier], foes=", then ".join(self._wave_names(w) for w in plan), time=rests)
        else:
            prize = ascension_rewards(p, tier, (await self.player_power(p), self._armor_look(p), self._armor_look(p)), way == TOGETHER)  # they dress like him
            text = self._msg(
                "trial_opens", tier=_ROMAN[tier], foes=", then ".join(self._wave_names(w) for w in plan),
                prize=", ".join(label for _, _, label in prize),
            )
            if INSTEAD in prize:
                text += "\n" + self._msg("trial_better_kit", points=round(BEST_NEEDS[0]))
        await self._opener_says(host, p, text + (self._friend_hint(tier) if way == TOGETHER else ""), "gold")
        if not await self._open_wave(tr):
            self.active_trials.pop(tr.trial_id, None)
            await self._hold_ground(tr, 0)
            await refuse("ascension_no_ground")
            return
        await self.rcon.command(f"execute at {p} run playsound minecraft:event.raid.horn master @a[distance=..48] ~ ~ ~ 0.9 0.9")

    async def _reward_rests(self: Any, player: str, tier: int | str) -> str:
        """How long this trial pays the player nothing, "" when it pays. It can be fought as often as he likes."""
        ready, wait = await self.memory.check_cooldown(f"trial:{player.lower()}:{tier}")
        hours, minutes = divmod(wait // 60 + 1, 60)
        return "" if ready else f"{hours}h {minutes}m"

    def _friend_hint(self: Any, tier: int) -> str:
        """Alone nobody won trial V all at once in 20 measured fights. It stays that hard; he should know."""
        return "\n" + self._msg("trial_bring_friend") if tier == 5 else ""

    async def _open_trial_by_words(self: Any, player: str, message: str, host: str) -> None:
        await self.start_ascension_trial(player, trial_tier(message), message=message, host=host)

    async def _answer_trial_way(self: Any, player: str, message: str) -> bool:
        """ "One on one", "in waves", "all at once" after the opener asked; a plain yes takes the waves."""
        asked = self._trial_asked.get(player.lower())
        if asked is None:
            return False
        if time.time() - asked["at"] > _ANSWER_SEC or self._asked_last_at.get(player.lower(), 0.0) > asked["at"]:
            self._trial_asked.pop(player.lower(), None)
            return False
        tags = set(re.findall(r"@(\w+)", message.lower())) - {"god", "aetherion", "valen", "orin"}
        yes, no = is_consent(message), is_refusal(message)
        way = WAVES if yes else trial_way(message)
        if tags or is_trial_order(message) or is_asking(message) or not (way or no) or len(strip_tags(message).split()) > 8:
            return False  # a new order, a question or other talk
        pos = self.player_positions.get(player)
        if (yes or no) and "@" not in message and pos and self._has_other_real_player_near(player, pos[:3], pos[3]):
            return False  # that yes may be for a friend
        self._trial_asked.pop(player.lower(), None)
        if no or is_declining(message):
            await self._opener_says(asked["host"], player, self._msg("trial_declined", player=player))
            return True
        words = {DUEL: "one on one", TOGETHER: "all at once", WAVES: "in waves"}[way]
        await self.start_ascension_trial(player, asked["tier"], message=f"{asked['words']} {words}", host=asked["host"])
        return True

    def _awaited_in_trial(self: Any, npc_id: str) -> bool:
        return any(npc_id in w.foes or npc_id == w.late for tr in self.active_trials.values() for w in tr.plan[tr.wave:])

    async def _ground_problem(self: Any, at: tuple[float, float, float], dim: str, *, accepted: bool) -> str:
        """What is wrong with this place and what to do about it, or "". An older mod cannot look: then it is fine."""
        x, y, z = (math.floor(v) for v in at)
        raw = await self.rcon.command(f"execute in {dim} run humanai arena {x} {y} {z} {_GROUND_RADIUS}") or ""
        seen = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", raw)} if raw.startswith("ARENA ") else {}
        if not seen:
            return ""
        share = {k: 100 * v // max(1, seen["columns"]) for k, v in seen.items()}
        if seen["lava"] >= 3:
            return self._msg("trial_place_lava")
        if share["drop"] >= 3:
            return self._msg("trial_place_cliff")
        if share["water"] >= 20:
            return self._msg("trial_place_water")
        if share["open"] < 60:
            return self._msg("trial_place_tight", open=share["open"])
        if (seen["beds"] or seen["built"] >= 6) and not accepted:
            return self._msg("trial_place_house")
        return ""

    async def _hold_ground(self: Any, tr: ActiveAscensionTrial, seconds: float) -> None:
        """No NPC breaks or places a block on the trial ground."""
        if tr.place:
            x, y, z = (math.floor(v) for v in tr.place)
            await self.rcon.command(f"execute in {tr.dimension} run humanai arena {x} {y} {z} {_FIELD_RADIUS} {int(seconds)}")

    # ------------------------------------------------------------------ waves

    async def _open_wave(self: Any, tr: ActiveAscensionTrial) -> bool:
        wave = tr.plan[tr.wave]
        tr.next_at, tr.empty_since, tr.beaten, tr.late = 0.0, 0.0, False, wave.late
        tr.remaining_npc_ids, tr.total = set(wave.foes), len(wave.foes)
        await self._note_wave(tr)
        for nid in wave.foes:
            if not await self._bring_foe(tr, nid):
                tr.remaining_npc_ids.discard(nid)
                tr.total -= 1
        return bool(tr.remaining_npc_ids)

    async def _bring_foe(self: Any, tr: ActiveAscensionTrial, npc_id: str) -> bool:
        there = self.active_roaming.get(npc_id)
        if there:
            if there.trial_id or there.stance == "hostile" or there.squad_id or there.is_companion:
                return False
            await self._despawn_roaming(self.active_roaming.pop(npc_id))
        pos = await self.get_player_pos(tr.player)
        act = await self._spawn_adaptive_fake_player(
            player=tr.player, cfg=self.roaming_cfgs[npc_id], dim=tr.dimension,
            anchor=pos[:3] if pos and pos[3] == tr.dimension else tr.place, min_d=14, max_d=24,
            gear=await inspect_player_gear(self.rcon, tr.player), forced_stance="hostile",
            squad_id=f"sq_{tr.player.lower()}_{tr.tier}", trial_id=tr.trial_id, ascension_tier=tr.tier,
            share=foe_share(tr.tier, npc_id, str(self.roaming_cfgs[npc_id].get("difficulty", "hard")), tr.way),
        )
        self._trial_fights[npc_id] = tr.player.lower()
        if act:
            now = await self._standing(act, tr.player)
            tr.standing = (min(now[0], tr.standing[0]), min(now[1], tr.standing[1]), max(now[2], tr.standing[2])) if tr.standing else now
        if act and tr.trial_id not in self.active_trials:  # he fell or left while this one was on the way
            self.active_roaming.pop(npc_id, None)
            await self._despawn_roaming(act)
            return False
        return act is not None

    async def _late_foe_joins(self: Any, tr: ActiveAscensionTrial) -> bool:
        """Said once: whoever asks first brings him."""
        npc_id, tr.late = tr.late, ""
        if not npc_id:
            return False
        tr.remaining_npc_ids.add(npc_id)
        tr.total += 1
        if await self._bring_foe(tr, npc_id):
            await self.rcon.system_notice(tr.player, self._msg("trial_late", npc=self._foe_name(npc_id)), "gold")
            return True
        tr.remaining_npc_ids.discard(npc_id)
        tr.total -= 1
        return False

    async def _trial_spoils(self: Any, active: Any, verdicts: list[tuple[str, str, float]]) -> list[tuple[str, str, float]]:
        """In trials an NPC leaves its gear to the same player once a day, however often he opens one. Noted before it is
        paid, so a crash in between costs a piece of gear instead of giving it twice."""
        if not active.trial_id:
            return verdicts
        if active.trial_id.startswith("brawl_"):  # each for himself: some may still have their prize ahead of them
            rest = {p for p, _, _ in verdicts if await self._reward_rests(p, "brawl")}
            active.paid_today.update(p.lower() for p in rest)
            verdicts = [v for v in verdicts if v[0] not in rest] or [(verdicts[0][0], "none", 0.0)]
            if verdicts[0][1] == "none":
                return verdicts
        tr = self.active_trials.get(active.trial_id)
        if tr and await self._reward_rests(tr.player, tr.tier):  # nobody earns anything from a trial that rests
            active.paid_today.update(player.lower() for player, _, _ in verdicts)
            return [(verdicts[0][0], "none", 0.0)]
        out = []
        for player, portion, credit in verdicts:
            key = f"trial_gear:{player.lower()}:{active.npc_id}"
            if (await self.memory.check_cooldown(key))[0]:
                await self.memory.set_cooldown(key, TRIAL_GEAR_SEC)
            else:
                portion = "little"
                active.paid_today.add(player.lower())
            out.append((player, portion, credit))
        return out

    async def _settle_trial_foe(
        self: Any, tr: ActiveAscensionTrial, npc_id: str, *, beaten: bool, left: bool
    ) -> tuple[str, int, str] | None:
        """One foe of the trial is out. Returns (notice, radius, winner) when that won the whole trial."""
        tr.remaining_npc_ids.discard(npc_id)
        tr.beaten = tr.beaten or beaten
        if left:
            await self._pause_trial(tr.trial_id, self._msg("trial_withdrew"))
            return None
        if tr.late:
            await self._late_foe_joins(tr)
        if tr.trial_id not in self.active_trials:
            return None
        if tr.remaining_npc_ids:
            await self.rcon.action_bar(tr.player, self._trial_text(tr, "ascension_progress"), "gold")
            return None
        if not tr.beaten:
            await self._pause_trial(tr.trial_id, self._msg("trial_not_yours"))
            return None
        if tr.last_wave:
            return await self._win_trial(tr)
        await self._sweep_minions(tr)
        tr.wave += 1
        nxt = tr.plan[tr.wave]
        tr.next_at = time.time() + nxt.rest
        await self._note_wave(tr)
        key = "trial_wave_rest" if nxt.rest else "trial_wave_now"
        await self.rcon.system_notice(
            tr.player,
            self._msg(key, wave=tr.wave, waves=len(tr.plan), sec=int(nxt.rest), foes=self._wave_names(nxt), **self._step(tr.way)), "gold",
        )
        return None

    async def _win_trial(self: Any, tr: ActiveAscensionTrial) -> tuple[str, int, str]:
        """The prize goes to the one who opened the trial; it is noted together with the win, so it is paid exactly once."""
        self.active_trials.pop(tr.trial_id, None)
        await self._sweep_minions(tr)
        await self._hold_ground(tr, 0)
        if rests := await self._reward_rests(tr.player, tr.tier):
            self._trial_saves.pop(tr.player.lower(), None)
            await self._save_trials()
            return self._msg("trial_won_unpaid", player=tr.player, tier=_ROMAN[tr.tier], time=rests), 64, tr.player
        prize = ascension_rewards(tr.player, tr.tier, tr.standing or NOTHING, tr.way == TOGETHER)
        save = {"player": tr.player, "tier": tr.tier, "won": True}
        self._trial_saves[tr.player.lower()] = save
        await self.memory.add_owed(tr.player, [(item, count) for item, count, _ in prize], kv={_SAVES: self._trial_saves})
        await self._finish_win(tr.player.lower(), save)
        await self._deliver_owed_items(tr.player)
        for show in (
            f"execute at {tr.player} run playsound minecraft:ui.toast.challenge_complete master {tr.player} ~ ~ ~ 0.9 1.0",
            f"execute at {tr.player} run particle minecraft:totem_of_undying ~ ~1.5 ~ 1.0 1.0 1.0 0.2 55 force",
        ):
            await self.rcon.command(show)
        return self._msg("ascension_cleared", player=tr.player, items=", ".join(label for _, _, label in prize)), 64, tr.player

    async def _finish_win(self: Any, key: str, save: dict[str, Any]) -> None:
        player, tier = str(save["player"]), int(save["tier"])
        await self.memory.set_cooldown(f"trial:{key}:{tier}", max(1, int(self.settings.trial_cooldown_sec)))
        await self.memory.record_ascension_clear(player, tier)
        await self.memory.adjust_reputation(player, 12 * tier)
        await self.memory.log_world_event("ascension_cleared", f"{player} conquered Valoria Ascension Trial Tier {tier}!", player)
        self._trial_saves.pop(key, None)
        await self._save_trials()

    async def _pause_trial(self: Any, trial_id: str, reason: str) -> None:
        """Lost or left: the foes go, and the trial waits at this wave."""
        tr = self.active_trials.pop(trial_id, None)
        if not tr:
            return
        save = await self._note_wave(tr, time.time() + TRIAL_WAITS_SEC)
        await self.rcon.system_notice(tr.player, f"{reason}\n{self._trial_waits_text(save) if tr.plan else ''}".strip(), "red")
        for nid in list(tr.remaining_npc_ids):
            act = self.active_roaming.get(nid)
            if act and act.trial_id == trial_id:
                self.active_roaming.pop(nid, None)
                await self._despawn_roaming(act)
        await self._sweep_minions(tr)
        await self._hold_ground(tr, 0)

    async def _trial_player_fell(self: Any, player: str) -> None:
        await self._brawler_out(player, left=False)
        tr = self._trial_of(player)
        if tr:
            await self._pause_trial(tr.trial_id, self._msg("ascension_failed", player=tr.player))

    async def _sweep_minions(self: Any, tr: ActiveAscensionTrial | None = None) -> None:
        """Wraiths, blazes and endermites go with their master, into the void and so without loot."""
        near = where = ""
        if tr:
            if not tr.place:
                return
            x, y, z = tr.place
            near, where = f",x={x:.0f},y={y:.0f},z={z:.0f},distance=..96", f"in {tr.dimension} "
        await self.rcon.command(f"execute {where}as @e[tag=mc1_minion{near}] at @s run tp @s ~ -200 ~")

    # ------------------------------------------------------------------ every director tick

    async def _cleanup_stale_trials(self: Any, now: float) -> None:
        if self._trial_lock.locked():  # one is being opened right now
            return
        for save in list(self._trial_saves.values()):
            if save.get("tell") and any(o.lower() == save["player"].lower() for o in self.online_players):
                save.pop("tell")
                await self.rcon.system_notice(save["player"], self._trial_waits_text(save), "gold")
        for tid, tr in list(self.active_trials.items()):
            if now - tr.started_at >= TRIAL_SEC:
                await self._pause_trial(tid, self._msg("ascension_expired"))
            elif await self._has_left(tr, now):
                await self._pause_trial(tid, self._msg("trial_left"))
            elif tr.next_at:
                if now < tr.next_at:
                    continue
                if not await self._make_room_for({n for n in (*tr.plan[tr.wave].foes, tr.plan[tr.wave].late) if n}):
                    tr.next_at = now + 5.0  # the cap holds: the rest lasts until another fight nearby is over
                elif not await self._open_wave(tr) and tid in self.active_trials:
                    await self._pause_trial(tid, self._msg("ascension_no_ground"))
            else:
                await self._tick_wave(tr, now)

    async def _has_left(self: Any, tr: ActiveAscensionTrial, now: float) -> bool:
        """Far from the ground and from every foe. A fight that drifts takes the ground along."""
        if not tr.place:
            return False
        pos = next((v for k, v in self.player_positions.items() if k.lower() == tr.player.lower()), None)
        if pos and pos[3] == tr.dimension:
            away = math.dist(pos[:3], tr.place)
            if away > _FIELD_RADIUS / 2 and any(
                a.trial_id == tr.trial_id and a.dimension == tr.dimension and math.dist(pos[:3], (a.x, a.y, a.z)) <= _CHASE_REACH
                for a in self.active_roaming.values()
            ):
                await self._hold_ground(tr, 0)
                tr.place, away = pos[:3], 0.0
                await self._hold_ground(tr, tr.started_at + TRIAL_SEC + 60 - now)
            if away <= _FIELD_RADIUS:
                tr.away_since = 0.0
                return False
        tr.away_since = tr.away_since or now
        return now - tr.away_since >= _AWAY_GRACE_SEC

    async def _tick_wave(self: Any, tr: ActiveAscensionTrial, now: float) -> None:
        if not tr.reminded and now - tr.started_at >= TRIAL_SEC - TRIAL_REMINDER_SEC:
            tr.reminded = True
            await self.rcon.system_notice(tr.player, self._trial_text(tr, "ascension_reminder"), "gold")
        foes = [
            self.active_roaming[n] for n in tr.remaining_npc_ids
            if n in self.active_roaming and self.active_roaming[n].trial_id == tr.trial_id
        ]
        if not foes:
            tr.empty_since = tr.empty_since or now
            if now - tr.empty_since >= 30.0:
                await self._pause_trial(tr.trial_id, self._msg("trial_withdrew"))
            return
        tr.empty_since = 0.0
        if tr.late:
            hp = await get_entity_health(self.rcon, foes[0].mc_name)
            # The mod raises it by 40% for every further fighter, so ask instead of remembering
            full = re.search(r" is (\d+(?:\.\d+)?)", await self.rcon.command(f"attribute {foes[0].mc_name} minecraft:max_health get") or "")
            if hp is not None and hp <= 0.5 * float(full[1] if full else foes[0].combat_state.get("max_health", 40.0)):
                await self._late_foe_joins(tr)
