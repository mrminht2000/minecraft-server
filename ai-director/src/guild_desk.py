"""Guild merchants beyond the random visit: letters, settling in the village, return for finished tasks, real prices."""

from __future__ import annotations

import asyncio
import logging
import math
import random
import re
import time
from typing import Any

from .guardrails import sanitize_player
from .memory_store import normalize_fts_text
from .purchase_ledger import npc_purchase, purchase_handoff_committed, transfer_purchase
from .personality import compute_merchant_price_multiplier, is_guild_traitor
from .quest_ledger import format_time_left
from .worker_chat import hiring_topics, is_consent, is_doubtful, is_refusal, is_trial_order, strip_tags

log = logging.getLogger("mc1.guild")

GAME_DAY_SEC = 1200.0
LETTER_FEE = 3  # Emeralds
_LETTER_TRAVEL_SEC = (120, 300)
_LETTER_PATIENCE_SEC = 300.0  # how long he looks for open ground before the fee goes back
_WAKE_UP_SEC = 180.0  # after an empty server: time for the sender to log in again
_QUEST_RETURN_GAP_SEC = 180.0  # between two arrivals, as for the other priority visits
_QUEST_RETURN_AGAIN_SEC = 3600.0
RESIDENT_MAX = 4
RESIDENT_MIN_REP = 15  # "Friendly" standing
_BED_RADIUS = 10
_RESIDENT_NEAR, _RESIDENT_FAR = 64.0, 96.0  # appears when a player comes this close, rests beyond that
_OVERWORLD = "minecraft:overworld"

_CAN_YOU_VI = re.compile(r"\s*(?:có\s+|co\s+)?(?:được|duoc)\s+(?:không|khong|ko)\W*$", re.IGNORECASE)
_POLITE = r"(?:(?:please|hey|ok|okay|can you|could you|would you|will you|i want to|i d like to|let s|hay|xin|lam on|nho|giup|toi muon|ta muon|cho)\s+)*"
_TITLE = r"(?:(?:master|captain|archon|old|merchant|bac|ong|anh|chi|co|chu|thay|ngai)\s+)?"
_INVITE = re.compile(
    rf"{_POLITE}(?P<verb>invite|summon|send for|write to|send (?:a )?letter to|fetch|call(?: for)?|"
    rf"moi|goi|nhan|ru|gui thu(?: moi)?(?: cho| toi)?|viet thu(?: moi)?(?: cho| toi)?)\s+{_TITLE}(?P<name>[a-z]+)"
    r"(?:\s+(?:here|over|please|now|to|me|us|my|our|the|village|place|home|base|for|come|visit|and|a|"
    r"toi|den|lai|qua|sang|day|nhe|nha|di|giup|gium|ho|voi|choi|lang|ghe|tham|cho|minh|ta))*"
)
_COME = re.compile(
    rf"{_POLITE}(?:{_TITLE}(?P<name>[a-z]+)\s+)?(?:oi\s+)?{_POLITE}"
    r"(?:come|come (?:here|over|to me|to us|to our village|visit(?: me| us)?)|visit (?:me|us)|"
    r"(?:lai|den|toi|qua|sang|ghe)(?: day| choi| lang| nha)+)(?:\s+(?:please|now|di|nhe|nha|choi|voi|luon))*"
)

