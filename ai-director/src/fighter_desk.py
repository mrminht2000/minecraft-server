"""Captain Thorne's fighters on the director's side: who they are, how they fight, their pay chest and going on after the paid time.

The mod owns the pay chest and takes the Emeralds out of it (WorkerContractManager); here is what is said about it, and the
balance of paid turns. The pages about people for hire in Bram's catalogue are written here too.
"""

from __future__ import annotations

import logging
import re
import time
from typing import TYPE_CHECKING

from .guardrails import sanitize_player
from .worker_chat import (
    _CHEST_WORDS,
    ChestQuestion,
    _clean,
    asks_about_hiring,
    chest_question,
    complains,
    hiring_topics,
    is_asking,
    is_consent,
    is_doubtful,
    is_polite_request,
    is_question,
    is_refusal,
    looks_for_someone,
    mentions,
    strip_tags,
)
from .worker_desk import _HIRED_THROUGH, WorkerRefused, WorkerUnreachable, parse_record

if TYPE_CHECKING:
    from .world_director import ActiveRoamingNpc, WorldDirector

log = logging.getLogger("mc1.fighters")

FIGHTERS = ("sera", "finn", "elara", "garrick")
TACTICS = ("evade", "defend", "aggressive", "counter")
ASK_BEFORE_SEC = 180.0  # he asks whether to go on so long before the paid time ends
_ANSWER_LATER_SEC = 1800.0  # and a yes still counts so long after it

# First match wins: "don't attack unless they strike first" is about answering, not about avoiding.
_TACTIC_WORDS: tuple[tuple[str, re.Pattern[str]], ...] = tuple((k, re.compile(p)) for k, p in (
    ("counter", r"\b(?:counter|counter ?attack\w*|(?:fight|strike|hit) back|retaliate|(?:unless|only (?:if|when|after)) (?:\w+ ){0,3}(?:attack|hit|strike|struck|hurt)\w*"
                r"|only (?:fight|attack|strike|hit) (?:if|when|those|who|what|whoever)|phan cong|danh tra|chi danh khi|khi bi danh)\b"),
    ("evade", r"\b(?:evade|evasive|passive|(?:avoid|keep out of|stay out of|no)(?: \w+){0,2} (?:fight|fights|fighting|combat|battle|battles|danger|trouble|enemies|monsters)"
              r"|(?:don t|dont|do not|never|stop) (?:fight|fighting|attack|attacking)(?: (?:any\w*|them|back|now|monsters|mobs))*$"
              r"|(?:ne|lan) tranh|tranh ne|tranh (?:giao tranh|danh nhau|chien dau)|(?:dung|khong|ngung) (?:giao tranh|danh nhau|danh nua|tan cong)|(?:dung|ngung) danh)\b"),
    ("defend", r"\b(?:defensive|defensively|defen[cs]e|defend (?:only|mode|stance|tactic)|only defend|phong thu|the thu)\b|\bdefend$"),
    ("aggressive", r"\b(?:aggressive|aggressively|aggro|offensive|attack (?:everything|all|anything|everyone|mode|on sight|every \w+|freely)|hunt (?:them|everything|monsters)|all out"
                   r"|hung hang|hieu chien|chu dong (?:danh|tan cong)|tan cong (?:het|tat ca|moi|tu do|di)|danh (?:het|tat ca)|thay la danh|xong len)\b|^(?:tan cong|attack)$"),
))
_TACTIC_NOUN = re.compile(
    r"\b(?:tactics?|strategy|battle plan|combat (?:mode|style|stance)|fighting (?:mode|style|stance)|how (?:do|will|would) you fight|chien thuat|che do (?:chien dau|danh)|cach (?:danh|chien dau))\b")
