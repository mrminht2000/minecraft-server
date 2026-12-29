"""Caving with a hired Dorin: what the player says, the price, and what Dorin reports.

The mod owns the trip (time, torches, ore, the way up) and keeps it over a restart of either side. Here words become one
of a few fixed orders. A server mod without the feature is told apart by the missing `cave=` in the contract; then
nothing is offered and nothing is charged.
"""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from .guardrails import sanitize_player
from .purchase_ledger import npc_purchase, transfer_purchase
from .rcon_client import RconError
from .worker_chat import (
    _clean, asks_trial_status, is_asking, is_doubtful, is_polite_request, is_question, is_stop_order, mentions, strip_tags,
)
from .worker_desk import _UNKNOWN_COMMAND, WorkerRefused, WorkerUnreachable, parse_record

if TYPE_CHECKING:
    from .world_director import WorldDirector

log = logging.getLogger("mc1.cave")

PERIOD_MIN = 20
MAX_MIN = 180
_CAVE_WORLDS = ("minecraft:overworld", "minecraft:the_nether")
_RARE = {"diamond_ore": "diamond", "emerald_ore": "emerald", "ancient_debris": "ancient debris"}
_NO_COIN = {"no_paychest", "unloaded", "insufficient_funds"}

_LEAD = (
    r"^(?:(?:please|dorin|brokk|hey|ok|okay|yes|now|so|and|then|let s|(?:can|could|will|would) you|"
    r"i (?:want|need|d like|would like)(?: you)? to|we (?:should|can)|hay|nao|gio|oi|cung|ta|toi|minh|chung (?:ta|minh)|anh|ban|em|"
    r"ong|muon|di|nhe|thoi|giup)\s+)*"
)
_GO = re.compile(
    _LEAD + r"(?:(?:come|go|join|follow|accompany|explore|enter|search)\b(?:\s+(?!(?:from|leave|of)\b)\w+){0,5}?\s+cav(?:e|es|ing)\b"
    r"|caving\b|(?:di|kham pha|xuong|vao|tham hiem|theo)\s+(?:\w+\s+){0,3}?hang\b)"
)
_UP = re.compile(
    r"\b(?:take|bring|lead|guide|get|show|help)\s+(?:me|us)\b(?:\s+\w+){0,4}?\s+(?:up|out|surface|outside|top)\b"
    r"|\bhow (?:do|can) (?:i|we) get (?:out|up)\b|\bway (?:back )?(?:out|up)\b|\b(?:to|for|reach) the surface\b|\bget out of here\b"
    r"|\b(?:leave|exit) (?:the |this )?caves?\b"
    r"|\b(?:len (?:tren )?mat dat|duong (?:ra|len)|loi (?:ra|len)|ra khoi hang|ra ngoai)\b"
    r"|\b(?:dua|dan)\s+(?:ta|toi|minh|chung (?:ta|minh)|bon ta)\s+(?:\w+\s+){0,2}?(?:len|ra)\b"
)
_GIVE = re.compile(
    r"\b(?:give|hand|pass)\b(?:\s+\w+){0,4}?\s+(?:ores?|loot|haul|goods|everything|stones?|cobble\w*|diamonds?|coal|iron|gold|"
    r"copper|finds?|items?|stuff)\b|\b(?:give|hand|pass)\s+(?:it|them|that)(?:\s+(?:all|over|to me|here|now|please))*$|\bhand over\b"
    r"|\b(?:dua|giao|tra)\s+(?:\w+\s+){0,3}?(?:quang|kim cuong|da cuoi|do dao duoc|tat ca)\b|\b(?:dua|giao) (?:do|day)\b"
)
_GIVE_ALL = re.compile(r"\b(?:everything|all|stones?|cobble\w*|tat ca|het|da cuoi)\b")
_DIG = re.compile(
    r"(?:(?:please|dorin|brokk|ok|okay|yes|then|now|go|(?:can|could|will|would) you|hay|nao|u|vang)\s+)*"
    r"(?:(?:dig|mine|take|get|grab)\s+(?:it|that|them|those|this|(?:the|that|this|those)\s+(?:marked\s+|rich\s+)?"
    r"(?:ores?|veins?|diamonds?|emeralds?|debris|ancient debris|one|stone))(?:\s+(?:up|out|for me|for us|please|now|then))*"
    r"|(?:dao|lay)\s+(?:no|di|giup|gium|ho|luon|cho (?:ta|toi|minh)|(?:cuc |mach |vien )?(?:kim cuong|ngoc luc bao|quang (?:do|nay|kia)))"
    r"(?:\s+(?:ta|toi|minh|di|nhe|nha|no|voi|luon|do|nay|kia|giup|cho))*)"
)
_END = re.compile(
    r"^(?:(?:ok|okay|well|dorin|brokk|now)\s+)*(?:that s |thats |that is |it s )?enough(?: (?:dorin|brokk|for (?:today|now)|caving|now|please|thanks?|you))*$"
    r"|\b(?:enough|done|finished)(?: with)?(?: the| this)? (?:caving|cave|exploring|trip)\b"
    r"|\b(?:stop|end|finish|quit|cancel) (?:the |this |our |my )?(?:caving|cave|caves|trip|cave trip|exploring)\b"
    r"|\bback to (?:work|digging|(?:the|your|my|our) tunnel)\b|\byou (?:can|may) (?:go|leave)(?: now| home| back)?$|\bgo home\b"
    r"|^(?:(?:thoi|ok|dorin)\s+)*du roi(?:\s+(?:dorin|nhe|nha|do|em|anh|ban))*$"
)
_END_VI = (
    "về đi", "về làm việc", "về lại hầm", "về hầm", "quay lại làm việc", "quay lại hầm", "kết thúc chuyến", "thôi đi hang",
    "nghỉ đi hang", "dừng đi hang",
)
_STAY = re.compile(r"\b(?:wait|stay|stand|remain|hold)\s+(?:right )?(?:here|there|still|on)\b"
                   r"|^(?:please )?wait(?: for me| a (?:bit|moment|minute|second)| \d+ \w+)?(?: please)?$")