_PRONOUNS = re.compile(r"\b(?:i|we|they|he|she|people|villagers)\b|^(?:toi|minh|ta|tao|bon|chung) ")
_SETTLE = re.compile(
    r"\b(?:live|settle|reside)\s+(?:down\s+)?(?:here|with (?:us|me)|in (?:our|my|the|this) \w+)\b|\bsettle down\b|"
    r"\bmove in(?!to)\b|\bmove into (?:our|my|the|this)\b|\bjoin (?:our|my|the|this) (?:village|town)\b|"
    r"\bstay (?:here |with (?:us|me) |in (?:our|my|the|this) \w+ )?(?:forever|for good|permanently)\b|"
    r"\bstay in (?:our|my|the|this) (?:village|town|base)\b|"
    r"\bo lai (?:day|lang|luon|mai|han|voi (?:chung|bon|ta|toi|minh))\b|\bo luon (?:day|o day|trong lang|lang)\b|\bo day luon\b|"
    r"\b(?:song|don|chuyen) (?:o |den |toi |ve |vao )?(?:o )?(?:day|lang)\b|\bdinh cu\b"
)
_MOVE_OUT = re.compile(
    r"\bmove (?:out|away)\b|\bleave (?:us|our|my|the|this)\b|\b(?:leave|go away|go) for good\b|\bpack (?:up$|your (?:things|bags|stuff)\b)|"
    r"\byou (?:can|may|must|should|have to) (?:leave|go)\b|\b(?:don|chuyen) di\b|\broi (?:khoi )?(?:lang|day)\b|\bdi khoi (?:lang|day)\b"
)


def _plain(message: str) -> str:
    text = _CAN_YOU_VI.sub("", strip_tags(message))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", normalize_fts_text(text))).strip()


def _doubtful(message: str) -> bool:
    return is_doubtful(_CAN_YOU_VI.sub("", message))  # "... được không?" is a polite wish, like "can you ..."


def parse_call(message: str) -> tuple[str, bool]:
    """(name, True for an invitation) when the message calls somebody over from afar; the name is "" if only tagged."""
    if _doubtful(message):
        return "", False
    plain = _plain(message)
    m = _INVITE.fullmatch(plain)
    if m:
        return m["name"], m["verb"] not in {"call", "call for", "goi", "nhan", "summon", "fetch"}
    m = _COME.fullmatch(plain)
    return (m["name"] or "*", False) if m else ("", False)


def parse_settling(message: str) -> str:
    """ "settle" or "leave" when the player asks a merchant to live here or to move out again."""
    plain = _plain(message)
    if _doubtful(message) or (_PRONOUNS.search(plain) and not re.search(r"\byou\b", plain)):
        return ""
    return "leave" if _MOVE_OUT.search(plain) else "settle" if _SETTLE.search(plain) else ""