# "hire someone strong", "how much are they?", "thuê giá bao nhiêu": asked of Thorne without a name or a craft
_WHOLE_ROSTER = re.compile(r"\b(?:hire|recruit|thue)\b(?! (?:an? )?(?:healer|archer|tank|guard|lancer|knight|bodyguard|nguoi hoi mau))|^how much (?:are|do) they\b")
_ABOUT_OTHERS = re.compile(r"^(?:the|those|these|that|they|he|she|it|this|bon|dam|no|chung no)\b")
_ALWAYS = re.compile(r"\b(?:always|every time|each time|automatic(?:ally)?|auto|from now on|without asking|don t ask|luon|mai mai|tu dong|tu gia han|khoi hoi|khong can hoi|moi lan)\b|\bby yourself\b")
_ABOUT_WORDS = ("tell me about", "about", "info", "information", "describe", "details", "introduce", "profile", "kể về", "nói về", "thông tin", "giới thiệu", "mô tả", "chi tiết")
_PEOPLE_WORDS = ("npc", "npcs", "fighter", "fighters", "companion", "companions", "mercenary", "mercenaries", "blades", "roster", "warriors", "your men", "your people",
                 "đồng đội", "chiến binh", "lính đánh thuê", "đấu sĩ", "người nào", "những ai", "lính", "fight at my side", "fight for me", "fight with me", "fight beside me")
_LISTS = re.compile(r"\b(?:who|which|what|list|show|tell|info\w*|any|how many|names?|introduce|ai|nao|gi|nhung|danh sach|thong tin|gioi thieu|liet ke|ke|xem|co ai)\b")
_BOOK = ("catalog", "catalogue", "book", "brochure", "cuốn sách", "danh mục", "sổ")


def parse_tactic(message: str) -> str:
    """ "be defensive", "né tránh đi", "only counter": the tactic he is told to follow, or ""."""
    text = strip_tags(message)
    plain = _clean(text)
    asks = is_question(text) or is_asking(re.sub(r"\b(?:if|when)\b", " ", text))  # "fight only if attacked" asks nothing
    if len(plain.split()) > 12 or _ABOUT_OTHERS.search(plain) or (asks and not is_polite_request(text)):
        return ""
    return next((k for k, words in _TACTIC_WORDS if words.search(plain)), "")


_ATTACK = re.compile(r"^(?:(?:please|now|go|hey|quick|come on|can you|could you|di|hay|mau) )*(?:attack|kill|shoot|slay|charge|strike|get (?=him|her|them|it)|giet|ban|danh|tan cong|xong len)\b(?! (?:me|him self)\b)")


def asks_tactic(message: str) -> bool:
    """ "what is your tactic?", "chiến thuật hiện tại là gì", "kill that creeper": about it, without naming one. Whom he strikes
    depends on his tactic alone."""
    text = strip_tags(message)
    plain = _clean(text)
    return not parse_tactic(message) and (
        bool(_TACTIC_NOUN.search(plain)) or complains(text) or bool(re.search(r"\bwhy\b.*\b(?:attack|fight)\w*\b", plain))
        or (bool(_ATTACK.search(plain)) and not is_doubtful(text) and (not re.search(r"\bban\b", plain) or mentions(text, "bắn") or text.isascii() and "ban con" in plain))
    )


def sets_pay_chest(message: str) -> bool:
    """ "this is your pay chest", "lấy lương ở rương này": the chest in sight, or the wish to choose one."""
    text = strip_tags(message)
    return mentions(text, *_CHEST_WORDS) and not is_question(text) and not is_doubtful(text) and not chest_question(text)


def fighters_named(message: str) -> list[str]:
    return [f for f in FIGHTERS if mentions(strip_tags(message), f)]


def asks_roster(message: str) -> bool:
    """ "who can I hire?", "thông tin các NPC của bạn", asked of Thorne: all his fighters."""
    text = strip_tags(message)
    return bool(_LISTS.search(_clean(text))) and (asks_about_hiring(text) or mentions(text, *_PEOPLE_WORDS)) and not fighters_named(text)