_STAY_VI = ("đợi ở đây", "chờ ở đây", "đợi đây", "đứng đây", "đứng yên", "ở yên đây", "ở lại đây", "đợi ta", "đợi tôi", "chờ ta", "chờ tôi")
_FOLLOW = ("follow", "come with me", "come here", "come along", "come on", "keep up", "let's go", "move on",
           "đi theo", "theo ta", "theo tôi", "theo mình", "lại đây", "đi tiếp", "đi thôi")
_MORE = re.compile(r"\b(?:another|more|extend|longer|stay|renew|them|gia han|o lai)\b")
_ABOUT_TRIP = ("torch", "torches", "ore", "ores", "carry", "carrying", "fortune", "pickaxe", "đuốc", "quặng", "cuốc")
_NUMBERS = {"a": 1, "an": 1, "one": 1, "another": 1, "mot": 1, "two": 2, "hai": 2, "three": 3, "ba": 3}


def parse_minutes(message: str) -> int | None:
    """ "40 minutes", "1 tiếng", "another hour": minutes, or None when no time is named."""
    plain = _clean(strip_tags(message))
    if re.search(r"\bhalf (?:an |another )?hour\b|\bnua (?:tieng|gio)\b", plain):
        return 30
    m = re.search(r"\b(\d{1,5})\s*(?:more\s+)?(minutes?|mins?|m|phut|p|hours?|hrs?|h|tieng|gio)\b", plain)
    if m:
        return int(m[1]) * (60 if m[2][0] in "htg" else 1)
    m = re.search(rf"\b({'|'.join(_NUMBERS)})\s+(?:more\s+)?(?:hours?|tieng|gio)\b", plain)
    return _NUMBERS[m[1]] * 60 if m else None


def _ends_trip(text: str, plain: str) -> bool:
    """A clear end of the trip: no question ("khi nào về hầm?"), no refusal ("đừng về hầm")."""
    if mentions(text, "không đi hang nữa"):
        return True
    if is_doubtful(text) or (is_asking(text) and not is_polite_request(text)):
        return False
    return mentions(text, *_END_VI) or bool(_END.search(plain))