class GuildDeskMixin:
    """Mixed into WorldDirector, which provides rcon, memory, settings, active roles and spawning."""

    def _init_guild_desk(self) -> None:
        self._guild_lock = asyncio.Lock()
        self._letters: dict[str, dict[str, Any]] = {}  # sender (lower case) -> {player, npc_id, fee, arrive_at}
        self._residents: dict[str, dict[str, Any]] = {}  # npc_id -> {bed, home, bedless}
        self._merchant_away_until: dict[str, float] = {}  # slain or sent away
        self._quest_returns: dict[tuple[str, str], int] = {}  # (npc_id, player) -> finished quest
        self._window_prices: dict[tuple[str, str], str] = {}  # (npc_id, player) -> what the server was told last
        self._bed_checked_at: dict[str, float] = {}

    async def _load_guild_desk(self) -> None:
        self._letters = dict(await self.memory.get_kv("guild_letters") or {})
        self._residents = {
            nid: r for nid, r in dict(await self.memory.get_kv("guild_residents") or {}).items() if nid in self.role_cfgs
        }
        self._merchant_away_until = dict(await self.memory.get_kv("guild_away") or {})

    def _merchants_taken(self) -> set[str]:
        """Merchants a random visit must not pick: here already, living in the village, or on the way with a letter."""
        return set(self.active_roles) | set(self._residents) | {str(x["npc_id"]) for x in self._letters.values()}

    async def _keep_merchant_away(self, npc_id: str) -> None:
        self._merchant_away_until[npc_id] = time.time() + float(self.settings.special_visit_interval_sec)
        await self.memory.set_kv("guild_away", self._merchant_away_until)

    async def _note_merchant_death(self, mc_name: str) -> None:
        for nid, cfg in self.role_cfgs.items():
            if str(cfg.get("mc_name", nid)).lower() == mc_name.lower():
                await self._keep_merchant_away(nid)

    # ------------------------------------------------------------------ where a merchant is, and how to reach him

    def _merchant_whereabouts(self, player: str, npc_id: str) -> str:
        """Where he is right now, or how to call him."""
        if npc_id not in self.role_cfgs:
            return self._msg("merchant_unknown", npc=npc_id.capitalize())
        if any(x["npc_id"] == npc_id for x in self._letters.values()):
            return self._msg("letter_on_the_way", npc=self._short_npc_name(npc_id))
        where, dist, _ = self._npc_location_hint(player, npc_id)
        dim = str(self.role_cfgs[npc_id].get("dimension", _OVERWORLD))
        if dist is not None or npc_id in self.active_roles or npc_id in self._residents or dim != _OVERWORLD:
            return where
        return f"{where} {self._msg('letter_hint', npc=self._short_npc_name(npc_id))}"

    def _merchant_not_near(self, player: str, npc_id: str) -> str:
        cfg = self.role_cfgs[npc_id]
        world = self._other_world(npc_id)
        pos = self.player_positions.get(player)
        if world and not (pos and pos[3] == cfg.get("dimension")):
            return self._msg("letter_other_world", npc=cfg["display_name"], place=world)
        return self._msg("merchant_not_near", npc=self._short_npc_name(npc_id), where=self._merchant_whereabouts(player, npc_id))

    def _other_world(self, npc_id: str) -> str:
        dim = str(self.role_cfgs[npc_id].get("dimension", _OVERWORLD))
        return {"minecraft:the_nether": "the Nether", "minecraft:the_end": "the End"}.get(dim, "")

    # ------------------------------------------------------------------ letters

    async def _handle_letter_chat(self, player: str, message: str) -> bool:
        """ "invite Cedric", "mời Cedric tới", "@cedric come here" from afar, and the yes to the quoted fee."""
        tags = {t.lower() for t in re.findall(r"@(\w+)", message)} - {"god", "aetherion"}  # "@god invite Orin" is the same wish
        offer = self._pending_hire_offers.get(player.lower())
        if offer and offer["tool"] == "letter" and (is_consent(message) or is_refusal(message)):
            self._pending_hire_offers.pop(player.lower(), None)
            if tags <= {offer["npc_id"]} and time.time() <= offer["expires_at"]:
                line = await self._send_letter(player, offer["npc_id"]) if is_consent(message) else self._msg("letter_kept")
                await self.rcon.system_notice(player, line, "aqua")
                return True
        name, invited = parse_call(message)
        if not name and is_trial_order(message) and (m := re.search(r"\b(valen|orin)\b", message.lower())):
            name = m[1]  # "Valen, open a trial here": he hears it, or a letter goes to him
        if not name or not tags <= set(self.role_cfgs):
            return False
        if name == "*":
            name = next(iter(tags), "")
        if name not in self.role_cfgs:
            line = await self._other_guest_line(player, name) if invited else ""
            if line:
                await self.rcon.system_notice(player, line, "yellow")
            return bool(line)
        pos = await self.get_player_pos(player)
        if not pos:
            return False
        if not invited and name in self.active_roles:
            npos = await self.get_role_pos(name)
            if npos and self.active_roles[name].dimension == pos[3] and self._dist(pos[:3], npos) <= 48.0:  # CALL_REACH
                if tags:
                    return False  # he hears it himself
                await self._handle_chat(player, f"@{name} {message}")  # "Cedric, come here" names him just as well
                return True
        line = await self._letter_problem(player, name)
        if not line:
            self._offer_on_yes(player, name, "letter", {})
            self._chat_sessions.pop(player.lower(), None)  # the next bare "yes" or "no" is for the letter alone
            line = self._msg("letter_quote", npc=self._short_npc_name(name), fee=LETTER_FEE)
        await self.rcon.system_notice(player, line, "aqua")
        return True

    async def _other_guest_line(self, player: str, name: str) -> str:
        """How somebody comes who answers no letters; "" for a name nobody bears."""
        if name in {"god", "aetherion", "seraph"}:
            return self._msg("letter_god")
        topics = hiring_topics(name)
        p_key = player.lower()
        if (
            any(a.npc_id == name and self._is_companion_of(a, player) for a in self.active_roaming.values())
            or (name == "bram" and self._bram_boss(player))
            or any(c["type"] == name for c in await self._seen_contracts(player))
        ):
            return self._msg("letter_serves_you", npc=name.capitalize(), target=name)
        if str((self.paused_companions.get(p_key) or {}).get("npc_id", "")) == name:
            return self._companion_waiting_note(self.paused_companions[p_key])
        if topics:
            return await self._hireling_line(topics[0], player)
        cfg = self.roaming_cfgs.get(name)
        return self._msg("letter_wanderer", npc=cfg["display_name"]) if cfg else ""

    async def _letter_problem(self, player: str, npc_id: str) -> str:
        """Why no letter can go to this merchant now, or ""."""
        npc, now = self._short_npc_name(npc_id), time.time()
        pos = self.player_positions.get(player)
        if is_guild_traitor(await self.memory.get_reputation(player)):
            return self._msg("letter_traitor")
        if any(x["npc_id"] == npc_id for x in self._letters.values()):
            return self._msg("letter_on_the_way", npc=npc)
        if npc_id in self.active_roles or npc_id in self._residents:
            return self._msg("letter_already_here", npc=npc, where=self._npc_location_hint(player, npc_id)[0])
        if not pos or pos[3] != self.role_cfgs[npc_id].get("dimension", _OVERWORLD):
            world = self._other_world(npc_id)
            return self._msg("letter_other_world", npc=npc, place=world) if world else self._msg("letter_overworld_only")
        own = self._letters.get(player.lower())
        if own:
            return self._msg("letter_one_at_a_time", npc=self._short_npc_name(own["npc_id"]))
        rests = self._merchant_away_until.get(npc_id, 0.0) - now
        if rests > 0:
            return self._msg("letter_rests", npc=npc, time=format_time_left(rests))
        free, wait = await self.memory.check_cooldown(f"guild_letter:{player.lower()}")
        return "" if free else self._msg("letter_too_soon", time=format_time_left(wait))

    async def _send_letter(self, player: str, npc_id: str) -> str:
        p = sanitize_player(player)
        async with self._guild_lock:
            problem = await self._letter_problem(p, npc_id)
            if problem:
                return problem
            if not await self._pay_letter(p, npc_id):
                return self._msg("letter_no_coin", fee=LETTER_FEE)
            await self.memory.set_cooldown(f"guild_letter:{p.lower()}", int(GAME_DAY_SEC))
        return self._msg("letter_sent", npc=self._short_npc_name(npc_id))

    @npc_purchase
    async def _pay_letter(self, p: str, npc_id: str) -> bool:
        """The fee and the letter it pays for are saved in one step."""
        if not await self._take_emeralds_or_blocks(p, LETTER_FEE):
            return False
        self._letters[p.lower()] = {
            "player": p, "npc_id": npc_id, "fee": LETTER_FEE,
            "arrive_at": time.time() + random.uniform(*_LETTER_TRAVEL_SEC),
        }
        try:
            await transfer_purchase(self, kv={"guild_letters": self._letters})
        except BaseException:
            if not purchase_handoff_committed():
                self._letters.pop(p.lower(), None)
            raise
        return True

    async def _tick_letters(self, now: float) -> None:
        for key, letter in list(self._letters.items()):
            if now < max(float(letter["arrive_at"]), float(letter.get("retry_at", 0.0))):
                continue
            player = next((o for o in self.online_players if o.lower() == key), "")
            if not player and now - self.first_player_seen_at < _WAKE_UP_SEC:
                continue
            async with self._guild_lock:
                await self._answer_letter(key, letter, player, now)

    async def _answer_letter(self, key: str, letter: dict[str, Any], player: str, now: float) -> None:
        """He arrives and the letter is done, or he cannot come and the fee goes back."""
        npc_id = str(letter["npc_id"])
        npc = self._short_npc_name(npc_id)
        pos = self.player_positions.get(player) if player else None
        here = self.active_roles.get(npc_id)
        reason = ""
        if here:
            if not pos or pos[3] != here.dimension or self._dist(pos[:3], (here.x, here.y, here.z)) > 96.0:
                reason = self._msg("letter_already_here", npc=npc, where=self._npc_location_hint(player, npc_id)[0])
        elif player and not pos and now < float(letter["arrive_at"]) + _LETTER_PATIENCE_SEC:
            return  # the server did not answer; ask again
        elif not pos or npc_id not in self.role_cfgs or pos[3] != self.role_cfgs[npc_id].get("dimension", _OVERWORLD):
            reason = self._msg("letter_not_found", npc=npc)
        elif is_guild_traitor(await self.memory.get_reputation(player)):
            reason = self._msg("letter_traitor")
        elif not await self.spawn_single_role_npc_near(player, npc_id, now=now):
            if now < float(letter["arrive_at"]) + _LETTER_PATIENCE_SEC:
                if "retry_at" not in letter:
                    await self.rcon.system_notice(player, self._msg("letter_no_ground", npc=npc), "yellow")
                letter["retry_at"] = now + 20.0
                return
            reason = self._msg("letter_not_found", npc=npc)
        self._letters.pop(key, None)
        if not reason:
            await self.memory.set_kv("guild_letters", self._letters)
            where = self._npc_location_hint(player, npc_id)[0]
            line = self._msg("letter_arrived", npc=npc, where=where)
            if npc_id in {"valen", "orin"}:
                line += " " + self._msg("trial_choose_place")
            await self.rcon.system_notice(player, line, "aqua")
            await self._come_over(npc_id, player)
            return
        # The letter goes and the refund is noted in one commit, so it is given back exactly once.
        await self._refund_emeralds_with_blocks(str(letter["player"]), int(letter["fee"]), kv={"guild_letters": self._letters})
        await self.memory.set_cooldown(f"guild_letter:{key}", 0)
        if player:
            await self.rcon.system_notice(player, f"{reason} {self._msg('letter_refund')}", "yellow")

    # ------------------------------------------------------------------ back for a finished task

    def _note_finished_quests(self, player: str, entries: list[dict[str, Any]]) -> None:
        self._quest_returns = {k: q for k, q in self._quest_returns.items() if k[1] != player}
        for e in entries:
            if e["ready"] and e["npc_id"] in self.role_cfgs:
                self._quest_returns[(e["npc_id"], player)] = int(e["id"])

    async def _tick_quest_returns(self, now: float) -> None:
        """One merchant at a time comes back to a player who has finished his task."""
        if not self._quest_returns or now - self._last_global_special_spawn_at < _QUEST_RETURN_GAP_SEC:
            return
        if not self._visitor_slot_free():
            return
        for (npc_id, player), quest_id in list(self._quest_returns.items()):
            pos = self.player_positions.get(player)
            if not pos or pos[3] != self.role_cfgs[npc_id].get("dimension", _OVERWORLD) or (pos[3] == _OVERWORLD and pos[1] < 52.0):
                continue
            act = self._snapshot_activity.get(player.lower()) or {}
            if act.get("state") in {"AFK", "MANUAL_AFK", "AUTO_FARM"} or act.get("in_combat"):
                continue
            if all(int(q["id"]) != quest_id for q in await self.memory.get_active_quests(player, npc_id=npc_id)):
                self._quest_returns.pop((npc_id, player), None)  # handed in or dropped meanwhile
                continue
            if npc_id in self._merchants_taken() or now < self._merchant_away_until.get(npc_id, 0.0):
                continue
            again_key = f"guild_return:{quest_id}"
            if not (await self.memory.check_cooldown(again_key))[0]:
                continue
            self._quest_returns.pop((npc_id, player), None)  # noted again within a minute while the task stays open
            if await self.spawn_single_role_npc_near(player, npc_id, now=now):
                await self.memory.set_cooldown(again_key, int(_QUEST_RETURN_AGAIN_SEC))
                await self.rcon.system_notice(player, self._msg("quest_return", npc=self._short_npc_name(npc_id)), "aqua")
            return

    # ------------------------------------------------------------------ living in the village

    async def _settling_line(self, player: str, npc_id: str, message: str) -> str:
        """The answer when the talk is about moving in or out, "" when it is about anything else."""
        offer = self._pending_hire_offers.get(player.lower())
        if offer and offer["npc_id"] == npc_id and offer["tool"] in {"settle", "move_out"} and time.time() <= offer["expires_at"]:
            if is_refusal(message):
                self._pending_hire_offers.pop(player.lower(), None)
                return self._msg("settle_kept")
            if is_consent(message):
                self._pending_hire_offers.pop(player.lower(), None)
                async with self._guild_lock:
                    return await (self._settle_in(player, npc_id) if offer["tool"] == "settle" else self._move_out(npc_id))
        want = parse_settling(message)
        if want == "leave" and npc_id in self._residents:
            if is_guild_traitor(await self.memory.get_reputation(player)):
                return ""
            self._offer_on_yes(player, npc_id, "move_out", {})
            return self._msg("move_out_ask")
        if want != "settle" or npc_id not in self.active_roles:
            return ""
        if npc_id in self._residents:
            return self._msg("settle_already")
        problem, bed = await self._settle_check(player, npc_id)
        if bed:
            self._offer_on_yes(player, npc_id, "settle", {})
            return self._msg("settle_ask", x=bed[0], z=bed[2])
        return problem

    async def _settle_check(self, player: str, npc_id: str) -> tuple[str, list[int] | None]:
        """(what is missing, None) or ("", the bed he would take). An older server mod knows no beds: ("", None)."""
        world = self._other_world(npc_id)
        if world:
            return self._msg("settle_other_world", place=world), None
        if await self.memory.get_reputation(player) < RESIDENT_MIN_REP:
            return self._msg("settle_low_standing"), None
        if len(self._residents) >= RESIDENT_MAX:
            return self._msg("settle_full", count=RESIDENT_MAX), None
        pos = await self.get_role_pos(npc_id)
        beds = await self._beds_near(pos) if pos else None
        if beds is None:
            return "", None
        taken = [r["bed"] for r in self._residents.values()]
        free = [b[:3] for b in beds if not b[3] and b[:3] not in taken]
        if not free:
            return self._msg("settle_need_bed", dist=_BED_RADIUS), None
        return "", min(free, key=lambda b: self._dist(pos, tuple(b)))

    async def _beds_near(self, pos: Any) -> list[list[int]] | None:
        """[x, y, z, occupied] of the beds under a roof around a place, None when the server cannot tell."""
        x, y, z = (math.floor(v) for v in pos)
        try:
            reply = await self.rcon.command(f"execute in {_OVERWORLD} run humanai beds {x} {y} {z} {_BED_RADIUS}")
        except Exception:  # noqa: BLE001
            return None
        if not (reply or "").startswith("BEDS"):
            return None
        return [[int(v) for v in b] for b in re.findall(r"(-?\d+),(-?\d+),(-?\d+),([01])", reply)]

    async def _settle_in(self, player: str, npc_id: str) -> str:
        role = self.active_roles.get(npc_id)
        pos = await self.get_role_pos(npc_id) if role else None
        problem, bed = await self._settle_check(player, npc_id)
        if npc_id in self._residents or not role or not pos or not bed:
            return problem or self._msg("settle_kept")
        self._residents[npc_id] = {"bed": bed, "home": [round(v, 2) for v in pos], "bedless": 0}
        role.permanent = True
        await self.memory.set_kv("guild_residents", self._residents)
        npc = self.role_cfgs[npc_id]["display_name"]
        await self.memory.log_world_event("merchant_settled", f"{npc} moved into the village at the wish of {player}.", player)
        return self._msg("settle_done")

    async def _move_out(self, npc_id: str) -> str:
        """He becomes a visitor who is about to leave; the ordinary departure does the rest."""
        self._residents.pop(npc_id, None)
        await self.memory.set_kv("guild_residents", self._residents)
        await self._keep_merchant_away(npc_id)
        role = self.active_roles.get(npc_id)
        if role:
            role.permanent = False
            role.depart_at = time.time() + 60.0
        return self._msg("move_out_done")

    async def _tick_residents(self, now: float) -> None:
        """A resident is in the world while a player is around, stays near the house and needs a bed."""
        for npc_id, r in list(self._residents.items()):
            home = tuple(float(v) for v in r["home"])
            to_home = self._nearest_player_in_dim(home, _OVERWORLD)[1]
            role = self.active_roles.get(npc_id)
            if role is None:
                if to_home <= _RESIDENT_NEAR and now >= self._merchant_away_until.get(npc_id, 0.0):
                    await self._place_role_npc(npc_id, *await self._resident_spot(r), _OVERWORLD)
                continue
            role.permanent = True
            at = (role.x, role.y, role.z)
            to_him = self._nearest_player_in_dim(at, _OVERWORLD)[1]
            if min(to_home, to_him) > _RESIDENT_FAR:
                await self._despawn_role_npc(npc_id, role)
                self.active_roles.pop(npc_id, None)
                continue
            if self._dist(at, home) > 24.0 and to_him > 12.0:
                x, y, z = await self._resident_spot(r)
                await self.rcon.command(f"execute in {_OVERWORLD} run tp {role.mc_name} {x:.2f} {y:.2f} {z:.2f}")
            if now - self._bed_checked_at.get(npc_id, 0.0) >= 60.0:
                self._bed_checked_at[npc_id] = now
                await self._check_resident_bed(npc_id, r)

    async def _resident_spot(self, r: dict[str, Any]) -> tuple[float, float, float]:
        """Where he stood when he moved in, or on his bed once somebody has built there."""
        x, y, z = r["home"]
        reply = await self.rcon.command(f"execute in {_OVERWORLD} positioned {x} {y} {z} if block ~ ~1 ~ minecraft:air")
        if "failed" not in (reply or "").lower():
            return x, y, z
        bx, by, bz = r["bed"]
        return bx + 0.5, by + 0.6, bz + 0.5

    async def _check_resident_bed(self, npc_id: str, r: dict[str, Any]) -> None:
        beds = await self._beds_near(r["bed"])
        if beds is None:
            return
        taken = [o["bed"] for nid, o in self._residents.items() if nid != npc_id]
        mine = [b[:3] for b in beds if b[:3] not in taken]
        line = ""
        if mine:
            if r["bed"] in mine and not r["bedless"]:
                return
            if r["bed"] not in mine:
                r["bed"] = mine[0]
            line = self._msg("bed_back") if r["bedless"] else ""
            r["bedless"] = 0
        else:
            if not r["bedless"]:
                line = self._msg("bed_gone")
            r["bedless"] += 60  # counts only while he is here, so nobody loses him overnight
            if r["bedless"] > GAME_DAY_SEC:
                line = self._msg("bed_leaving")
                await self._move_out(npc_id)
        await self.memory.set_kv("guild_residents", self._residents)
        near = self._nearest_player_in_dim(tuple(r["bed"]), _OVERWORLD)[0]
        if line and near:
            cfg = self.role_cfgs[npc_id]
            await self.rcon.npc_say(
                near, cfg["display_name"], cfg["title"], cfg["chat_color"], line, cfg["icon"],
                origin=str(cfg.get("mc_name", npc_id)), radius=48, bubble_host=str(cfg.get("mc_name", npc_id)),
            )

    # ------------------------------------------------------------------ real prices

    @staticmethod
    def _ware_price(npc_id: str, ware: dict[str, Any], rel: dict[str, Any], deal: Any = None) -> tuple[int, str, bool]:
        """What this customer pays for a ware, in chat and in the trade window: (price, reason, today's deal used)."""
        if isinstance(deal, dict) and deal.get("active") and not deal.get("used") and deal.get("trade_id") == ware["id"]:
            return int(deal["deal_cost"]), f"Special Deal -{deal['discount_pct']}%", True
        mult, why = compute_merchant_price_multiplier(npc_id, int(rel.get("trust_score", 0)), str(rel.get("mood", "neutral")))
        base = int(ware["buy_count"])
        price = max(1, min(64, int(round(base * mult))))
        return price, why if price != base else "", False

    async def _todays_deal(self, npc_id: str, player: str) -> Any:
        return await self.memory.get_kv(f"special_deal:{npc_id}:{player.lower()}:{self._today_key()}")

    async def _price_now(self, player: str, npc_id: str, args: Any) -> tuple[int, int]:
        """(what he would take now, list price) of an ordinary ware, (0, 0) for anything else."""
        cfg = self.role_cfgs[npc_id]
        wanted = str(args.get("trade_id", "")).strip().lower() if isinstance(args, dict) else ""
        ware = next((w for w in (*cfg.get("trades", []), *(cfg.get("vip_trades") or [])) if w["id"] == wanted), None)
        if not ware:
            return 0, 0
        rel = await self.memory.get_relationship(npc_id, player)
        return self._ware_price(npc_id, ware, rel, await self._todays_deal(npc_id, player))[0], int(ware["buy_count"])

    def _prices_note(self, npc_id: str, player: str, rel: dict[str, Any]) -> str:
        """For the language model: the wares whose price for this customer is not the list price."""
        cfg = self.role_cfgs[npc_id]
        parts = []
        for ware in (*cfg.get("trades", []), *(cfg.get("vip_trades") or [])):
            price, why, _ = self._ware_price(npc_id, ware, rel)
            if why:
                parts.append(f"{ware['id']} {price}")
        return f"Prices for {player} today, instead of the list prices: {', '.join(parts)}.\n" if parts else ""

    async def _sync_window_prices(self, npc_id: str, player: str, *, force: bool = False) -> None:
        """Tell the trade window what this customer pays. The reply says when today's deal was used there, so an open
        deal is sent again on every look: the mod forgets a used one when the server restarts."""
        wares = self.role_cfgs[npc_id].get("trades") or []
        if npc_id not in self.active_roles or not wares:
            return
        p = sanitize_player(player)
        rel = await self.memory.get_relationship(npc_id, player)
        deal = await self._todays_deal(npc_id, player)
        cmd = f"humanai merchantprice mc1_role_{npc_id} {p} " + "-".join(str(self._ware_price(npc_id, w, rel)[0]) for w in wares)
        on_deal = next((i for i, w in enumerate(wares) if self._ware_price(npc_id, w, rel, deal)[2]), None)
        if on_deal is not None:
            cmd += f" {on_deal} {deal['deal_cost']} {deal.get('token') or self._today_key()}"
        if not force and on_deal is None and self._window_prices.get((npc_id, player)) == cmd:
            return
        try:
            reply = await self.rcon.command(cmd)
        except Exception as exc:  # noqa: BLE001
            log.debug("Window prices not sent: %s", exc)
            return
        self._window_prices[(npc_id, player)] = cmd
        if on_deal is not None and "deal_used" in (reply or ""):
            await self.memory.set_kv(f"special_deal:{npc_id}:{player.lower()}:{self._today_key()}", dict(deal, used=True))

    async def _tick_window_prices(self) -> None:
        for npc_id, role in list(self.active_roles.items()):
            for player, (x, y, z, dim) in list(self.player_positions.items()):
                if dim == role.dimension and self._dist((x, y, z), (role.x, role.y, role.z)) <= 24.0:
                    await self._sync_window_prices(npc_id, player)