class FighterDeskMixin:
    """Mixed into WorldDirector."""

    def _init_fighter_desk(self: WorldDirector) -> None:
        self.companion_tactics: dict[str, str] = {}  # "owner:npc" -> tactic, kept for the next hire as well
        self.companion_auto: dict[str, bool] = {}  # "owner:npc" -> goes on by himself while the pay chest has enough
        self._extend_asked: dict[str, tuple[str, float]] = {}  # owner -> (npc, a yes counts until)

    async def _load_fighter_desk(self: WorldDirector) -> None:
        saved = await self.memory.get_kv("companion_tactics")
        self.companion_tactics = {str(k): str(v) for k, v in saved.items() if v in TACTICS} if isinstance(saved, dict) else {}
        auto = await self.memory.get_kv("companion_auto")
        self.companion_auto = {str(k): True for k, v in auto.items() if v} if isinstance(auto, dict) else {}

    async def _fighter_say(self: WorldDirector, player: str, cid: str, text: str) -> None:
        """In his own voice when he is there, as a note when he is not."""
        act = self.active_roaming.get(cid)
        cfg = self.roaming_cfgs[cid]
        p = sanitize_player(player)
        if act and act.is_companion:
            await self.rcon.npc_say(p, cfg["display_name"], cfg["title"], cfg["chat_color"], text, cfg["icon"],
                                    to_player=p, origin=act.mc_name, radius=28, bubble_host=act.mc_name)
        else:
            await self.rcon.system_notice(p, text, "aqua")

    # ------------------------------------------------------------------ tactics

    def _tactic_of(self: WorldDirector, owner: str, cid: str) -> str:
        return self.companion_tactics.get(f"{owner.lower()}:{cid}", "aggressive")

    async def _keep_tactic(self: WorldDirector, owner: str, cid: str, tactic: str) -> None:
        self.companion_tactics[f"{owner.lower()}:{cid}"] = tactic
        await self.memory.set_kv("companion_tactics", self.companion_tactics)

    async def _tell_tactic(self: WorldDirector, act: ActiveRoamingNpc) -> None:
        """What he was told before, to the mod: it forgets it when he leaves."""
        await self.rcon.command(f"humanai companionv2 tactic {act.mc_name} {self._tactic_of(act.owner_player, act.npc_id)}")

    async def _tactic_clicked(self: WorldDirector, player: str, cid: str, tactic: str) -> None:
        act = self.active_roaming.get(cid)
        if act and tactic in TACTICS and self._is_companion_of(act, player):
            await self._keep_tactic(act.owner_player, cid, tactic)
            await self._fighter_say(player, cid, self._msg(f"fighter_tactic_{tactic}"))

    async def _tactic_talk(self: WorldDirector, player: str, act: ActiveRoamingNpc, message: str) -> bool:
        if tactic := parse_tactic(message):
            reply = await self.rcon.command(f"humanai companionv2 tactic {act.mc_name} {tactic}") or ""
            if not reply.startswith("COMPANIONV2_TACTIC"):
                return False  # an older server mod has none
            await self._keep_tactic(act.owner_player, act.npc_id, tactic)
            await self._fighter_say(player, act.npc_id, self._msg(f"fighter_tactic_{tactic}"))
            return True
        if not asks_tactic(message):
            return False
        now = self._tactic_of(act.owner_player, act.npc_id)
        await self._fighter_say(player, act.npc_id, f"{self._msg(f'fighter_tactic_is_{now}')} {self._msg('fighter_tactic_hint')}")
        await self.rcon.command(f"humanai companionv2 tactics {sanitize_player(player)}")
        return True

    # ------------------------------------------------------------------ the pay chest

    async def _pay_chest_talk(self: WorldDirector, player: str, owner: str, cid: str, message: str) -> bool:
        """Choosing, asking about and finding the pay chest. One chest pays all fighters of a player."""
        text = strip_tags(message)
        asked = chest_question(text)
        try:
            if asked:
                if asked.kind == "role" and asked.role != "pay":
                    asked = ChestQuestion("all")
                line = await self._chest_answer(sanitize_player(player), cid, asked)
            elif not sets_pay_chest(text):
                return False
            elif re.search(r"\b(?:this|that|here|nay|kia|day|do)\b", _clean(text)):
                rec = parse_record(await self._worker_cmd(f"humanai companionv2 paychest {sanitize_player(owner)} {sanitize_player(player)}"))
                x, y, z = rec["pos"].split(",")
                line = f"{self._wmsg('chest_set_pay', x=x, y=y, z=z)} {self._msg('fighter_chest_holds', funds=rec.get('emeralds', '0'))}"
            else:
                await self._chest_answer(sanitize_player(player), cid, ChestQuestion("all"))
                line = self._msg("fighter_chest_how")
        except WorkerRefused as exc:
            line = self._refusal_line(exc)
        except (WorkerUnreachable, KeyError, ValueError):
            return False
        if not line:
            return False
        await self._fighter_say(player, cid, line)
        return True

    async def _pay_chest_funds(self: WorldDirector, owner: str) -> int | None:
        """Emeralds in the pay chest; None when there is none."""
        try:
            return int(parse_record(await self._worker_cmd(f"humanai companionv2 funds {sanitize_player(owner)}"))["emeralds"])
        except (WorkerRefused, WorkerUnreachable, KeyError, ValueError):
            return None

    def _charge_no(self: WorldDirector, owner: str, cid: str) -> dict[str, int]:
        return self.companion_bonds.setdefault(f"{owner.lower()}:{cid}", {"xp": 0, "day": 0, "today": 0})

    async def _pay_from_chest(self: WorldDirector, owner: str, cid: str, cost: int) -> int | None:
        """Takes `cost` Emeralds out of the pay chest and returns what goes to the balance: the cost, and what a broken block was
        worth more. None when the chest does not have it. The key makes a repeated order (lost answer, restart) take nothing twice;
        the caller saves the balance together with the counter that ends it."""
        bond = self._charge_no(owner, cid)
        cmd = f"humanai companionv2 charge {sanitize_player(owner)} {cost} {cid}{bond.get('charges', 0)}x{cost}"
        for attempt in range(2):
            try:
                paid = parse_record(await self._worker_cmd(cmd))
                break
            except WorkerRefused:
                return None
            except WorkerUnreachable as exc:
                if attempt:
                    log.warning("Pay of %s from %s's chest: %s", cid, owner, exc)
                    return None
        bond["charges"] = bond.get("charges", 0) + 1
        return cost + int(paid.get("back", 0))

    # ------------------------------------------------------------------ going on after the paid time

    async def _ask_to_go_on(self: WorldDirector, act: ActiveRoamingNpc, left: float) -> None:
        """Asked once, a few minutes before the end. A yes pays one turn, "always" lets him go on by himself."""
        owner, cost = act.owner_player, act.companion_unit_cost
        funds = await self._pay_chest_funds(owner)
        if self.companion_auto.get(f"{owner.lower()}:{act.npc_id}"):
            if funds is None or funds < cost:
                await self._fighter_say(owner, act.npc_id, self._msg("fighter_chest_low", cost=cost))
            return
        self._extend_asked[owner.lower()] = (act.npc_id, time.time() + left + _ANSWER_LATER_SEC)
        line = self._msg("fighter_ask_extend", time=self._companion_span(left), cost=cost)
        await self._fighter_say(owner, act.npc_id, line)
        await self.rcon.system_notice(owner, self._msg(
            "fighter_how_paid" if funds is not None and funds >= cost else "fighter_how_paid_bag", target=act.npc_id, npc=act.display_name), "yellow")

    async def _go_on_by_himself(self: WorldDirector, act: ActiveRoamingNpc) -> None:
        """At the end of the paid time, when he was told to go on always: one more turn out of the pay chest."""
        key = f"{act.owner_player.lower()}:{act.npc_id}"
        if act.companion_prepaid_emeralds >= act.companion_unit_cost or not self.companion_auto.get(key):
            return
        got = await self._pay_from_chest(act.owner_player, act.npc_id, act.companion_unit_cost)
        if got is not None:
            act.companion_prepaid_emeralds += got

    def _yes_still_counts(self: WorldDirector, act: ActiveRoamingNpc) -> None:
        """He went on by himself until the chest was empty: filled again, a yes brings him back. A no before stays a no."""
        if self.companion_auto.get(f"{act.owner_player.lower()}:{act.npc_id}"):
            self._extend_asked[act.owner_player.lower()] = (act.npc_id, time.time() + _ANSWER_LATER_SEC)

    async def _answers_going_on(self: WorldDirector, player: str, message: str, cid: str) -> bool:
        """His answer to "shall I stay?", and "always go on" or "do not go on by yourself" at any time."""
        text, plain = strip_tags(message), _clean(strip_tags(message))
        who, until = self._extend_asked.get(player.lower(), ("", 0.0))
        asked = who == cid and time.time() <= until
        always = bool(_ALWAYS.search(plain))
        auto_key = f"{player.lower()}:{cid}"
        about = bool(re.search(r"\b(?:extend\w*|renew\w*|gia han|go on|going on|stay)\b", plain)) or plain in {"always", "luon", "luon luon"}
        # "always, don't ask": that "don't" refuses nothing
        doubt = is_doubtful(re.sub(r"(?i)\b(?:and )?(?:don'?t|do not|đừng|khỏi|không cần) (?:ask|hỏi)\b.*", "", text).strip(" ,.") or "yes")
        no = is_refusal(message) or doubt or bool(re.search(r"\b(?:stop|don t|dont|do not|dung|khong|thoi)\b.*\b(?:auto\w*|tu dong|tu gia han|always|luon)\b", plain))
        if always and no and about and self.companion_auto.pop(auto_key, None):
            await self.memory.set_kv("companion_auto", self.companion_auto)
            await self._fighter_say(player, cid, self._msg("fighter_auto_off"))
            return True
        if always and not no and not is_question(text) and (about or asked):
            self._extend_asked.pop(player.lower(), None)
            self.companion_auto[auto_key] = True
            await self.memory.set_kv("companion_auto", self.companion_auto)
            line = self._msg("fighter_auto_on")
            if await self._pay_chest_funds(player) is None:
                line += f" {self._msg('fighter_chest_how')}"
            await self._fighter_say(player, cid, line)
            if asked:
                await self._extend_one_turn(player, cid)
            return True
        if not asked:
            return False
        if is_consent(message):
            self._extend_asked.pop(player.lower(), None)
            await self._extend_one_turn(player, cid)
            return True
        if is_refusal(message):
            self._extend_asked.pop(player.lower(), None)
            await self._fighter_say(player, cid, self._msg("fighter_goes_then"))
            return True
        return False

    async def _extend_one_turn(self: WorldDirector, player: str, cid: str) -> None:
        act = self.active_roaming.get(cid)
        mine = act if act and act.is_companion and act.owner_player.lower() == player.lower() else None
        ok, note = await self._prepay_companion_turns(player, mine, 1)
        await self.rcon.system_notice(player, note, "aqua" if ok else "yellow")
        if ok:
            await self._fighter_say(player, cid, self._msg("fighter_stays"))
        else:  # he may fill the chest and say yes again
            self._extend_asked[player.lower()] = (cid, time.time() + _ANSWER_LATER_SEC)

    async def _plain_answer_going_on(self: WorldDirector, player: str, message: str) -> bool:
        """A "yes" without a name, when nobody else stands near who may be meant."""
        who, until = self._extend_asked.get(player.lower(), ("", 0.0))
        if not who or time.time() > until or message.lstrip().startswith(("@", "!")) or player.lower() in self._pending_hire_offers:
            return False
        if not (is_consent(message) or is_refusal(message) or _ALWAYS.search(_clean(message))) or self._speaks_to_a_player(player, message):
            return False
        pos = self.player_positions.get(player)
        if pos and self._has_other_real_player_near(player, pos[:3], pos[3]):
            await self.rcon.system_notice(player, self._msg("yes_needs_name", npc=self._companion_name(who), target=who), "yellow")
            return True
        return await self._answers_going_on(player, message, who)

    # ------------------------------------------------------------------ who they are

    async def _fighter_state(self: WorldDirector, player: str, cid: str) -> str:
        act = self.active_roaming.get(cid)
        if act and act.is_companion:
            if act.owner_player.lower() != player.lower():
                return self._msg("fighter_with", owner=act.owner_player)
            paid = max(0.0, act.companion_expires_at - time.time()) + act.companion_prepaid_emeralds // max(1, act.companion_unit_cost) * 1200
            return self._msg("fighter_with_you", time=self._companion_span(paid), tactic=self._msg(f"fighter_name_{self._tactic_of(player, cid)}"))
        if self._companion_rests(cid):
            return self._msg("fighter_rests")
        return self._msg("fighter_waits_you" if self.paused_companions.get(player.lower(), {}).get("npc_id") == cid else "fighter_free")

    async def _fighter_prices(self: WorldDirector, player: str) -> str:
        rep = await self.memory.get_reputation(player, "wild_rangers")
        if not self.settings.companion_v2:
            return self._msg("fighter_price_one", cost=self._companion_price("veteran", rep))
        return self._msg("fighter_price", recruit=self._companion_price("recruit", rep), veteran=self._companion_price("veteran", rep), elite=self._companion_price("elite", rep))

    async def _fighter_card(self: WorldDirector, player: str, cid: str) -> list[str]:
        """Everything a player wants to know before hiring this one."""
        return [
            self._msg("fighter_head", npc=self._companion_name(cid), does=self.lore.about(cid)),
            self._msg(f"fighter_kit_{cid}"),
            await self._fighter_prices(player),
            self._msg("fighter_level", level=self._companion_level(player, cid), limit=5),
            await self._fighter_state(player, cid),
        ]

    async def _fighter_roster(self: WorldDirector, player: str) -> list[str]:
        lines = [self._msg("fighter_line", npc=self._companion_name(cid), does=self.lore.about(cid), state=await self._fighter_state(player, cid)) for cid in FIGHTERS if cid in self.roaming_cfgs]
        return [*lines, await self._fighter_prices(player), self._msg("fighter_ask_one"), self._for_hire_line("thorne", own=False)]

    async def _fighter_question(self: WorldDirector, player: str, npc_id: str, message: str) -> tuple[str, list[str]]:
        """What a merchant says about Thorne's fighters, and the lines that follow it; ("", []) when he was asked something else.

        Answered from what is true now and not by the language model: it only ever repeated all four names."""
        text = strip_tags(message)
        named = [f for f in fighters_named(text) if f != npc_id and f in self.roaming_cfgs]
        if npc_id == "thorne" and mentions(text, *_BOOK) and not self.lore.rule(npc_id, message):
            line = await self._give_people_book(player)
            return (line, []) if line else ("", [])
        if self.lore.rule(npc_id, message) or (is_doubtful(text) and not is_question(text)):
            return "", []  # "what if Sera dies?", "which one is stronger?": there is a fact for that
        if named:
            about = mentions(text, *_ABOUT_WORDS) or is_question(text) or is_asking(text) or _clean(text) in named
            if not about or looks_for_someone(text) and not mentions(text, *_ABOUT_WORDS) and not re.match(r"who (?:is|are)\b|.*\bla ai\b", _clean(text)):
                return "", []  # a wish to hire gets the offer
            lines = [ln for cid in named[:2] for ln in await self._fighter_card(player, cid)]
            if npc_id != "thorne":
                return self._wmsg("guide_where", merchant="Thorne", where=self._merchant_whereabouts(player, "thorne")), lines
            return self._msg("fighter_intro_one" if len(named) == 1 else "fighter_intro_some"), lines
        if npc_id == "thorne" and (asks_roster(message) or _WHOLE_ROSTER.search(_clean(text))) and not set(hiring_topics(message)) - {"companion"}:
            return self._msg("fighter_intro_all"), await self._fighter_roster(player)
        return "", []

    # ------------------------------------------------------------------ their pages in the catalogue

    async def _give_people_book(self: WorldDirector, player: str) -> str:
        p = sanitize_player(player)
        reply = await self.rcon.command(f"humanai builder catalog {p} {await self._cedric_discount(p)} @people") or ""
        if not re.match(r"CATALOG (?:given|held)", reply):
            return ""
        await self._send_people(player)
        return self._msg("fighter_book")

    async def _send_people(self: WorldDirector, player: str) -> None:
        """One page for each NPC for hire, as things are for this player now, then the book opens at them."""
        p, first = sanitize_player(player), True
        for name, button, command, text in await self._people_pages(player):
            clean = [s.replace("|", " ").replace("/", " ").replace("\n", " ") for s in (name, button)]
            body = "/".join(ln.replace("|", " ").replace("/", " ") for ln in text.split("\n"))
            await self.rcon.command(f"humanai people add {p} {str(first).lower()} {clean[0]}|{clean[1]}|{command}|{body}")
            first = False
        await self.rcon.command(f"humanai people open {p}")

    async def _people_pages(self: WorldDirector, player: str) -> list[tuple[str, str, str, str]]:
        out = []
        prices = await self._fighter_prices(player)
        for cid in FIGHTERS if self._takes_work("companion") else ():
            if cid not in self.roaming_cfgs:
                continue
            act = self.active_roaming.get(cid)
            mine = bool(act and self._is_companion_of(act, player))
            does = self.lore.about(cid)
            out.append((cid.capitalize(), "Tactics" if mine else "", f"/ally {cid}" if mine else "", "\n".join((
                f"{does[:1].upper()}{does[1:]}.", prices, self._msg("fighter_level", level=self._companion_level(player, cid), limit=5),
                await self._fighter_state(player, cid), self._msg("people_through", merchant="Thorne")))))
        contracts: list[dict[str, str]] = []
        try:
            contracts = await self._list_worker_contracts()
        except WorkerUnreachable as exc:
            log.info("No contracts for the catalogue: %s", exc)
        for wtype in ("mira", "tomas", "dorin", "odette", "kestrel", "bram"):
            if not self._takes_work(wtype):
                continue
            merchant = _HIRED_THROUGH.get(wtype, "")
            line = (await self._hireling_line(wtype, player, merchant)).split("\n")[0]
            hirer = next((c.get("owner", "") for c in contracts if c.get("type") == wtype), "")
            if wtype == "bram":
                hirer = self._bram_boss(player) or next(iter(self.active_builders), "")
            bond = await self._bond(player, wtype)
            lines = [line, self._msg("people_bond", level=self._wmsg(f"bond_level_{bond['level']}")) if "level" in bond else "",
                     (self._msg("people_yours") if hirer.lower() == player.lower() else self._msg("people_busy", owner=hirer)) if hirer else self._msg("people_free"),
                     self._msg("people_through", merchant=self._short_npc_name(merchant)) if merchant else ""]
            has_chests = wtype in ("mira", "tomas", "dorin", "odette", "bram") and bool(hirer) and (self.together or hirer.lower() == player.lower())
            out.append((self._worker_first_name(wtype), "Chests" if has_chests else "", f"/chests {wtype}" if has_chests else "", "\n".join(ln for ln in lines if ln)))
        return out