def parse_cave_order(message: str, intent: str, active: bool) -> str:
    """go | more | up | stay | halt | follow | give | giveall | dig | end | status, or "". Without a trip only go and give."""
    text = strip_tags(message)
    plain = _clean(text)
    refused = mentions(text, "no", "not", "never", "don't", "dont", "won't", "can't", "cannot", "không", "đừng", "chưa")
    ends = _ends_trip(text, plain)
    stays = not is_doubtful(text) and (bool(_STAY.search(plain)) or mentions(text, *_STAY_VI))
    if active and not ends:
        if _UP.search(plain) and not refused:
            return "up"  # "way out?" from somebody who is lost is no small talk
        if stays:
            return "stay"
        if intent in {"status", "queue_status"} or asks_trial_status(text) or (
            is_question(text) and not is_polite_request(text) and mentions(text, *_ABOUT_TRIP)
        ):
            return "status"
    minutes = parse_minutes(text)
    if not is_doubtful(text):
        if active and minutes and (_MORE.search(plain) or _GO.search(plain)):
            return "more"
        if active and re.fullmatch(r"(?:please )?(?:extend(?: (?:the|our) trip)?|stay (?:a bit |a little )?longer|gia han|them gio)", plain):
            return "more"
        # "hang" is a cave, "hàng" are goods and "hạng" is a rank: accents decide when there are any
        if _GO.search(plain) and not _END.search(plain) and ("hang" not in plain.split() or mentions(text, "hang")):
            return "follow" if active else "go"
        if _GIVE.search(plain):
            return "giveall" if _GIVE_ALL.search(plain) else "give"
    if not active:
        return ""
    if ends:
        return "end"
    if not is_doubtful(text):
        if _DIG.fullmatch(plain):
            return "dig"
        if intent == "resume" or mentions(text, *_FOLLOW):
            return "follow"
    return "halt" if intent == "pause" or is_stop_order(text) else ""


class CaveDeskMixin:
    """Mixed into WorldDirector beside the worker desk, whose helpers it uses."""

    def _caving(self: WorldDirector, contract: dict[str, str]) -> bool:
        return int(contract.get("cave", 0)) > 0

    async def _cave_turn(self: WorldDirector, p: str, contract: dict[str, str], text: str, intent: str) -> str:
        """The answer to anything about caving, or "" when the message is about something else."""
        order = parse_cave_order(text, intent, self._caving(contract))
        if not order:
            return ""
        if "cave" not in contract:
            return self._wmsg("cave_unavailable") if order == "go" else ""
        cid = contract["id"]
        mate = contract.get("cavewith", contract.get("owner", p))
        if self._caving(contract) and mate.lower() != p.lower() and order != "status":
            return self._wmsg("cave_with_other", owner=mate)
        if order in {"go", "more"}:
            return await self._cave_quote(p, contract, parse_minutes(text))
        if order == "status":
            return await self._cave_status(contract)
        res = parse_record(await self._worker_cmd(f"humanai dorin cave do {cid} {order}"))
        if order in {"give", "giveall"}:
            given = self._wmsg("cave_gave", count=res["n"]) if int(res.get("n", 0)) else ""
            full = self._wmsg("cave_full") if int(res.get("left", 0)) else ""
            return f"{given} {full}".strip() or self._wmsg("cave_nothing")
        if order == "end":
            return self._cave_over_line("ordered", res)
        return self._wmsg(f"cave_{res.get('mode', 'follow') if order == 'halt' else order}")

    async def _cave_quote(self: WorldDirector, p: str, contract: dict[str, str], minutes: int | None) -> str:
        want = PERIOD_MIN if minutes is None else minutes
        if not 0 < want <= MAX_MIN:
            return self._wmsg("err_cave_bad_time")
        want = -(-want // PERIOD_MIN) * PERIOD_MIN
        cid, active = contract["id"], self._caving(contract)
        st = parse_record(await self._worker_cmd(f"humanai dorin cave status {cid}"))
        if int(st.get("minutes", 0)) + want > MAX_MIN:
            return self._wmsg("err_cave_too_long")
        if not active:
            pos = await self.get_player_pos(p)
            if not pos:
                return self._wmsg("no_position")
            if pos[3] not in _CAVE_WORLDS:
                return self._wmsg("err_cave_world")
            if st.get("free") == "false":
                await self._worker_cmd(f"humanai dorin cave do {cid} wait")
                return f"{await self._queue_line(contract.get('owner', p), 'dorin')} {self._wmsg('cave_wait')}"
        percent = round(100 * max(1.0, float(contract.get("mult", 1))))  # a second miner costs more
        price = self.worker_catalog.get_price("dorin", "caving_emeralds", 6)
        cost = -(-price * (want // PERIOD_MIN) * percent // 100)
        self._arm_worker_confirm(p, "dorin", "cave", minutes=want, cost=cost)
        return self._wmsg("cave_ask_more" if active else "cave_ask", minutes=want, cost=cost)

    async def _cave_go(self: WorldDirector, p: str, contract: dict[str, str], minutes: int, cost: int) -> str:
        """After the yes. The mod takes the fee from credit or pay chest and starts in one step; else the player pays."""
        mate = f" {p}" if contract.get("owner", p).lower() != p.lower() else ""  # not his employer: he has to be told whom to follow
        if refusal := await self._pay_and_start(p, cost, f"humanai dorin cave start {contract['id']} {minutes} {cost}", "cave", "dorin", mate):
            return refusal
        await self.memory.set_kv(f"cave_went:{p.lower()}", True)
        here = self._active_workers.get(contract.get("worker", "dorin"))
        if here:  # he may still stand here from another owner's work: untagged words are now this player's
            here["owner"] = p
        return self._wmsg("cave_extended" if self._caving(contract) else "cave_started", minutes=minutes)

    async def _pay_and_start(self: WorldDirector, p: str, cost: int, cmd: str, words: str, wtype: str, tail: str = "") -> str:
        """Starts something that has its price: from credit or pay chest in one step with the start, else from the player's
        pack. "" when it began, otherwise the line that says why not; nothing is charged then."""
        async with self._worker_lock:
            token = self.memory.new_token()
            started, reply = await self._run_once(token, f"{cmd} false{tail}")
            if started is None:
                return self._wmsg(f"{words}_checking")
            await self._forget_ledger_tokens(token)
            if not started:
                self._check_cave_refusal(reply, pays_himself=True)
                claim = {"player": p, "fee": cost, "token": self.memory.new_token(), "wtype": wtype}
                try:
                    if not await self._pay_cave_from_pack(claim):
                        return self._wmsg(f"{words}_need_emeralds", cost=cost)
                except RconError as exc:  # whatever was taken is paid back by the purchase journal
                    log.warning("Payment of %s to %s is unclear: %s", p, wtype, exc)
                    return self._wmsg(f"{words}_checking")
                _, reply = await self._run_once(claim["token"], f"{cmd} true{tail}")
                started = await self._settle_cave_claim(claim)
                if started is None:
                    return self._wmsg(f"{words}_checking")
                if not started:
                    self._check_cave_refusal(reply)
                    return self._wmsg(f"{words}_refunded")
        return ""

    @staticmethod
    def _check_cave_refusal(reply: str, *, pays_himself: bool = False) -> None:
        """Raises for a "no" that has its own explanation. A pay chest that cannot pay is none: then the player does."""
        if any(u in reply for u in _UNKNOWN_COMMAND):
            raise WorkerUnreachable("the server mod does not know this order")
        if reply.startswith("ERR"):
            refusal = WorkerRefused(reply)
            if not (pays_himself and refusal.code in _NO_COIN):
                raise refusal

    @npc_purchase
    async def _pay_cave_from_pack(self: WorldDirector, claim: dict[str, Any]) -> bool:
        """The fee and the claim that it is still to be settled are saved in one step."""
        if not await self._take_emeralds_or_blocks(claim["player"], claim["fee"]):
            return False
        await transfer_purchase(self, kv={"cave_claims": [*(await self.memory.get_kv("cave_claims") or []), claim]})
        return True

    async def _settle_cave_claim(self: WorldDirector, claim: dict[str, Any]) -> bool | None:
        """Did the paid trip begin? If not, the fee goes back. None: the server cannot say yet, the claim stays."""
        started, _ = await self._run_once(claim["token"])
        if started is None:
            return None
        left = [c for c in await self.memory.get_kv("cave_claims") or [] if c["token"] != claim["token"]]
        owed = [] if started else self._emerald_stacks(claim["fee"])
        await self.memory.add_owed(claim["player"], owed, kv={"cave_claims": left})
        await self._forget_ledger_tokens(claim["token"])
        if owed:
            await self._deliver_owed_items(claim["player"])
        return bool(started)

    async def _settle_cave_claims(self: WorldDirector) -> None:
        for claim in await self.memory.get_kv("cave_claims") or []:
            async with self._worker_lock:
                if claim not in (await self.memory.get_kv("cave_claims") or []):
                    continue  # settled while we waited for the lock
                started = await self._settle_cave_claim(claim)
            if started is None:
                return
            wtype = claim.get("wtype", "dorin")
            yes, no = ("villagers_going", "villagers_refunded") if wtype == "odette" else ("cave_follow", "cave_refunded")
            await self._tell_owner(claim["player"], wtype, yes if started else no)

    # ------------------------------------------------------------------ what Dorin reports

    async def _cave_status(self: WorldDirector, contract: dict[str, str]) -> str:
        st = parse_record(await self._worker_cmd(f"humanai dorin cave status {contract['id']}"))
        name = self._worker_name(contract.get("worker", "dorin"))
        where = self._where_line(await self.get_player_pos(name)) if contract.get("online") == "true" else self._wmsg("cave_on_the_way")
        togo = int(st.get("need", 0)) - int(st.get("bond", 0))
        return " ".join((
            where, self._wmsg("cave_state", minutes=st.get("minutes", "0"), torches=st.get("torches", "0"), count=st.get("ore", "0")),
            self._wmsg("cave_fortune_soon", minutes=togo) if togo > 0 else self._wmsg("cave_fortune_now"),
        ))

    def _cave_over_line(self: WorldDirector, why: str, res: dict[str, str]) -> str:
        parts = [self._wmsg(f"cave_over_{why}")]
        if int(res.get("refund", 0)):
            parts.append(self._wmsg("cave_credit", cost=res["refund"]))
        if int(res.get("left", 0)):
            parts.append(self._wmsg("cave_left", count=res["left"]))
        elif int(res.get("gave", 0)):
            parts.append(self._wmsg("cave_gave", count=res["gave"]))
        return " ".join(parts)

    @staticmethod
    def _cave_place(words: list[str]) -> dict[str, str]:
        x, y, z = words[0].split(",")
        return {"x": x, "y": y, "z": z}

    async def _handle_cave_event(self: WorldDirector, player: str, wid: str, what: str, args: str) -> None:
        p, words = sanitize_player(player), args.split()
        if what == "over":
            line = self._cave_over_line("away" if words[0] == "away" else "time", parse_record(args))
            if player in self.online_players:
                await self._worker_say(p, wid, line)
            else:
                await self.memory.set_kv(f"cave_news:{p.lower()}", line)
        elif what in {"found", "heard"} and words[0] in _RARE:
            where = self._wmsg(f"cave_{words[2]}") if words[2] in {"above", "below"} else self._wmsg("cave_dir", dist=words[3], dir=words[2])
            await self._tell_owner(player, wid, f"cave_{what}", ore=_RARE[words[0]], where=where, **self._cave_place(words[1:]))
        elif what == "fortune":
            told = f"cave_fortune_told:{p.lower()}"
            if player in self.online_players and not await self.memory.get_kv(told):
                await self.memory.set_kv(told, True)
                await self._tell_owner(player, wid, "cave_fortune")
        elif what == "gave":
            await self._tell_owner(player, wid, "cave_gave", count=words[0])
        elif what in {"dig_failed", "up_failed"}:
            why = {"loose": "reach", "wait": "reach"}.get(words[0], words[0])
            await self._tell_owner(player, wid, f"cave_{what}", why=self._why_text(f"obstacle:{why}", words[1]))
        elif what == "up_lost":
            await self._tell_owner(player, wid, "cave_up_lost", **self._cave_place(words))
        elif what in {"ending", "no_torches", "full", "turn", "dug", "up_done", "up_stairs", "crowded"}:
            await self._tell_owner(player, wid, f"cave_{what}")

    async def _tell_cave_news(self: WorldDirector, p: str) -> None:
        """How a trip ended while the player was away."""
        news = await self.memory.get_kv(f"cave_news:{p.lower()}")
        if news:
            await self.memory.set_kv(f"cave_news:{p.lower()}", None)
            await self._worker_say(p, "dorin", news)
