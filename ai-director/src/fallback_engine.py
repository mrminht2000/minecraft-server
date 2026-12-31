"""Deterministic Rule-Based Fallback Engine for MC1 Living World NPCs.

Always speaks authentic Western High Fantasy English matching each character's
voice, while understanding natural English and Vietnamese player chat with ZERO
command prefixes required (natural trading, toll payment, haggling, bounties).
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, replace
from difflib import get_close_matches
from typing import Any, Callable

from .llm_brain import NpcDecision
from .lore import asks_weather, chat_topic, is_question_like
from .personality import evaluate_message_resonance, is_guild_traitor
from .quest_ledger import asks_for_quest, detect_quest_chat_intent, is_quest_turn_in, names_quest
from .worker_chat import (
    _clean,
    asks_about_hiring,
    complains,
    detect_worker_chat_intent,
    ends_companion_contract,
    find_mention,
    is_asking,
    is_consent,
    is_declining,
    is_doubtful,
    is_polite_request,
    is_question,
    is_refusal,
    is_trial_order,
    looks_for_someone,
    is_stop_order,
    mentions,
    parse_companion_order,
    parse_sell_order,
    shows_area,
    strip_tags,
)


@dataclass
class FallbackContext:
    npc_id: str
    player: str
    message: str
    reputation: int = 0
    stance: str = "neutral"
    unclaimed_bounties: int = 0
    vip_unlocked: bool = False
    recent_events: list[dict[str, Any]] | None = None
    death_leaderboard: list[tuple[str, int]] | None = None
    familiarity: str = "Stranger"
    mood: str = "neutral"
    trust_score: int = 0
    nemesis_rank: int = 0
    active_quest_summary: str = ""
    known_facts: list[str] | None = None
    mythic_offer_id: str = ""
    mythic_offer_label: str = ""
    special_deal_id: str = ""
    special_deal_label: str = ""
    live_world: dict[str, Any] | None = None
    syndicate_rep: int | None = None
    low_rep_lines: dict[str, list[str]] | None = None
    guide_line: str = ""  # answer about hirelings or other NPCs, ready to speak
    lore_line: str = ""  # answer about the realm or the NPC itself, or small talk, ready to speak
    line_picker: Callable[[str, list[str]], str] | None = None
    history: list[dict[str, str]] | None = None  # the talk so far
    heard: list[str] | None = None  # in his own voice, to a remark that asks for nothing
    unclear: list[str] | None = None  # in his own voice, to a question he has not understood: nobody answers that with a sales pitch


_WORD_ENDINGS = ("s", "es", "d", "ed", "ing", "er", "ers")


def _forms(k: str) -> tuple[str, ...]:
    return (k, *(k + end for end in _WORD_ENDINGS)) if len(k) >= 4 and k.isascii() else (k, f"{k}s")


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    """Whole words only, longer ones also as "guards", "cursed" or "guarding". Typed accents count, so "không" is
    not "kho" and "giờ" is not "gió"."""
    return any(mentions(text, *_forms(k)) if any(ch.isalnum() for ch in k) else k in text for k in keywords)


def _has_accented(text: str, *words: str) -> bool:
    """For short words that mean something else without their accents: "gỗ" is not "go", "mưa" is not "mua"."""
    return any(re.search(rf"(?<!\w){w}(?!\w)", text) for w in words)


# What each of God's powers costs, and the words that order it. True: it takes something from the player.
_GOD_TERMS: dict[str, tuple[bool, str, str]] = {
    "astral_recall": (True, "Astral Recall bears thee to thy bed for 4 Emeralds or 8 Gold.", "recall me"),
    "astral_tether": (True, "Astral Tether asks 2 Ender Pearls and 8 Emeralds or 12 Gold.", "tether me to a friend's name"),
    "tribute": (True, "A tribute is 4 Gold or 4 Emeralds, for Divine Favor and Luck.", "accept my tribute"),
    "haste": (True, "8 Gold or 16 Lapis grant Haste II for 4 minutes.", "accept my tribute for haste"),
    "explore": (True, "8 Gold or 16 Lapis grant night sight and water breath for 5 minutes.", "accept my tribute to explore"),
    "absolution": (True, "Absolution asks 12 Emeralds and 1 Golden Apple, and mends thy Guild name.", "grant me absolution"),
    "mend": (True, "Mend Spark asks 6 Amethyst Shards or 8 Gold to restore the item in thy hand.", "mend my gear"),
    "celestial_decree": (False, "A Decree: slay 1 outlaw for 15 Favor, 2 Golden Apples and 8 Emeralds.", "give me a decree"),
    "set_weather_clear": (False, "Once a day I may part the clouds for thee.", "clear the storm"),
    "set_time_day": (False, "Once a day I may summon the dawn for thee.", "summon dawn"),
    "heal_and_feed": (False, "I can close thy wounds and still thy hunger, once in 20 minutes.", "heal me"),
    "clear_hostile_nearby": (False, "I can banish the monsters near thee, once in 30 minutes.", "banish the monsters"),
    "buff_minor": (False, "I can lend thee a brief ward: {power}.", "bless me with {power}"),
    "grant_blessing": (False, "I can grant humble supplies once an hour: {power}.", "give me {power}"),
}
_WISH_RE = re.compile(
    r"^(?:please )?(?:can|could|would|will) you\b|^(?:please )?(?:can|could|may) i (?:have|get)\b"
    r"|(?:được không|duoc khong)\W*$"
)


# The words that order a power which costs something. "I recall that day" and "I offer you my thanks" order none.
_ME = r"(?:me|us|toi|con|em|minh|ta|tui)"
_PAID_ORDER: dict[str, re.Pattern[str]] = {k: re.compile(p) for k, p in {
    "astral_recall": rf"\b(?:recall|teleport|tp|take|bring|send|carry|bear|get) {_ME} (?:back )?(?:to )?(?:my |the )?(?:home|bed|spawn|house|base)\b|\brecall me\b|^(?:please )?(?:astral )?recall(?: please| now)?$|\b(?:tp|teleport) (?:home|spawn)\b"
                     rf"|\b(?:want|like|need|wish) (?:thee |you )?to (?:go|get|return|be) (?:back )?home\b|\bdua {_ME} ve\b|\b(?:muon|cho {_ME}|can) (?:di )?(?:dich chuyen )?ve (?:nha|giuong|spawn)\b|^(?:dich chuyen )?ve (?:nha|giuong|spawn)\b",
    "astral_tether": rf"\btether\b|\b(?:teleport|tp|take|bring|send|get) {_ME} to\b|\b(?:teleport|tp) to\b|\b(?:dich chuyen|tp|dua {_ME}) (?:toi|den|qua)\b",
    "tribute": r"\b(?:accept|take|receive) (?:my|this|our|these) (?:humble )?(?:tribute|offering)\b|\b(?:offer|make|bring|give|pay)\b(?: (?:you|thee|a|an|my|this|some|to))* (?:tribute|offering)\b|^(?:a )?(?:tribute|offering)(?: please)?$|\b(?:dang le|cong nap|te le|nhan le vat)\b|\bcung \d+ (?:vang|gold|emerald)\b",
    "absolution": r"\b(?:grant|give|want|need|beg|ask|seek)\b(?: (?:me|us|for|you|thy|your))* absolution\b|^absolution(?: please)?$|\babsolve me\b|\b(?:cleanse|forgive|wash)(?: away)? my sins?\b|\b(?:want|wish|like|need) to (?:repent|atone)\b|\b(?:rua toi|chuoc toi|xoa thu)\b",
    "mend": r"\b(?:mend|repair|fix) (?:my|this|the|it|these)\b|^(?:mend|repair)(?: please)?$|\bsua (?:giup |ho |cho )*(?:\w+ )?(?:do|kiem|giap|cup|riu|khien|cai nay)\b",  # "do" is "đồ" (gear)
}.items()}
# Dawn and clear skies come over everybody, so talk about the rain is no wish either.
_SKY_ORDER = re.compile(r"\b(?:clear|stop|end|part|banish|make|set|summon|bring|skip|turn|want|wish|need|please)\b|\b(?:tanh|het|ngung|dung|quang|xin|cho|xua|lam)\b|\bmua (?:qua|hoai|mai|to)\b")
# "I built a boat", "a creeper blew up my house": he tells something and wants nothing
_JUST_TELLS = re.compile(r"^(?:i|we|my|our|the|a|an|this|that|it|he|she|they|there|your?|toi|minh|em|con|nha toi)\b|\b(?:yesterday|hom qua)\b")
_IN_NEED = re.compile(
    r"\b(?:need|want|wish|help|please|give|grant|can t|cannot|dying|hurt|hungry|starving|low|attack\w*|surround\w*|chas\w*|burning|on fire|fell|drown\w*|"
    r"too|stuck|save|let|cuu|giup|cho|xin|doi|sap chet|it mau|vay|nhieu|muon|can|broken|broke|sinned)\b"
)
_SEEKS = re.compile(r"\b(?:where|find|nearest|closest|guide|lead|show|way to|go to|take me|locate|search|tim|o dau|gan nhat|dan|chi duong|nearby|near)\b")
_PAID_ORDER |= {"haste": _PAID_ORDER["tribute"], "explore": _PAID_ORDER["tribute"]}


_PAST = re.compile(r"\b(?:yesterday|already|hom qua)\b|\b(?:da|vua|moi) (?:dang|cong|ve|sua|te)\b")


def _orders_power(kind: str, text: str) -> bool:
    return bool(_PAID_ORDER[kind].search(_clean(text))) and not _PAST.search(_clean(text))


def calls_god_over(message: str) -> bool:
    """ "come here", "lại đây"; "ở lại đây" (stay here) is the opposite."""
    return not is_doubtful(message) and not mentions(message, "ở lại") and mentions(
        message, "come here", "come to me", "come down", "come closer", "lại đây", "qua đây", "tới đây", "đến đây", "xuống đây", "lại gần")


def unless_ordered(dec: NpcDecision, player: str, message: str, *, paid_only: bool = False) -> NpcDecision:
    """God acts on a wish, never on a question or a refusal: those get the terms and the words that order the power.
    "Can you heal me?" is a wish as long as the power is free. What costs something needs its order in so many words."""
    args = dec.args if isinstance(dec.args, dict) else {}
    kind = str(args.get("kind", "tribute")) if dec.tool == "divine_offering" else dec.tool
    paid, terms, order = _GOD_TERMS.get(kind, (False, "", ""))
    text = re.sub(r"@?\b(?:god|aetherion)\b[,:]?", " ", message.lower()).strip()
    asking = is_asking(text)
    if asking and not paid and _WISH_RE.search(text):
        asking = is_asking(_WISH_RE.sub("", text).rstrip("?!. "))
    declining = is_declining(text)
    asking = asking or (paid and not declining and not _orders_power(kind, text))
    shared = dec.tool in {"set_weather_clear", "set_time_day"}
    asking = asking or (shared and not _SKY_ORDER.search(_clean(text)))
    if not terms or (paid_only and not paid and not declining and not shared) or not (asking or declining):
        return dec
    dec.offer = (dec.tool, args) if paid and not declining else None
    power = str(args.get("effect") or args.get("item") or "").split(":")[-1].replace("_", " ")
    dec.speech = (
        f"As thou wilt, {player}. I stay my hand." if declining
        else f"{terms} Say '{order}' if thou wish it, {player}.".replace("{power}", power)
    )
    dec.tool, dec.args, dec.memory_note = "none", {}, ""
    return dec


_COMPLAINT = re.compile(
    r"\b(?:you (?:dont|do not|didnt|did not) (?:understand|get|listen)|(?:not|isnt) what i (?:asked|said|meant)|repeat\w*|same (?:thing|answer|line)"
    r"|khong hieu|chang hieu|khong phai y|lap lai|lap di lap lai|noi lai mai|tra loi sai|khong dung cau hoi)\b"
)
_FOLLOW_UP = re.compile(
    r"\b(?:why|how|where|when|which|what about|tell me more|tai sao|vi sao|sao|bao nhieu|gia|dau|cai nao|khi nao|"
    r"bao gio|the nao)\b|^(?:the )?con\b"
)


def is_follow_up(message: str) -> bool:
    """ "why?", "giá bao nhiêu?", "where is it": too short to be understood without what was said before."""
    text = _clean(strip_tags(message))
    return len(text.split()) <= 6 and bool(_FOLLOW_UP.search(text))


def fallback_decide(ctx: FallbackContext, default_speech: str) -> NpcDecision:
    """Produce an in-character response + action without LLM, matching English or Vietnamese."""
    dec = _scripted_decide(ctx, default_speech)
    said = "\n".join(t["content"] for t in ctx.history or [] if t["role"] == "assistant")
    asks_wares = mentions(ctx.message, "sell", "wares", "goods", "buy", "price", "trade", "bán", "mua", "giá", "hàng") and not _BOUGHT.search(_clean(ctx.message))
    before = [t["content"] for t in ctx.history or [] if t["role"] == "user"]
    bare_price = chat_topic(ctx.message) == "price"
    if before and (dec.stock or bare_price) and is_follow_up(ctx.message) and is_asking(ctx.message):  # "how much?" after "I need a saddle"
        again = _scripted_decide(replace(ctx, message=f"{strip_tags(before[-1])} {ctx.message}"), default_speech)
        if again.tool == "execute_trade":  # the director names the price: a question buys nothing
            return again
    if not dec.stock:
        return dec
    if ctx.npc_id in _WARES and said and (ware := _picked_from_list(ctx.message, said)):
        return _scripted_decide(replace(ctx, message=f"how much is {ware}?"), default_speech)
    question = is_question_like(ctx.message)
    complaint = bool(ctx.heard) and bool(_COMPLAINT.search(_clean(strip_tags(ctx.message))))

    def say(pool: list[str], key: str) -> NpcDecision:
        fresh = [s for s in pool if s not in said] or pool
        dec.speech = ctx.line_picker(key, fresh) if ctx.line_picker else random.choice(fresh)
        return dec

    if ctx.heard and (is_refusal(ctx.message) or (is_declining(ctx.message) and not question)):
        dec.speech = f"As thou wilt, {ctx.player}." if ctx.npc_id == "god_aetherion" else f"As you wish, {ctx.player}."
        return dec
    if ctx.heard and is_consent(ctx.message):
        dec.speech = f"Yes to what, {ctx.player}? Name it, and we shall see."
        return dec
    if ctx.heard and not question and not asks_wares and not complaint:
        return say(ctx.heard, "heard")
    if ctx.unclear and dec.speech not in ctx.unclear and (question or (said and (not ctx.heard or not asks_wares or dec.speech in said))):
        if complaint and "Forgive me" not in said:
            dec.speech = f"Forgive me, {ctx.player}. Ask me one thing at a time: a ware, a price, a place or a name."
            return dec
        return say(ctx.unclear, "unclear")
    return dec


_ORDINALS = tuple(re.compile(rf"\b(?:{p})\b") for p in (
    r"first|1st|number 1|thu nhat|dau tien|so 1", r"second|2nd|number 2|thu hai|thu 2|so 2", r"third|3rd|number 3|thu ba|thu 3|so 3",
    r"fourth|4th|number 4|thu tu|thu 4|so 4", r"fifth|5th|number 5|thu nam|thu 5|so 5",
))


def _picked_from_list(message: str, said: str) -> str:
    """ "The second one", after "I sell: ...": the name of that ware, or ""."""
    lists = re.findall(r"^I sell: (.+?)\.?$", said, re.MULTILINE)
    plain = _clean(strip_tags(message))
    if not lists or len(plain.split()) > 7:
        return ""
    wares = re.split(r"(?<=\)), ", lists[-1])
    at = len(wares) - 1 if re.search(r"\b(?:the last|cuoi cung)\b", plain) else next((i for i, o in enumerate(_ORDINALS) if o.search(plain)), len(wares))
    return re.sub(r"^\d+x | \(.*", "", wares[at]) if at < len(wares) else ""


def _scripted_decide(ctx: FallbackContext, default_speech: str) -> NpcDecision:
    dec = _persona_decide(ctx, default_speech)
    scorned = ctx.low_rep_lines is not None and is_guild_traitor(ctx.reputation)
    # Orders, prices and refusals stand; where the persona has only its standing line, a real answer is better.
    sellers = who_sells(ctx.message)
    if ctx.lore_line and dec.reputation_delta >= 0 and not scorned and not dec.final and (
        dec.tool == "none" or (dec.tool == "set_weather_clear" and asks_weather(ctx.message))
        or (sellers and ctx.npc_id not in sellers and dec.tool != "quest_info")
        or (dec.tool == "list_blueprints" and (chat_topic(ctx.message) == "past" or re.match(r"(?:how (?:do|can) i|lam sao)\b", _clean(strip_tags(ctx.message)))))
    ):
        return NpcDecision(ctx.lore_line, dec.emotion, "none", {}, dec.reputation_delta, "")
    if ctx.npc_id == "god_aetherion":
        return unless_ordered(dec, ctx.player, strip_tags(ctx.message).lower())
    return dec


def _persona_decide(ctx: FallbackContext, default_speech: str) -> NpcDecision:
    msg = ctx.message.lower().strip()
    npc = ctx.npc_id

    if npc == "god_aetherion":
        return _god_fallback(ctx.player, msg, ctx.live_world)
    if npc == "bram":
        return _builder_fallback(ctx.player, ctx.message, ctx.live_world)
    if npc in {"sera", "finn", "elara", "garrick"}:
        return _companion_fallback(ctx, msg, default_speech)
    if npc in {"garrett", "riven", "vexia", "kaelen", "rowan", "malakor", "ignis", "valkyr", "malrec", "vanguard", "duskshot", "acolyte", "morrigan", "corvus", "thalassa", "zahir", "bjorn", "kiana", "sylas", "pip", "rosalind", "talon", "brute", "doc"}:
        return _roaming_fallback(ctx, msg, default_speech)
    if npc in {"barnaby", "orin", "lyra", "aldric", "vesper", "cedric", "eldrin", "thorne", "freya", "xylar", "valen"}:
        return _role_fallback(ctx, msg, default_speech)

    speech = default_speech
    return NpcDecision(
        speech=speech,
        emotion="neutral",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )


# =============================================================================
# 1. NPC GOD: Seraph Aetherion Deterministic Script
# =============================================================================
def _god_fallback(player: str, msg: str, live_world: dict[str, Any] | None = None) -> NpcDecision:
    # Strip @god / @aetherion mention prefix before keyword checks
    clean_msg = re.sub(r"@?(god|aetherion)\b", "", msg, flags=re.IGNORECASE).strip() or msg
    lw = live_world or {}
    other_players = lw.get("other_players") or []
    active_npcs = lw.get("active_npcs") or []
    plain = _clean(clean_msg)
    tells = not is_question(clean_msg) and not _IN_NEED.search(plain) and bool(_JUST_TELLS.search(plain) or re.search(r"\b(?:is|are|was|were)\b", plain))
    seeks = not is_declining(clean_msg) and (bool(_SEEKS.search(plain)) or len(plain.split()) <= 3) and not re.match(r"what (?:is|are)\b", plain)
    unclear = NpcDecision(
        stock=True,
        speech=random.choice([
            f"Speak thy need plainly, {player} — counsel, guidance, or a humble blessing?",
            f"Peace unto thee, {player}. Ask of time, friends, landmarks, or survival.",
        ]),
        emotion="solemn", tool="none", args={}, reputation_delta=0, memory_note="",
    )

    beasts = _has_any(clean_msg, ("monster", "mobs", "creeper", "zombie", "skeleton", "spider", "quái"))
    if not tells and not beasts and (not is_question(clean_msg) or is_polite_request(clean_msg)) and (
        re.search(r"\b(?:kill|slay|smite|kick|punish|jail|giet)\b", plain) or (re.search(r"\bban\b", clean_msg) and any(mentions(clean_msg, op["name"]) for op in other_players))
    ):
        return NpcDecision(f"I raise no hand against any soul at another's bidding, {player}.", "solemn", "none", {}, 0, "", final=True)

    # What he cannot do is said, not passed over
    if re.search(r"\b(?:make|start|bring|want|send|call|cho|goi)\b(?: \w+){0,2} (?:rain|storm|thunder|mua|bao)\b", plain) and not is_declining(clean_msg):
        return NpcDecision(f"I part storms, {player}; I call none.", "solemn", "none", {}, 0, "", final=True)
    if re.search(r"\b(?:make|set|bring|skip to|cho troi)\b(?: it| the)? (?:night|toi)\b", plain):
        return NpcDecision(f"Dawn I may summon, {player}. Night finds its own way.", "solemn", "none", {}, 0, "", final=True)
    if re.search(r"\b(?:sword|pickaxe|axe|shovel|hoe|armou?r|helmet|shield|bow|gear|tools?)\b.*\b(?:broken|broke|breaking|worn)\b|\b(?:kiem|cup|giap|riu|khien|cuoc)\b.*\b(?:hong|gay|mon)\b", plain):
        return NpcDecision("", "solemn", "divine_offering", {"kind": "mend"}, 0, "")  # no order: he names the terms

    if not is_doubtful(clean_msg) and (_has_any(clean_msg, ("farewell", "goodbye", "dismiss", "bye", "thanks aetherion", "thank you god", "tạm biệt", "lui đi", "biến đi", "cảm ơn thần"))
                                       or re.search(r"\bleave me\b|\byou (?:can|may) (?:leave|go)\b|\b(?:must|have to) (?:leave|go)(?: now)?$|^leave(?: now)?$|^go away$", plain)):
        return NpcDecision(
            speech=random.choice([
                f"May starlight guard thy road, {player}.",
                f"I ascend once more. Walk boldly, {player}.",
            ]),
            emotion="solemn",
            tool="dismiss",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Live Game Time / Day query (never confuse with set_time_day!)
    if _has_any(clean_msg, ("what time", "current time", "mấy giờ", "may gio", "ngày mấy", "ngay may", "which day", "what day", "giờ trong game")):
        clock = lw.get("clock", "unknown hour")
        day = lw.get("day", 0)
        phase = lw.get("phase", "Day")
        return NpcDecision(
            speech=f"It is Day {day}, {clock} ({phase}) across Valoria, {player}.",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Divine Favor / Devotion status query
    if _has_any(clean_msg, ("favor", "devotion", "đức tin", "duc tin", "ân sủng", "an sung", "tội lỗi", "toi loi")):
        fav = int(lw.get("divine_favor", 0))
        frank = lw.get("favor_rank", "Neutral")
        return NpcDecision(
            speech=f"Thy Divine Favor stands at {fav} ({frank}), {player}.",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Astral Recall (teleport to Bed / Respawn Anchor / World Spawn)
    if _orders_power("astral_recall", clean_msg) or (not tells and _has_any(clean_msg, ("recall", "teleport home", "tp home", "tp spawn", "respawn", "về nhà", "ve nha", "về giường", "ve giuong", "về spawn", "ve spawn", "dịch chuyển về", "đưa tôi về", "to go home"))):
        return NpcDecision(
            speech=f"I weave the Astral Recall toward thy hearth, {player}...",
            emotion="solemn",
            tool="astral_recall",
            args={},
            reputation_delta=0,
            memory_note="Requested Astral Recall to respawn point.",
        )

    # Astral Tether (teleport to another online real player with consent)
    tgt_name = next((op["name"] for op in other_players if mentions(clean_msg, op["name"])), "")
    if not tells and (_has_any(clean_msg, ("tether", "teleport to", "tp to", "dịch chuyển tới", "dich chuyen toi", "tp tới", "tp toi")) or (
        _orders_power("astral_tether", clean_msg) and (tgt_name or _has_any(clean_msg, ("friend", "bạn tôi", "bạn mình")))
    )):
        if not tgt_name and len(other_players) == 1:
            tgt_name = other_players[0]["name"]
        if not tgt_name and other_players and not is_asking(clean_msg):
            return NpcDecision(f"Name the friend thou wouldst stand beside, {player}: 'tether me to' and the name.", "solemn", "none", {}, 0, "")
        return NpcDecision(
            speech=f"Calling upon the Astral Tether toward {tgt_name or 'thy ally'}, {player}...",
            emotion="solemn",
            tool="astral_tether",
            args={"target": tgt_name},
            reputation_delta=0,
            memory_note=f"Requested Astral Tether to {tgt_name}.",
        )

    # Divine Offerings (Absolution / Mend Spark / Haste / Explore / Tribute)
    if mentions(clean_msg, "offerings") and is_asking(clean_msg):
        return unclear  # all five of them are explained in lore.yaml
    if re.search(r"\b(?:teleport|tp|dich chuyen)\b", plain) and not tells:
        return NpcDecision(f"I bear thee to thy bed ('recall me') or to a friend ('tether me to' and the name), {player}. Nowhere else.", "solemn", "none", {}, 0, "", final=True)
    if not tells and _has_any(clean_msg, ("sinned", "forgive me", "tha thứ", "absolution", "absolve", "atone", "repent", "my sins", "cleanse sin", "rửa tội", "rua toi", "chuộc tội", "chuoc toi", "xóa thù", "xoa thu")):
        return NpcDecision(
            speech=f"Lay down thy offering and let the rite of Absolution cleanse thy path, {player}.",
            emotion="solemn",
            tool="divine_offering",
            args={"kind": "absolution"},
            reputation_delta=0,
            memory_note="Performed Absolution offering.",
        )
    if not tells and _has_any(clean_msg, ("mend", "repair", "sửa kiếm", "sửa giáp", "sửa cúp", "sửa rìu", "sửa khiên", "sửa đồ", "sua do", "độ bền", "do ben")):
        return NpcDecision(
            speech=f"Raise thy worn steel — let Mend Spark renew its edge, {player}!",
            emotion="friendly",
            tool="divine_offering",
            args={"kind": "mend"},
            reputation_delta=0,
            memory_note="Requested Mend Spark offering.",
        )
    if not tells and not _PAST.search(plain) and (
        re.search(r"\b(?:give you|take|offer)\b.*\b(?:gold|emeralds?)\b", plain)
        or _has_any(clean_msg, ("offering", "tribute", "haste", "lễ vật", "cúng", "cống nạp", "cong nap", "tế lễ", "te le", "dâng lễ", "dang le"))
    ):
        kind = "tribute"
        if _has_any(clean_msg, ("haste", "mine", "dig", "đào", "dao")):
            kind = "haste"
        elif _has_any(clean_msg, ("explore", "dive", "ocean", "thám hiểm", "tham hiem")):
            kind = "explore"
        return NpcDecision(
            speech=f"Thy offering is weighed upon the celestial altar, {player}...",
            emotion="solemn",
            tool="divine_offering",
            args={"kind": kind},
            reputation_delta=0,
            memory_note=f"Made divine offering ({kind}).",
        )

    # Celestial Decree (voluntary Divine Trial Quest)
    if _has_any(clean_msg, ("decree", "divine quest", "give me a quest", "give me a task", "sắc lệnh", "sac lenh", "nhiệm vụ thần", "nhiem vu than", "thử thách thần")):
        return NpcDecision(
            speech=f"A Celestial Decree is set before thee, {player} — prove thy valor!",
            emotion="solemn",
            tool="celestial_decree",
            args={},
            reputation_delta=0,
            memory_note="Accepted Celestial Decree.",
        )

    # Where is another player / NPC / guide me?
    clean_low = clean_msg.lower()
    for op in other_players if seeks else []:
        if mentions(clean_low, op["name"]):
            approx = max(100, int(round(float(op["dist"]) / 100.0) * 100))
            return NpcDecision(
                speech=f"Look {op['bearing']}, {player} — {op['name']} walks roughly ~{approx}m away.",
                emotion="friendly",
                tool="guide_trail",
                args={"target": op["name"]},
                reputation_delta=0,
                memory_note="",
            )
    for npc_info in active_npcs if seeks else []:
        if npc_info["id"].lower() in clean_low or npc_info["name"].split()[0].lower() in clean_low:
            return NpcDecision(
                speech=f"{npc_info['name']} lingers {npc_info['dist']} blocks {npc_info['bearing']}. Follow my light!",
                emotion="friendly",
                tool="guide_trail",
                args={"target": npc_info["id"]},
                reputation_delta=0,
                memory_note="",
            )
    if _has_any(clean_msg, ("where is everyone", "other player", "where are my friends", "where is my friend", "the players", "any players", "người chơi khác", "bạn tôi ở đâu", "ai online", "who is online")):
        if other_players:
            first = other_players[0]
            approx = max(100, int(round(float(first["dist"]) / 100.0) * 100))
            return NpcDecision(
                speech=f"{first['name']} wanders roughly ~{approx}m {first['bearing']}.",
                emotion="friendly",
                tool="guide_trail",
                args={"target": first["name"]},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Thou walkest Valoria alone at this hour, {player}.",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(clean_msg, ("where am i", "my coord", "my position", "tọa độ", "toa do", "tôi đang ở đâu")):
        ppos = lw.get("player_pos")
        if ppos:
            px, py, pz, pdim = ppos
            dim_lbl = pdim.split(":")[-1].replace("_", " ").title()
            return NpcDecision(
                speech=f"Thou standest in {dim_lbl} at X={int(px)}, Y={int(py)}, Z={int(pz)}, {player}.",
                final=True,
                emotion="solemn",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )

    if not tells and _has_any(clean_msg, ("diamond", "kim cương", "netherite", "elytra", "totem", "beacon", "mending", "spawner", "creative", "/op", "give op", "make me op", "operator")):
        return NpcDecision(
            speech=random.choice([
                f"Valoria's pact forbids bestowing relics, {player} — win them by thy own hand!",
                f"Such treasures must be earned, {player}; I grant only humble aid and counsel.",
            ]),
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if _has_accented(clean_msg, "mưa", "bão") or _has_any(clean_msg, ("rain", "storm", "weather", "clear sky", "thunder", "trời mưa", "hết mưa", "tạnh", "quang mây")):
        return NpcDecision(
            speech=f"Let the storm clouds part above Valoria, {player}!",
            emotion="solemn",
            tool="set_weather_clear",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if _has_any(clean_msg, ("make it day", "make day", "set day", "summon dawn", "skip night", "too dark", "tối quá", "cho trời sáng", "bình minh", "trời sáng đi")):
        return NpcDecision(
            speech=f"Let shadow yield to golden dawn, {player}!",
            emotion="solemn",
            tool="set_time_day",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if tells:
        return unclear
    if _has_any(clean_msg, ("heal", "dying", "low health", "hungry", "starving", "save me", "wounded", "injured", "bị thương", "hồi máu", "ít máu", "sắp chết", "đói quá", "cứu")):
        return NpcDecision(
            speech=f"Celestial grace mends thy wounds, {player}. Tread carefully!",
            emotion="friendly",
            tool="heal_and_feed",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if _has_any(clean_msg, ("monsters", "mobs", "creeper", "zombie", "skeleton", "spider", "giết quái", "đuổi quái", "surrounded", "ward", "banish", "quái vây", "nhiều quái", "quái nhiều", "xua quái")):
        return NpcDecision(
            speech=f"By radiant ward, begone creatures of shadow around {player}!",
            emotion="solemn",
            tool="clear_hostile_nearby",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    buff_map = [
        (("night vision", "see in dark", "see in the dark", "nhìn đêm", "trong đêm", "hang tối"), "night_vision", "Sight of the Owl"),
        (("fire resistance", "lava", "burning", "kháng lửa", "dung nham"), "fire_resistance", "Ward of Embers"),
        (("water breathing", "underwater", "dive", "thở nước", "lặn"), "water_breathing", "Breath of the Tides"),
        (("speed", "swift", "fast", "faster", "chạy nhanh", "tốc độ"), "speed", "Windstride"),
        (("slow falling", "feather", "rơi chậm"), "slow_falling", "Grace of the Zephyr"),
    ]
    for keys, eff, label in buff_map:
        if _has_any(clean_msg, keys):
            return NpcDecision(
                speech=f"Receive the blessing of {label}, {player}!",
                emotion="friendly",
                tool="buff_minor",
                args={"effect": eff, "duration": 120},
                reputation_delta=0,
                memory_note="",
            )

    item_map = [
        (("bread", "food", "bánh mì", "đồ ăn"), "bread", 8, "loaves of bread"),
        (("beef", "steak", "meat", "thịt"), "cooked_beef", 6, "roasted rations"),
        (("torch",), "torch", 16, "torches"),
        (("wood", "oak", "timber", "đồ gỗ", "khúc gỗ"), "oak_log", 16, "oak logs"),
        (("compass", "la bàn"), "compass", 1, "wayfinder's compass"),
        (("boat", "thuyền"), "oak_boat", 1, "oak skiff"),
        (("water bucket", "bucket", "water", "xô nước", "nước"), "water_bucket", 1, "vessel of pure water"),
        (("spyglass", "ống nhòm"), "spyglass", 1, "far-seeing spyglass"),
        (("campfire", "lửa trại"), "campfire", 1, "hearthfire"),
    ]
    for keys, item, count, label in item_map:
        if _has_any(clean_msg, keys) or (item == "oak_log" and _has_accented(clean_msg, "gỗ")) or (
            # "duoc" without accents is mostly "được" (can), but "cho toi duoc" asks for torches
            item == "torch" and (_has_accented(clean_msg, "đuốc") or re.search(r"\b(?:cho|xin|can)(?: (?:toi|ta|minh|xin|them|it|\d+))* duoc$", clean_msg))
        ):
            return NpcDecision(
                speech=f"Accept {'this' if count == 1 else 'these'} humble {label}, {player}, for the road ahead.",
                emotion="friendly",
                tool="grant_blessing",
                args={"item": item, "count": count},
                reputation_delta=0,
                memory_note="",
            )

    locate_map = [
        (("village", "làng"), "structure", "village_plains"),
        (("stronghold", "end portal", "cổng end"), "structure", "stronghold"),
        (("bastion", "pháo đài piglin"), "structure", "bastion_remnant"),
        (("mansion", "biệt thự"), "structure", "mansion"),
        (("outpost", "đồn cướp"), "structure", "pillager_outpost"),
        (("cherry", "anh đào"), "biome", "cherry_grove"),
        (("jungle", "rừng rậm"), "biome", "jungle"),
        (("desert", "sa mạc"), "biome", "desert"),
        (("mushroom", "nấm"), "biome", "mushroom_fields"),
        (("ancient", "deep dark", "thành cổ"), "structure", "ancient_city"),
        (("trial", "thử thách"), "structure", "trial_chambers"),
        (("fortress", "pháo đài"), "structure", "fortress"),
        (("monument", "đền biển"), "structure", "monument"),
    ]
    for keys, kind, target in locate_map if seeks else []:
        if _has_any(clean_msg, keys):
            return NpcDecision(
                speech=f"I cast my celestial gaze toward the horizon, {player}...",
                emotion="solemn",
                tool="locate_hint",
                args={"kind": kind, "target": target},
                reputation_delta=0,
                memory_note="",
            )

    if calls_god_over(msg):
        return NpcDecision(
            f"I am here, {player}. Say 'follow me' and I go with thee." if lw.get("god_physical", True)
            else f"I stand beside another soul now, {player}. Here thou hast my voice alone; ask what thou wilt.",
            "friendly", "none", {}, 0, "",
        )
    if is_declining(clean_msg) and _has_any(clean_msg, ("follow", "đi theo", "theo ta", "theo tôi", "theo con")):
        return NpcDecision(f"I shall linger peacefully here, {player}.", "solemn", "stay_here", {}, 0, "")
    if _has_any(clean_msg, ("follow me", "come with me", "walk with me", "drift with me", "đi theo", "di theo", "theo ta", "theo tôi", "theo toi")):
        return NpcDecision(
            speech=f"I shall drift at thy back, {player}.",
            emotion="friendly",
            tool="follow_player",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(clean_msg, ("stay here", "stay put", "wait here", "stop following", "ở lại", "o lai", "dừng lại", "dung lai", "đứng yên", "dung yen")):
        return NpcDecision(
            speech=f"I shall linger peacefully here, {player}.",
            emotion="solemn",
            tool="stay_here",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if _has_any(clean_msg, ("bell", "sanctuary", "safe zone", "afk", "auto farm", "autofarm", "chuông", "chuong", "vùng an toàn", "vung an toan", "an toàn", "treo máy", "treo may", "bảo vệ nhà", "bao ve nha")):
        return NpcDecision(
            speech=f"Hang a Bell (minecraft:bell) in thy hall or farm, {player} — its 64-block Sanctuary wards off new outlaw spawns (active fights still continue)! Type '!afk' before stepping away.",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(clean_msg, ("storage", "chest", "sort", "kho", "rương", "sắp xếp")):
        return NpcDecision(
            speech="Type /sort or middle-click chests to tidy thy hoard cleanly, traveler.",
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(clean_msg, ("what can you do", "help", "powers", "giúp được gì", "làm được gì")):
        return NpcDecision(
            speech="I cast Golden Guiding Light, weave Astral Recall/Tether (for tribute), accept Offerings (Haste/Mend/Absolution), grant Decrees, heal & guide!",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if re.search(r"^(?:please )?(?:give|grant|bring) (?:me|us)\b|^(?:cho|xin) (?:toi|con|em|minh|ta)?\b", plain):
        return NpcDecision(f"Humble gifts alone, {player}: bread, meat, torches, wood, a compass, a boat, water, a spyglass, a campfire.", "solemn", "none", {}, 0, "")
    return unclear


# =============================================================================
# 1B. GUILD MASTER BUILDER: Bram Natural Conversational Fallback (100% Offline)
# =============================================================================
# Bridge materials the mod knows (BridgePlan.java), most specific name first
_BRIDGE_MATERIALS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("dark_oak", ("dark oak", "sồi sẫm", "sồi đen")),
    ("pale_oak", ("pale oak", "sồi nhạt")),
    ("oak", ("oak", "sồi")),
    ("spruce", ("spruce", "vân sam", "thông")),
    ("birch", ("birch", "bạch dương")),
    ("jungle", ("jungle", "gỗ rừng")),
    ("acacia", ("acacia", "gỗ keo")),
    ("mangrove", ("mangrove", "gỗ đước")),
    ("cherry", ("cherry", "anh đào")),
    ("bamboo", ("bamboo", "tre")),
    ("crimson", ("crimson",)),
    ("warped", ("warped",)),
    ("mossy_stone_bricks", ("mossy stone brick", "mossy stone bricks", "gạch đá rêu")),
    ("mossy_cobblestone", ("mossy cobblestone", "đá cuội rêu")),
    ("cobbled_deepslate", ("cobbled deepslate",)),
    ("deepslate_bricks", ("deepslate", "deepslate brick", "deepslate bricks")),
    ("polished_blackstone_bricks", ("blackstone", "đá đen")),
    ("sandstone", ("sandstone", "sa thạch")),
    ("stone_bricks", ("stone brick", "stone bricks", "gạch đá")),
    ("cobblestone", ("cobblestone", "cobble", "đá cuội")),
    ("bricks", ("brick", "bricks", "gạch")),
    ("any_stone", ("stone", "rock", "đá")),
    ("any_wood", ("wood", "wooden", "planks", "timber", "gỗ")),
)


def parse_bridge_material(text: str) -> str:
    """One of the names above, or "" when the text names no material."""
    return next((mat for mat, words in _BRIDGE_MATERIALS if mentions(text, *words)), "")


def wants_bridge(message: str) -> bool:
    low = re.sub(r"cầu thang|yêu cầu|cau thang|yeu cau", " ", message.lower())
    return mentions(low, "bridge", "cầu", "cây cầu", "xây cầu", "bắc cầu", "làm cầu")


_ASKS_MISSING = re.compile(
    r"\b(?:what|which)\b(?! was| were)(?: \w+){0,4} (?:missing|lacking|short of|still need\w*)\b"
    r"|\bwhat (?:else |more |materials |blocks )?(?:do|does) (?:i|you|he|it) need(?: now| to (?:bring|get|gather))?$"
    r"|^(?:is|are|am i|do i)\b.*\b(?:missing|lacking|short)\b"
    r"|(?<!khong )\bthieu (?:\w+ ){0,3}?(?:gi|nao|khong|bao nhieu)\b|\bcan them (?:\w+ )?gi\b"
    r"|\b(?:how (?:much|many)|why)\b.*\b(?:missing|lacking|short|need)\b|\bstill (?:missing|short|lacking)\b"
    r"|\b(?:sao|van|bao|cu) (?:\w+ ){0,3}?thieu\b|\bwhere (?:did|do|are|have) you look\w*\b|\btim (?:\w+ ){0,3}?(?:dau|ruong nao)\b"
)
_HAS_IT_ALL = re.compile(
    r"\b(?:gave|given|put|have|got|brought|there is|its)\b.*\b(?:everything|enough|all)\b|\bnothing is missing\b"
    r"|\b(?:du roi|da du|du het|du ca|du do|du nguyen lieu|du vat lieu|khong thieu)\b"
)
_WANTS_OUTLINE = re.compile(
    r"(?:(?:please|can you|could you|ok) )*(?:show|let me see)(?: (?:me|us|it|the|again|please|outline|frame|box|edges|area))*"
    r"|cho (?:(?:toi|minh|em|ta|tui) )?xem(?: (?:lai|cai|khung|cong trinh|di|nhe|voi))*|(?:hien|bat) (?:lai )?(?:cai )?khung(?: \w+){0,2}"
)


def _to_bram(message: str) -> str:
    return re.sub(r"^bram ", "", _clean(strip_tags(message)))


def asks_missing(message: str) -> bool:
    """ "what is missing?", "còn thiếu gì": which materials Bram still has to get."""
    return bool(_ASKS_MISSING.search(_to_bram(message))) and not mentions(
        message, "resume", "continue", "go on", "tiếp tục", "làm tiếp"
    )


def has_it_all(message: str) -> bool:
    """ "I already gave you everything", "trong rương đủ rồi": worth counting again."""
    return bool(_HAS_IT_ALL.search(_to_bram(message)))


def wants_outline(message: str) -> bool:
    """ "show me", "cho xem khung", and nothing else: "show me your blueprints" is another wish."""
    return bool(_WANTS_OUTLINE.fullmatch(_to_bram(message))) or shows_area(message)


def clears_camps(message: str) -> bool:
    """ "tear down that stall", "dọn trại này đi": a camp, stall or shrine that NPCs put up. Bram asks nothing for it."""
    message = re.sub(r"\bdỡ\b", "phá", (message or "").lower())  # without its accent it reads like a question with "do"
    return not is_doubtful(message) and mentions(
        message, "tear down", "take down", "clear", "remove", "destroy", "demolish", "dismantle", "get rid of", "clean up",
        "phá", "dỡ", "dọn", "xóa", "gỡ", "dẹp", "tháo", "phá hủy",
    ) and mentions(message, "camp", "camps", "stall", "stalls", "shrine", "trại", "lều", "quầy", "sạp", "gian hàng", "công trình tạm")


def _builder_fallback(player: str, msg: str, live_world: dict[str, Any] | None = None) -> NpcDecision:
    clean = re.sub(r"^@?bram\b[:,]?\s*", "", msg.strip(), flags=re.IGNORECASE).strip()
    low = re.sub(r"thợ xây|tho xay|\bbuilders?\b", " ", clean.lower())  # his trade, no wish for a building
    lw = live_world or {}
    custom_bps = lw.get("custom_blueprints") or []

    def _pick_rot() -> str:
        for tok in ("east", "90", "south", "180", "west", "270", "north", "0"):
            if re.search(rf"\b{tok}\b", low):
                return tok
        if _has_any(low, ("hướng đông", "huong dong", "quay đông")):
            return "east"
        if _has_any(low, ("hướng nam", "huong nam", "quay nam")):
            return "south"
        if _has_any(low, ("hướng tây", "huong tay", "quay tây")):
            return "west"
        return "north"

    def _pick_bp() -> str:
        # Player/admin .nbt blueprints first (longest name first), so generic words like "nhà" never shadow them.
        # Whole words only: "không" is not "kho", and the particle in "cảm ơn nha" is not "nhà".
        for cb in sorted(custom_bps, key=len, reverse=True):
            if cb and mentions(low, cb, cb.replace("_", " ")):
                return cb
        for names, v in (
            (("storage barn", "storage_barn", "nhà kho", "warehouse"), "storage_barn"),
            (("wall segment", "wall_segment"), "wall_segment"),
            (("watchtower", "watch tower", "tháp canh"), "watchtower"),
            (("cottage", "nhà gỗ"), "cottage"),
            (("bridge", "cầu"), "bridge"),
            (("storage", "barn", "kho"), "storage_barn"),
            (("tower", "tháp"), "watchtower"),
            (("wall", "walls", "tường"), "wall_segment"),
            (("house", "home", "nhà"), "cottage"),
        ):
            if mentions(low, *names):
                return v
        return ""

    # "Why did you stop?" and "how do I cancel?" ask for news; only an order changes the job.
    asks = is_question(msg) and not is_polite_request(msg)
    paused = "PAUSED" in str(lw.get("job_status") or "")
    if not is_doubtful(msg) and (ends_companion_contract(msg) and "cancel" not in low and "hủy" not in low and "huy" not in low.split() or _has_any(low, (
            "dismiss", "you're fired", "you are fired", "you can go", "go home", "về đi", "ve di", "nghỉ đi", "nghi di", "nghỉ ngơi", "nghi ngoi", "về nghỉ", "ve nghi"))):
        return NpcDecision(f"Always a pleasure swinging the hammer for you, {player}! Returning to Master Cedric's Guildhall.", "friendly", "dismiss_builder", {}, 0, "")
    if mentions(low, "cancel", "abandon", "call it off", "hủy", "bỏ công trình", "bỏ dở") and not asks:
        return NpcDecision(f"Giving up the whole job, {player}?", "friendly", "cancel_job", {}, 0, "")
    if _has_any(low, ("resume", "continue", "keep going", "carry on", "tiếp tục", "tiep tuc", "làm tiếp", "lam tiep", "xây tiếp", "đi tiếp")) and not asks:
        return NpcDecision(f"Back to the stonework we go, {player}!", "friendly", "resume_job", {}, 0, "")
    if paused and not asks and mentions(low, "done", "ready", "go ahead", "xong", "xong rồi", "sẵn sàng", "có rồi"):
        return NpcDecision(f"Then back to the stonework we go, {player}!", "friendly", "resume_job", {}, 0, "")
    if mentions(low, "stop", "halt", "pause", "wait", "hold on", "take a break", "dừng", "dừng lại", "tạm dừng", "tạm nghỉ", "khoan", "khoan đã", "chờ", "đợi") and not asks:
        return NpcDecision(f"Tools down, {player}. Tell me when to go on.", "friendly", "pause_job", {}, 0, "")
    if asks and mentions(low, "stop", "stopped", "pause", "paused", "cancel", "dừng", "nghỉ", "ngừng"):
        return NpcDecision(f"Let me check my ledger for you, {player}...", "friendly", "check_status", {}, 0, "")
    if complains(msg):
        return NpcDecision(f"I hear you, {player}. Let me look at my ledger...", "friendly", "check_status", {}, 0, "")
    if _has_any(low, ("status", "progress", "how far", "tiến độ", "tien do", "xong chưa", "xong chua")) or (
            detect_worker_chat_intent(msg) == "status" and chat_topic(msg) not in {"job", "how"} and not asks_missing(msg)):
        return NpcDecision(f"Let me check my ledger for you, {player}...", "friendly", "check_status", {}, 0, "")
    if _has_any(low, ("wand", "stick", "measuring", "gậy đo", "gay do", "gậy", "gay", "chọn vùng", "chon vung", "chọn khu vực", "chon khu vuc", "đánh dấu", "danh dau", "how to select", "how do i select", "how do i mark")):
        return NpcDecision(f"Here's a Guild Surveyor's Wand, {player} — right-click one corner, then sneak and right-click the opposite corner to see the glowing frame!", "friendly", "give_wand", {}, 0, "")

    m_save = re.search(
        r"(?:save|lưu|luu)(?:\s+(?:this|the|my|công trình|cong trinh|blueprint|bản vẽ|ban ve|mẫu|mau|structure|building|nhà|nha|này|nay))*"
        r"(?:\s+(?:as|named|thành|thanh|tên|ten|là|la))*\s+([a-z0-9_-]{2,32})\b",
        low,
    )
    if m_save and m_save.group(1) not in {"blueprint", "structure", "building", "this", "here", "này", "thành", "mẫu"}:
        return NpcDecision(f"Recording every timber and stone of '{m_save.group(1)}' into the Guild archives!", "friendly", "save_blueprint", {"name": m_save.group(1)}, 0, "")
    m_del = re.search(
        r"(?:delete|remove|xóa|xoa)(?:\s+(?:the|my|blueprint|bản vẽ|ban ve|mẫu|mau))*\s+([a-z0-9_-]{2,32})\b",
        low,
    )
    if m_del and m_del.group(1) in custom_bps:  # only a design by its name: "remove all chests" is none
        return NpcDecision(f"Clearing '{m_del.group(1)}' from the blueprint shelf, {player}.", "solemn", "delete_blueprint", {"name": m_del.group(1)}, 0, "")

    if _has_any(low, ("pos1", "first corner", "góc 1", "goc 1", "điểm 1", "diem 1")):
        return NpcDecision("Marking the first corner right beneath your boots!", "friendly", "set_marker", {"which": "pos1"}, 0, "")
    if _has_any(low, ("pos2", "second corner", "góc 2", "goc 2", "điểm 2", "diem 2")):
        return NpcDecision("Second corner pegged! We've got a crisp boundary now.", "friendly", "set_marker", {"which": "pos2"}, 0, "")
    if _has_any(low, ("dest", "destination", "đích", "dich", "đặt ở đây", "dat o day")):
        return NpcDecision("Setting the new foundation right here for relocation!", "friendly", "set_marker", {"which": "dest"}, 0, "")

    if is_declining(msg) or re.search(r"\b(?:myself|(?:i|he|she|we|they|friend) (?:\w+ )?built|toi tu xay|da xay)\b", _clean(msg)):  # "đừng xây gì cả", "I build it myself"
        return NpcDecision(f"As you wish, {player}. My hammer waits.", "friendly", "none", {}, 0, "")
    bp = _pick_bp()
    if _has_any(low, ("move", "relocate", "shift", "di chuyển", "di chuyen", "dời nhà", "doi nha", "chuyển nhà", "chuyen nha")) and (
            not is_question(msg) or is_polite_request(msg)) and (bp or mentions(low, "building", "structure", "it", "this", "nhà", "công trình", "cái này")):
        return NpcDecision(f"Careful hands and sturdy beams — let's relocate your structure, {player}!", "friendly", "start_move", {"here": _has_any(low, ("here", "đây", "day", "chỗ này", "cho nay"))}, 0, "")
    if wants_bridge(msg) and bp in {"", "bridge"}:
        return NpcDecision(
            f"Let me measure the crossing for you, {player}.", "friendly", "start_bridge",
            {"material": parse_bridge_material(msg)}, 0, "",
        )
    wants_info = _has_any(low, ("?", "what", "which", "recommend", "suggest", "how much", "cost", "price", "materials", "need", "missing", "thiếu", "cần gì", "can gi", "bao nhiêu", "bao nhieu", "mẫu nào", "mau nao", "có những", "co nhung", "làm được gì", "lam duoc gi", "gợi ý", "goi y", "tư vấn", "tu van", "báo giá", "bao gia", "vật liệu", "vat lieu"))
    if wants_info:
        if bp and _has_any(low, ("cost", "price", "materials", "need", "missing", "thiếu", "how much", "cần", "can", "bao nhiêu", "bao nhieu", "báo giá", "bao gia", "vật liệu", "vat lieu")):
            return NpcDecision(f"Let me tally the stone, timber, and labor for '{bp}', {player}!", "friendly", "estimate_cost", {"mode": "blueprint", "blueprint": bp, "rotation": _pick_rot()}, 0, "")
        if _has_any(low, ("bell", "sanctuary", "safe", "afk", "chuông", "chuong", "an toàn", "an toan", "bảo vệ", "bao ve", "treo máy", "treo may")):
            return NpcDecision(f"Pro architect tip, {player}: place a Bell (minecraft:bell) inside your base or farm — it creates a 64-block Sanctuary Zone that keeps new outlaw PvP spawns out (active fights still continue)! Master Cedric sells Bells too.", "friendly", "none", {}, 0, "")
        if _has_any(low, ("starter", "cozy", "recommend", "suggest", "gợi ý", "goi y", "đầu game", "dau game", "hợp làm nhà", "nhà nhỏ")):
            return NpcDecision(f"For a fine starter home, {player}, I recommend my Medieval Cottage (7x6x7) — hang a Bell inside to block outlaw PvP spawns within 64m! Ask me its material cost anytime.", "friendly", "none", {}, 0, "")
        if _has_any(low, ("blueprint", "catalog", "catalogue", "design", "list", "mẫu", "mau", "bản vẽ", "ban ve", "công trình", "cong trinh", "xây được gì", "xay duoc gi")):
            return NpcDecision(f"Let me unroll my Guild blueprint folio for you, {player}!", "friendly", "list_blueprints", {}, 0, "")
        if _has_any(low, ("cost", "price", "how much", "bao nhiêu", "báo giá")):
            return NpcDecision(f"Let me estimate the blocks and Emeralds for your marked area, {player}.", "friendly", "estimate_cost", {"mode": "flatten", "blueprint": "none", "rotation": "north"}, 0, "")
        return NpcDecision(f"I can flatten hills for your base, build 5 Guild designs (plus any saved .nbt structure rotated 4 ways!), or relocate an existing building — just tell me what you have in mind, {player}!", "friendly", "none", {}, 0, "", stock=True)

    if (not re.search(r"\b(?:clear|level|destroy)\b", low) or mentions(low, "flatten", "land", "area", "ground", "this", "here", "hill", "hills", "forest", "trees", "place", "spot", "site", "house", "building", "wall", "it", "all") or re.search(r"\d", low)) and _has_any(low, ("flatten", "clear", "level", "demolish", "tear down", "knock down", "destroy", "fill this hole", "fill the hole", "fill in", "phá", "đập bỏ", "lấp", "san phẳng", "san phang", "dọn đất", "don dat", "làm phẳng", "lam phang")):
        m_rad = re.search(r"\b(\d{1,3})(?:\s*[x×]\s*\d{1,3})?\b", low)
        rad = int(m_rad.group(1)) if m_rad else 0
        return NpcDecision(f"Rolling up my sleeves to level the ground for you, {player}!", "friendly", "start_flatten", {"radius": rad}, 0, "")
    # A name alone is praise or small talk ("nice house!"), unless it is the whole message
    if mentions(low, "build", "construct", "xây", "dựng", "làm nhà", "cất nhà") or (
        mentions(low, "raise", "make", "put up") and (bp or mentions(low, "building", "something", "structure", "roof", "biggest", "largest", "best"))
    ) or (
        bp and re.sub(r"[\s_]+", " ", low).strip(" .!") == bp.replace("_", " ")
    ):
        if mentions(low, "biggest", "largest", "smallest", "tiniest", "cheapest", "best", "to nhất", "lớn nhất", "nhỏ nhất", "bé nhất", "rẻ nhất", "đẹp nhất"):
            return NpcDecision(f"My catalogue shows the size and price of each, {player}. Pick the one you like!", "friendly", "list_blueprints", {}, 0, "")
        if bp:
            rot = _pick_rot()
            return NpcDecision(f"Fine choice, {player}! Preparing to raise '{bp}' facing {rot}!", "friendly", "start_blueprint", {"blueprint": bp, "rotation": rot}, 0, "")
        return NpcDecision(f"I'd love to build for you, {player} — let me show you our available blueprints first!", "friendly", "list_blueprints", {}, 0, "")
    if _has_any(low, ("blueprint", "catalog", "catalogue", "folio", "design", "bản vẽ", "ban ve", "mẫu nhà", "mau nha")):  # "show me your blueprints"
        return NpcDecision(f"Let me unroll my Guild blueprint folio for you, {player}!", "friendly", "list_blueprints", {}, 0, "")

    return NpcDecision(
        f"Good day, {player}! Tell me if you want to browse blueprints, check material costs, flatten land, save a design, or start building — I'm all ears!",
        "friendly",
        "none",
        {},
        0,
        "",
        stock=True,
    )


_PAY_ONLY = frozenset(  # an offer is made of these words alone: "take it easy" and "I found gold" are none
    "ok okay fine alright all right yes sure please well then just now here is are s the your my this these that it them you thee i ll will let me want to give hand take go pay "
    "toll tribute price fee iron gold ingot ingots coin coins money emerald emeralds friend sir garrett malakor for passage safe and as asked of three four a an deal "
    "toi ta minh tao em anh ong ban may nguoi bac se cho xin nop tra dua lay cam day ne di nhe nha luon phi tien sat vang thoi cuc ba bon cai nay do duoc u dong y mai lo qua duong het".split()
)
_PAY_CORE = re.compile(
    r"\b(?:pay|toll|tribute|take (?:it|the|my|this|these|your|\d+)|here (?:is|are|s|you (?:go|are))|\d+ (?:iron|gold|sat|vang|thoi|ingots?)|nop|tra|dua (?:sat|vang|tien|phi|\d)|cam (?:lay|di)|(?:sat|vang|tien) (?:day|ne)|day (?:sat|vang|tien))\b"
    r"|^(?:the )?(?:iron|gold|coins?|money|sat|tien)$"
)
_PAY_HINT = re.compile(r"\b(?:pay|toll|tribute|take|give|here|iron|gold|coins?|money|deal|nop|tra|dua|lay|cam|sat|vang|tien)\b")
_NO_PAY_HINT = re.compile(r"\b(?:easy|again|found|had|paid|already|yesterday|later|like|love|hate|if|care|break|nap|look|roi|da|hom qua|lat nua)\b")
_DUEL_ONLY = frozenset(
    "i we yes ok okay sure then well so sir kaelen lord ignis valkyr malrec rosalind lady accept accepted am m are ready to fight duel for the your thy a an challenge trial by flame draw let s us "
    "begin come on now start gladly honor with you thee me steel blade sword it is my "
    "chap nhan dau di nao len nhao vo dong y san sang chien luon toi ta minh thach solo thi danh nhau voi ong ba nguoi may choi loi".split()
)
_DUEL_CORE = re.compile(
    r"\b(?:accept|ready|duel|trial|challenge|fight (?:you|me|thee)|let s (?:fight|begin|start)|draw|chap nhan|dau (?:di|nao|luon)|len di|nhao vo|san sang|thach dau|solo|choi luon|(?:chien|danh) (?:di|nao|luon|nhau)|(?:danh|dau|choi) thi (?:danh|dau|choi))\b"
)


def offers_toll(message: str) -> bool:
    """ "here, take the iron", "I'll pay", "trả sắt nè": the whole sentence hands over the toll."""
    words = [w for w in _clean(strip_tags(message)).split() if not w.isdigit()]
    return not is_asking(message) and not is_doubtful(message) and all(w in _PAY_ONLY for w in words) and bool(_PAY_CORE.search(_clean(strip_tags(message))))


def may_pay_toll(message: str) -> bool:
    """Looser, for what a language model took for an offer: about paying now, and neither a question nor a refusal."""
    plain = _clean(strip_tags(message))
    return is_consent(message) or (not is_asking(message) and not is_doubtful(message) and bool(_PAY_HINT.search(plain)) and not _NO_PAY_HINT.search(plain))


def accepts_duel(message: str) -> bool:
    """ "I accept", "ready!", "đấu đi"; not "I am ready to go home" nor "tell me about the trial"."""
    plain = _clean(strip_tags(message))
    return not is_asking(message) and not is_doubtful(message) and all(w in _DUEL_ONLY for w in plain.split()) and bool(_DUEL_CORE.search(plain))


# =============================================================================
# 2. ROAMING NPCs Deterministic Scripts (Natural Parley, Toll & Escalation)
# =============================================================================
def _roaming_fallback(ctx: FallbackContext, msg: str, default_speech: str = "") -> NpcDecision:
    npc = ctx.npc_id
    p = ctx.player

    refuse_words = (
        "no deal", "never pay", "won't pay", "will not pay", "not paying", "shut up", "scram",
        "không nộp", "không trả", "không đưa", "cút đi", "mơ đi",
    )
    challenge_words = ("fight me", "duel me", "attack you", "bring it on", "come and fight", "đánh nhau", "chiến đi", "solo đi", "chơi luôn", "đánh luôn", "đánh đi", "đánh nào")
    # A question or a "don't" neither pays the toll nor starts a fight; a plain refusal to pay does start one.
    doubtful = is_doubtful(ctx.message)
    plain = _clean(strip_tags(ctx.message))
    of_others = bool(re.match(r"(?:he|she|they|my|his|her|the|people|no|ho|bon no|hai dua)\b (?!deal|way)", plain)) or len(plain.split()) > 8
    duel_yes = accepts_duel(ctx.message)
    refuses = _has_any(re.sub(r"trả lời|tra loi|pay attention", " ", msg), refuse_words) or bool(re.fullmatch(r"(?:now |then |just )?die(?: \w+)?", plain))
    hostile = (refuses and not is_question(ctx.message)) or (not doubtful and not of_others and _has_any(msg, challenge_words))
    pays = not doubtful and not hostile and (is_consent(ctx.message) or offers_toll(ctx.message))
    peaceful_words = ("mercy", "sorry", "peace", "retreat", "spare", "yield", "friends", "be friend", "a friend", "as friend", "farewell", "bye", "tha", "xin lỗi", "lui", "hòa bình", "tạm biệt")

    if npc == "garrett":
        if pays:
            return NpcDecision(
                speech=f"Now you're talking sense, {p}! Hand over those 3 iron ingots and the road is yours!",
                emotion="amused",
                tool="pay_toll",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if hostile:
            return NpcDecision(
                speech=f"Big words for a dead traveler, {p}! No iron? Then Garrett's blade will carve its own toll!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if _has_any(msg, peaceful_words) and random.random() < 0.45:
            return NpcDecision(
                speech=f"Hah! Smooth tongue you've got there, {p}. I'll let you pass this once — bring iron next time!",
                emotion="amused",
                tool="stand_down",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Quit stalling, {p}! Just say you'll pay the 3 iron ingots and walk free — or draw steel!",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if npc == "riven":
        if hostile:
            return NpcDecision(
                speech=f"Talk is for tavern drunks, {p}. Draw your blade — Riven Nightstalker leaves no witnesses!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"Smart enough to keep your head, {p}. Back away slowly before I change my mind.",
                emotion="warning",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Step out of my woods, {p}, before my steel drinks crimson. One more step and we fight.",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if npc == "vexia":
        if hostile:
            return NpcDecision(
                speech=f"Bold little prey, aren't you, {p}? Let's see how gracefully you dance around my arrows!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"Hmph, no sport in shooting a rabbit that begs, {p}. Leave my treeline before dusk.",
                emotion="amused",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Don't blink, {p} — you're standing squarely at the tip of my bow. Yield the trail or draw steel!",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if npc == "kaelen":
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"Thou speakest with courtesy, {p}. I honor thy wish to pass — I shall wander until a challenger steps forth.",
                emotion="solemn",
                tool="stand_down",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        if hostile or duel_yes or is_consent(ctx.message):
            return NpcDecision(
                speech=f"Well met, brave {p}! By the ancient code of Valoria, raise thy steel and face Sir Kaelen!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Make thy choice, {p}: accept an honorable duel with Sir Kaelen, or yield the road in peace?",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if npc == "malakor":
        if pays:
            return NpcDecision(
                speech=f"Smart mortal, {p}! Hand over those 4 gold ingots and walk free through the ash!",
                emotion="amused",
                tool="pay_toll",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if hostile:
            return NpcDecision(
                speech=f"No gold? Then Malakor's ashblade will carve its payment from your bones, {p}!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Offer 4 gold ingots as Nether tribute, {p} — or raise your weapon and burn!",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if npc == "ignis":
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"Wise to bow before eternal flame, {p}. Begone from my threshold while mercy still lingers.",
                emotion="solemn",
                tool="stand_down",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if hostile or duel_yes or is_consent(ctx.message):
            return NpcDecision(
                speech=f"Then let the cinders judge thy worth, {p}! Face Ignis the Cinder Lord!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Speak thy resolve, {p}: accept trial by flame against Ignis, or retreat to thy green world?",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if npc in {"valkyr", "malrec"}:
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"The Void spares the humble for now, {p}. Depart these outer isles while your portal still hums.",
                emotion="solemn",
                tool="stand_down",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if hostile or duel_yes or is_consent(ctx.message):
            return NpcDecision(
                speech=f"Then let the Outer Void witness thy mettle, {p}! Draw steel!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Few mortals tread the End unbroken, {p}. Will you test your blade against the Void, or retreat?",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if npc in {"vanguard", "duskshot", "acolyte"}:
        if hostile:
            return NpcDecision(
                speech=f"Hold the line! Valoria's Trial Squad yields to no one, {p}!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=(
                default_speech or f"Stand ready, {p} — Valoria's Trial Squad awaits your challenge."
            ),
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    if _has_any(msg, ("farewell", "bye", "goodbye", "tạm biệt")):
        return NpcDecision(
            speech=f"Safe trails to you, {p}! May your hearths burn bright through the night!",
            emotion="friendly",
            tool="stand_down",
            args={},
            reputation_delta=1,
            memory_note="",
        )
    if npc == "morrigan":
        if hostile:
            return NpcDecision(
                speech=f"Foolish mortal {p}! Taste my venom and cold iron beneath the moon!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"Wise to bow before the Hexblade, {p}. Begone before my potions brew dry!",
                emotion="amused",
                tool="stand_down",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"The night mist belongs to Morrigan, {p}. Yield the shadow road or drink my hexes!",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
            stock=True,
        )

    # Friendly Rowan the Ranger (ONLY for rowan — never bleed into other roaming NPCs!)
    if npc == "rowan":
        prefix = "Good to see my trusted ally" if ctx.familiarity in {"Familiar", "Confidant"} or ctx.trust_score >= 15 else "Good seeing a friendly face"
        return NpcDecision(
            speech=random.choice([
                f"{prefix} out here, {p}! Keep your torches lit — Riven, Vexia, and Morrigan prowl the timberline after dusk.",
                f"Fine weather for scouting, {p}! Bring down any brigands and tell Orin Ironforge for handsome Emerald bounties.",
                f"Your settlement's shaping up nicely, {p}. Stay sharp out in the wilds!",
            ]),
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=1,
            memory_note="",
            stock=True,
        )

    # All other roaming NPCs (biome specialists, squad members, Morrigan, Corvus, etc.) keep their OWN YAML persona voice!
    if hostile or duel_yes or (npc == "rosalind" and is_consent(ctx.message)):  # her standing line asks for that yes
        return NpcDecision(
            speech=f"You want steel, {p}? Then draw your weapon!",
            emotion="hostile",
            tool="escalate_combat",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    pays = offers_toll(ctx.message)
    if pays:
        default_speech = f"Keep your purse, {p}. I take no toll: give me room and walk on, or draw steel!"
    return NpcDecision(
        speech=default_speech or f"State your business clearly, {p}.",
        stock=not pays,
        emotion="warning",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )


def _companion_fallback(ctx: FallbackContext, msg: str, default_speech: str = "") -> NpcDecision:
    p = ctx.player
    comp_names = {
        "sera": "Sera",
        "finn": "Finn",
        "elara": "Elara",
        "garrick": "Garrick",
    }
    name = comp_names.get(ctx.npc_id, ctx.npc_id.capitalize())
    orders = not is_doubtful(ctx.message)  # "don't leave me" is no dismissal
    told = parse_companion_order(ctx.message)
    plain = _clean(strip_tags(ctx.message))
    stays_back = re.search(r"\b(?:don t|do not|stop) (?:follow\w*|move)\b|\bnghi (?:mot )?(?:chut|lat)\b|^(?:please )?leave me(?: alone| be)?$", plain) or (mentions(msg, "đừng", "dung") and mentions(msg, "theo", "đi theo"))
    if stays_back or (told != "follow" and (is_stop_order(ctx.message) and not is_question(ctx.message) or orders and not re.search(r"\bhold (?:this|that|my|these)\b", plain) and _has_any(msg, ("guard", "stay", "hold", "defend", "wait here", "canh", "đứng đây", "giữ nhà", "đợi đây", "chờ đây", "đợi ở đây", "chờ ở đây", "ở lại đây", "chờ tôi", "đợi tôi")))):
        return NpcDecision(
            speech=f"Understood, {p}! {name} will hold this post and strike down any foe who dares approach.",
            emotion="solemn",
            tool="companion_guard",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if told == "follow" or re.fullmatch(r"(?:ok |come on |now )*let ?s go(?: now)?", plain) or (orders and (_has_any(msg, ("đi nào", "đi thôi")) or re.fullmatch(r"(?:let s |ok |now |we )*move(?: on| out| it| along| up)?", plain))):
        return NpcDecision(
            speech=f"Right behind you, {p}! {name} is at your flank — lead the way.",
            emotion="friendly",
            tool="companion_follow",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    comes_back = re.search(r"\b(?:see (?:you|ya)|tomorrow|later|soon|hen gap lai|mai gap|lat gap)\b", plain)
    if ends_companion_contract(ctx.message) or not comes_back and (told == "dismiss" or (orders and (
            _has_any(msg, ("farewell", "bye")) or re.fullmatch(r"(?:please |now |ok |you (?:can|may|should) )*leave(?: now| please| my service)*", plain)))):
        return NpcDecision(
            speech=f"It has been an honor fighting beside you, {p}. Call upon the Mercenary Guild whenever you need {name} again!",
            emotion="friendly",
            tool="companion_dismiss",
            args={},
            reputation_delta=1,
            memory_note="",
        )
    bond = "old friend" if ctx.familiarity in {"Familiar", "Confidant"} else "commander"
    return NpcDecision(
        speech=default_speech or f"At your service, {bond} {p}! Tell {name} to follow you or guard this ground.",
        stock=True,
        emotion="friendly",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )


# =============================================================================
# 3. SPECIAL ROLE NPCs Deterministic Scripts (Natural Buying, Haggling, Bounties)
# =============================================================================
_BUY_WORDS = ("buy", "purchase", "sell me", "i want", "i'll take", "give me", "trade for", "get a", "mua", "đổi lấy", "bán cho", "bán tôi", "cho 1", "cho một", "cho tôi 1", "cho tôi một", "lấy 1", "lấy một")
DEAL_WORDS = ("special deal", "take the deal", "buy the deal", "that deal", "ưu đãi", "chốt kèo", "giảm giá này")
_PRICE_WORDS = ("how much", "how many", "cost", "price", "bao nhiêu", "giá")


# Words for the merchants' wares -> trade id. `book_*`: any of his trades that begin so.
_WARES: dict[str, list[tuple[tuple[str, ...], str, str]]] = {
    "barnaby": [
        (("totem", "bất tử"), "mythic_totem", "Totem of Undying"),
        (("heart", "sea"), "vip_heart", "Heart of the Sea"),
        (("sniffer", "egg"), "vip_sniffer", "Ancient Sniffer Egg"),
        (("name tag", "nametag", "tag"), "vip_nametag", "Name Tag"),
        (("name tag", "nametag", "tag"), "nametag", "Name Tag"),
        (("saddle", "yên ngựa", "yên", "ride", "cưỡi"), "saddle", "Saddle"),
        (("slime", "slimeball"), "slime", "4x Slimeball"),
        (("nautilus shell", "nautilus", "shell", "ốc"), "nautilus", "Nautilus Shell"),
        (("moss", "rêu"), "moss", "8x Moss Block"),
    ],
    "orin": [
        (("netherite upgrade", "upgrade", "netherite", "nâng cấp netherite"), "mythic_netherite_upgrade", "Netherite Upgrade Template"),
        (("anvil", "đe"), "anvil", "Forge Anvil"),
        (("sentry",), "trim_sentry", "Sentry Armor Trim"),
        (("dune",), "trim_dune", "Dune Armor Trim"),
        (("iron", "sắt"), "iron_pack", "8x Forged Iron Ingots"),
        (("coal", "than"), "coal_pack", "16x Forge Coal"),
    ],
    "lyra": [
        (("ominous", "trial key", "chìa khóa"), "mythic_ominous_key", "Ominous Trial Key"),
        (("xp", "exp", "bottle", "level up", "experience", "enchant", "kinh nghiệm"), "xp_bottles", "6x Bottle o' Enchanting"),
        (("wart", "nether wart"), "nether_wart", "4x Nether Wart"),
        (("blaze", "quỷ lửa"), "blaze_powder", "2x Blaze Powder"),
        (("glowstone", "phát sáng"), "glowstone", "8x Glowstone Dust"),
        (("golden carrot", "carrot", "cà rốt vàng", "cà rốt"), "gilded_carrot", "6x Golden Carrot"),
    ],
    "aldric": [
        (("silence", "im lặng"), "mythic_silence_trim", "Silence Armor Trim"),
        (("book", "quill", "sách"), "book_quill", "Book and Quill"),
        (("map", "bản đồ"), "empty_map", "2x Empty Map"),
        (("frame", "khung"), "glow_frame", "2x Glow Item Frame"),
        (("shulker shell", "shulker"), "shulker_shell", "Rare Shulker Shell"),
    ],
    "vesper": [
        (("ancient debris", "debris", "mảnh cổ"), "mythic_ancient_debris", "2x Ancient Debris"),
        (("wither", "skull", "đầu wither"), "vip_wither_skull", "Wither Skeleton Skull"),
        (("ghast", "tear", "nước mắt"), "vip_ghast_tear", "2x Ghast Tear"),
        (("crying", "khóc"), "crying_obsidian", "2x Crying Obsidian"),
        (("obsidian", "hắc diện"), "obsidian", "4x Obsidian"),
        (("magma", "cream", "fire resistance"), "magma_cream", "2x Magma Cream"),
        (("pearl", "ender"), "ender_pearls", "2x Ender Pearl"),
        (("quartz", "thạch anh"), "quartz_pack", "16x Nether Quartz"),
    ],
    "cedric": [
        (("sanctuary bell", "bell", "chuông", "chuong"), "sanctuary_bell", "Sanctuary Bell (64m Anti-Spawn Zone)"),
        (("nether star", "sao nether", "beacon"), "mythic_nether_star", "Nether Star"),
        (("froglight", "đèn ếch"), "froglight", "4x Ochre Froglight"),
        (("scaffold", "giàn giáo"), "scaffolding", "16x Scaffolding"),
        (("copper", "đồng"), "copper_blocks", "8x Copper Block"),
        (("deepslate", "đá sâu"), "deepslate_bricks", "32x Deepslate Bricks"),
        (("terracotta", "đất nung"), "terracotta", "32x Terracotta"),
    ],
    "eldrin": [
        (("enchanted book", "enchantment book", "sách phép", "sách phù phép", "sách cường hóa", "tome"), "book_*", "enchanted tomes"),
        (("mending", "sửa chữa"), "mythic_mending", "Mending Tome"),
        (("unbreaking", "bền"), "book_unbreaking", "Unbreaking III Book"),
        (("efficiency", "hiệu suất"), "book_efficiency", "Efficiency IV Book"),
        (("protection", "sách bảo vệ"), "book_protection", "Protection III Book"),
        (("feather", "rơi nhẹ"), "book_feather", "Feather Falling IV Book"),
        (("lapis", "ngọc lưu ly"), "lapis_pack", "16x Lapis Lazuli"),
    ],
    "thorne": [
        (("heavy core", "lõi nặng", "mace"), "mythic_heavy_core", "Heavy Core"),
        (("wind charge", "gió"), "wind_charges", "8x Wind Charge"),
        (("shield", "khiên"), "shield", "Guild Heater Shield"),
        (("arrow", "mũi tên"), "arrows_pack", "32x War Arrows"),
    ],
    "freya": [
        (("enchanted golden apple", "enchanted golden", "god apple", "notch apple", "táo phù phép"), "mythic_god_apple", "Enchanted Golden Apple"),
        (("golden carrot", "cà rốt vàng"), "golden_carrots", "12x Golden Carrot"),
        (("honeycomb", "honey", "mật ong"), "honeycomb", "8x Honeycomb"),
        (("lead", "dây dắt"), "leads", "4x Lead"),
        (("cake", "bánh"), "cake", "Celebration Cake"),
        (("sapling", "cherry", "cây"), "cherry_saplings", "4x Cherry Sapling"),
    ],
    "xylar": [
        (("elytra", "wings", "cánh"), "mythic_elytra", "Void-Forged Elytra"),
        (("rocket", "firework", "pháo hoa", "pháo", "tên lửa"), "elytra_rockets", "16x Flight Rockets"),
        (("end rod", "thanh end"), "end_rods", "8x End Rod"),
        (("dragon s breath", "breath", "hơi rồng"), "dragon_breath", "4x Dragon's Breath"),
        (("shulker shell", "shulker"), "shulker_shell", "Shulker Shell"),
        (("chorus",), "chorus_pack", "16x Chorus Fruit"),
    ],
    "valen": [
        (("golden apple", "apple", "táo vàng", "táo"), "trial_apple", "2x Golden Apple"),
        (("pearl", "ender"), "trial_pearls", "4x Ender Pearl"),
        (("spectral arrow", "arrow", "mũi tên"), "trial_arrows", "16x Spectral Arrow"),
    ],
}

_ASKS_SELLER = re.compile(
    r"\bwho (?:here )?(?:sells?|has|trades)\b|\bwhere (?:can|do|could|to|should) (?:i |we )?(?:buy|get|purchase)\b|\b(?:which|what) merchant\b"
)
_ASKS_SELLER_BAN = re.compile(r"\bai (?:co |dang |o day )?ban\b|\bban o (?:dau|cho nao)\b|\b(?:cho|noi) (?:nao )?(?:co )?ban\b")
_ASKS_SELLER_MUA = re.compile(r"\bmua\b.*\b(?:o dau|cho nao|cua ai|gap ai)\b|\b(?:cho|noi) (?:nao )?(?:co )?mua\b")


def _asks_seller(text: str) -> bool:
    """Accents decide where there are any: "bạn ở đâu" (you) sells nothing, and "mưa" is rain."""
    plain = _clean(text)
    return bool(
        _ASKS_SELLER.search(plain) or (mentions(text, "bán") and _ASKS_SELLER_BAN.search(plain))
        or (mentions(text, "mua") and _ASKS_SELLER_MUA.search(plain))
    )


def asks_buyer(message: str) -> bool:
    """ "where can I sell iron?", "bán sắt ở đâu", "ai mua lúa": he has the goods."""
    text = strip_tags(message)
    plain = _clean(text)
    if _asks_seller(text):
        return False
    if re.search(r"\bwhere (?:can|do|could|to|should) (?:i |we )?sell\b|\bwho buys?\b", plain) or (mentions(text, "mua") and re.search(r"\bai mua\b", plain)):
        return True
    named = bool(parse_sell_order(text).items)
    # "ban" without accents is as often "bạn" (you), so only goods make it a sale
    sells = "bán" in text.lower() or (named and mentions(text, "bán"))
    return (named and bool(re.search(r"\bwho wants\b", plain))) or (sells and bool(re.search(r"\bban (?:\w+ )*(?:o dau|cho ai|cho nao)\b", plain)))


def sells_to_merchant(message: str) -> bool:
    """ "buy my crops", "mua sắt của tôi đi", "I want to sell wheat": he offers goods, he does not want any."""
    text = strip_tags(message)
    plain = _clean(text)
    return bool(
        re.search(r"\bbuy(?:ing)? (?:(?:all|some|any|up|of) )*(?:my|our)\b(?! (?:friend|brother|sister|son|daughter|wife|husband|horse|dog|team))|^(?:do|would|will) you buy\b|\bban co mua\b|\bbuy(?:ing)?\b.*\b(?:from me|from us|i have|i ve got)\b|\b(?:i|we) (?:want|d like|would like|need|wish|have \w+) to sell\b|\bsell (?:you|it to you|them to you)\b", plain)
        or (mentions(text, "mua") and re.search(r"\bmua\b.*\b(?:cua|cho) (?:toi|ta|minh|em|anh)\b(?! \w)", plain) and not re.search(r"\b(?:muon|can|cho toi|cho ta) mua\b", plain)
            and mentions(text, "của", "hết", "tất cả"))
        or re.search(r"(?<!\w)(?:tôi|ta|mình|em|anh) (?:muốn |cần )?bán(?!\w)", text.lower())
    )


# An iron sword is no iron ingot
_NOT_THE_METAL = re.compile(
    r"\b(?:iron|copper|golden|netherite|coal)\s+(?:sword|pickaxe|axe|shovel|hoe|spear|helmet|chestplate|leggings|boots|armou?r|golem|door|bars|trapdoor|nugget|block of coal)s?\b|\b(?:treasure|explorer) maps?\b|bản đồ kho báu"
    r"|(?:kiếm|cúp|cuốc|rìu|xẻng|giáp|mũ|quần|giày|khiên|cửa)\s+(?:sắt|đồng|netherite)"
)
_WISHES = ("need", "want", "gimme", "looking for", "would like", "i'd like", "please", "pls", "plz", "can i get", "can i have", "may i have",
           "tôi cần", "mình cần", "em cần", "cần mua", "cần một", "muốn", "tìm", "xin", "lấy")  # a bare "cần" is English "can"
_ASKS_STOCK = ("do you have", "do you sell", "have you got", "you got any", "bạn có bán", "có bán")
_OTHER_TOMES = ("sharpness", "fortune", "silk touch", "looting", "power", "infinity", "thorns", "respiration", "smite", "sắc bén")
_FILLER = frozenset(
    "a an the and or one two some any more of for x and then what about how hi hey ok yes maybe that those these toi minh em cho cai chiec con cuc vien mot hai ba bo it vai them nua nhe nha di voi thi sao gia".split()
)
# Somebody else buys, or another day does: worth a price, no order. What was bought already is no trade at all.
_NO_ORDER = re.compile(
    r"\bwant to (?!(?:buy|purchase|get|have|trade)\b)|\bgive me a (?:break|hint|moment|second|minute)\b|\b(?:he|she|they|friend|friends|brother|sister|everyone|everybody|nobody|people)\b"
    r"|\b(?:later|tomorrow|someday|one day|before|after|maybe|might|would|used to|ngay mai|lat nua|de sau|de danh|dinh|se mua|ban toi|ban minh)\b"
)
_BOUGHT = re.compile(r"\b(?:da|vua|moi) mua\b|\bmua (?:\w+ )+(?:hom qua|roi)\b|\b(?:yesterday|hom qua)\b|\bbought\b")


def _sellers_of(text: str, at_least: int = 1) -> dict[str, str]:
    """Merchant -> trade id for the ware named in the text. The longest word decides, so an enchanted book is no Book and Quill."""
    text = _NOT_THE_METAL.sub(" ", text.lower())
    hits = [(max((len(k) for k in keys if _has_any(text, (k,))), default=0), npc, tid) for npc, wares in _WARES.items() for keys, tid, _ in wares]
    hits = [h if h[0] >= at_least else (0, *h[1:]) for h in hits]
    best = max(hits)[0]
    return {npc: tid for size, npc, tid in hits if best and size == best}


def who_sells(message: str) -> dict[str, str]:
    """Merchant -> trade id for "who sells enchanted books?", "mua yên ngựa ở đâu"; {} for anything else."""
    text = strip_tags(message)
    return _sellers_of(text) if _asks_seller(text) else {}


def wanted_elsewhere(npc: str, message: str) -> dict[str, str]:
    """Who sells what he wants to buy here, when this NPC does not: "buy iron", said to Barnaby."""
    text = " ".join(strip_tags(message).lower().split())
    if not _has_any(text, _BUY_WORDS + _ASKS_STOCK + _WISHES + _PRICE_WORDS) or is_declining(text) or _BOUGHT.search(_clean(text)) or sells_to_merchant(text) or asks_buyer(text):
        return {}
    kinds = [w for keys, tid, _ in _WARES.get(npc, []) if tid.endswith("*") for k in keys for w in k.split() if len(w) > 3]
    if _wares_named(npc, text, True) or _has_any(text, tuple(kinds)):  # "books" are Eldrin's trade as well
        return {}
    return {other: tid for other, tid in _sellers_of(text, at_least=4).items() if other != npc}


def _wares_named(npc: str, text: str, vip_unlocked: bool) -> list[tuple[int, str, str]]:
    """(position, trade id, label) of this merchant's wares in the text, the first one first. A word that is only part of
    another merchant's ware does not count: a shulker shell is no nautilus shell. A locked ware comes last."""
    text = _NOT_THE_METAL.sub(lambda m: " " * len(m[0]), text)
    others = [k for other, wares in _WARES.items() if other != npc for keys, _, _ in wares for k in keys if " " in k]
    own = {k for keys, _, _ in _WARES.get(npc, []) for k in keys}
    foreign = [k for k in others if k not in own and mentions(text, *_forms(k))]
    found = []
    for keys, tid, label in _WARES.get(npc, []):
        hits = [at for k in keys if not any(re.search(rf"(?<!\w){re.escape(k)}(?!\w)", f) for f in foreign) and (at := find_mention(text, *_forms(k))) >= 0]
        if hits and not tid.endswith("*"):
            found.append((tid.startswith("vip_") and not vip_unlocked, min(hits), tid, label))
    return [w[1:] for w in sorted(found, key=lambda w: w[:2])]


def _bare_ware(npc: str, text: str) -> bool:
    """Nothing but the name of a ware: "saddle", "and a name tag?", "terracotta 32"."""
    known = {w for keys, _, label in _WARES.get(npc, []) for k in (*keys, label) for w in _clean(k).split()}
    left = [w for w in _clean(text).split() if w not in _FILLER and not w.isdigit() and w not in known and not any(w in _forms(k) for k in known)]
    return not left


def _match_natural_trade(npc: str, msg: str, vip_unlocked: bool) -> tuple[str, str] | None:
    """The ware a player wants or asks the price of ("buy a saddle", "I need an anvil", "saddle?"). `orders_ware` tells
    whether that is an order; anything less is answered with the price."""
    msg = " ".join(strip_tags(msg).lower().split())
    plain = _clean(msg)
    if _BOUGHT.search(plain) or re.search(r"\bwant to (?!buy|purchase|get|have|trade|level up)", plain):
        return None
    how_to_get = bool(re.search(r"\b(?:how|where) (?:do|can) i (?:get|find)\b", plain))
    wants = how_to_get or _has_any(msg, _BUY_WORDS + _PRICE_WORDS + _WISHES) or (
        is_asking(msg) and _has_any(msg, ("do you have", "in stock", "have you got"))
    ) or _has_any(msg, ("sell", "bán")) or bool(
        (m := re.search(r"(?<!\w)(?:có|còn|co|con) (.+) (?:không|khong)\W*$", msg)) and _wares_named(npc, m[1], vip_unlocked)  # "có yên không"
    )
    if not (wants or _bare_ware(npc, msg)):
        return None
    sellers = who_sells(msg)
    if (sellers and npc not in sellers) or asks_buyer(msg) or sells_to_merchant(msg):
        return None

    # The ware named first after the buying word is the wanted one: "buy rockets for my elytra", "mua than để nung sắt"
    after_verb = max(0, min((at for at in (find_mention(msg, *_forms(v)) for v in _BUY_WORDS) if at >= 0), default=0))
    for text in (msg[after_verb:], msg):
        if named := _wares_named(npc, text, vip_unlocked):  # how to come by a relic is a story, no sale
            return None if how_to_get and named[0][1].startswith("mythic_") else named[0][1:]
    return _ware_with_a_typo(npc, msg) if wants else None


def _ware_with_a_typo(npc: str, text: str) -> tuple[str, str] | None:
    """ "sadle please" """
    single = {k: (tid, label) for keys, tid, label in _WARES.get(npc, []) for k in keys if k.isascii() and len(k) >= 5 and " " not in k and not tid.endswith("*")}
    for word in _clean(text).split():
        if len(word) >= 5 and not any(word in _forms(k) for k in single) and (near := get_close_matches(word, single, 1, 0.82)):
            return single[near[0]]
    return None


def orders_ware(npc: str, message: str, trade_id: str, lot: int, vip_unlocked: bool) -> bool:
    """A clear order for this very ware. A question, a wish, another number or somebody else's plans only get the price."""
    text = " ".join(strip_tags(message).lower().split())
    numbers = {int(n) for n in re.findall(r"\b\d{1,6}\b", text)} - {1, lot}
    return (
        _has_any(text, _BUY_WORDS) and not numbers and not is_asking(text) and not is_declining(text) and not _NO_ORDER.search(_clean(text))
        and any(tid == trade_id for _, tid, _ in _wares_named(npc, text, vip_unlocked)) and (_match_natural_trade(npc, text, vip_unlocked) or ("",))[0] == trade_id
    )


def also_wants(npc: str, message: str, trade_id: str, vip_unlocked: bool) -> str:
    """The second ware of "buy a saddle and a name tag", or ""."""
    text = " ".join(strip_tags(message).lower().split())
    rest = [tid for _, tid, _ in _wares_named(npc, text, vip_unlocked) if tid != trade_id and tid.removeprefix("vip_") != trade_id.removeprefix("vip_")]
    return rest[0] if rest and re.search(r"\b(?:and|also|plus|with|va|voi|cung)\b|[,&+]", _clean(text) + (" , " if "," in text else "")) else ""


def orders_cleansing(message: str) -> bool:
    """ "lift the curse", "giải nguyền giúp tôi"; not "my sword is cursed", and surely not "curse you!"."""
    return not is_asking(message) and not is_declining(message) and bool(re.search(
        r"\b(?:lift|remove|cleanse|break|burn|take off|get rid of|clear|purge|undo)\b.*\bcurs\w*|^cleanse\b|\b(?:giai|xoa|go|tay|bo) (?:loi )?nguyen\b(?! (?:lieu|vat))", _clean(strip_tags(message))
    ))


def asks_ware_use(npc: str, message: str) -> str:
    """The trade id a question like "what is a nautilus shell for?" or "tell me about obsidian" is about, or ""."""
    text = strip_tags(message).lower()
    if not re.search(
        r"\b(?:what|whats) (?:is|are|s|does|do)\b(?! your)|\b(?:used?|good|use of) for\b|\bfor what\b|\bhow (?:do|can) i (?:use|keep|wax|hatch|hang)\b|\babout\b|\bis (?:\w+ ){1,4}(?:good|worth|durable)\b"
        r"|\b(?:de|dung|xai) (?:de )?lam gi\b|\btac dung\b|\bcong dung\b|\bla gi\b|\b(?:dung|xai) (?:sao|the nao|lam sao|nhu the nao)\b|\bke ve\b|\bnoi ve\b", _clean(text)
    ) or _has_any(text, _PRICE_WORDS):
        return ""
    own = _wares_named(npc, text, True)
    return own[0][1] if own else next((tid for tid in _sellers_of(text).values() if not tid.endswith("*")), "")


def _role_fallback(ctx: FallbackContext, msg: str, default_speech: str = "") -> NpcDecision:
    npc = ctx.npc_id
    p = ctx.player
    msg = strip_tags(msg)
    ware = _match_natural_trade(npc, msg, ctx.vip_unlocked)
    if sells_to_merchant(ctx.message):
        return NpcDecision(f"I only sell, {p}. Odette takes your goods to the villagers and brings you their Emeralds.", "friendly", "none", {}, 0, "")

    # Shared bilingual quest ledger/guide/abandon intent detection (works for BOTH normal & low-rep!)
    q_intent, q_npc_hint = detect_quest_chat_intent(ctx.message, has_active=bool(ctx.active_quest_summary))
    if q_intent and q_intent != "abandon_quest" and not is_guild_traitor(ctx.reputation):
        # A purchase or a bounty claim wins over a vague quest question.
        wants_trade = ware is not None and not ctx.active_quest_summary
        wants_bounty = npc == "orin" and ctx.unclaimed_bounties > 0 and not names_quest(ctx.message)
        if wants_trade or wants_bounty:
            q_intent = None
    if q_intent != "abandon_quest" and ctx.guide_line and not ctx.active_quest_summary and not names_quest(ctx.message):
        q_intent = None  # "where is Orin?" asks about Orin, not about a task
    if q_intent == "abandon_quest":
        return NpcDecision(
            speech="Are you sure you wish to drop that task?",
            emotion="solemn",
            tool="abandon_quest",
            args=({"npc_id": q_npc_hint} if q_npc_hint else {}),
            reputation_delta=0,
            memory_note="",
        )
    if q_intent in {"quest_info_list", "quest_info_where", "quest_info_guide"}:
        mode = q_intent.replace("quest_info_", "")
        args_info: dict[str, Any] = {"mode": mode}
        if q_npc_hint:
            args_info["npc_id"] = q_npc_hint
        return NpcDecision(
            speech="Let me check the quest ledger.",
            emotion="friendly",
            tool="quest_info",
            args=args_info,
            reputation_delta=0,
            memory_note="",
        )

    # Reputation lockout for known Guild traitors (always checks Valoria Guild rep, never Syndicate!)
    if is_guild_traitor(ctx.reputation):
        # Quest turn-in / offer must still work offline so players can redeem themselves!
        if is_quest_turn_in(ctx.message) or _has_any(msg, ("done",)):
            return NpcDecision(
                speech=f"Let me inspect what you brought, {p}.",
                emotion="warning",
                tool="complete_quest",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if _has_any(msg, (
            "quest", "task", "errand", "work", "job", "chore", "redeem",
            "what do i need to do", "how to raise rep", "how do i fix",
            "nhiệm vụ", "việc gì", "nhận việc", "xin việc", "làm việc",
            "gỡ án", "chuộc lỗi", "chuộc tội", "sửa sai", "làm sao tăng danh vọng",
            "tăng danh vọng", "phụ việc", "làm gì để",
        )):
            if ctx.active_quest_summary:
                # Mentioning the quest is not handing it in: never consume items here.
                return NpcDecision(
                    speech=f"Finish the task you already hold, {p}: {ctx.active_quest_summary[:120]}.",
                    emotion="warning",
                    tool="quest_info",
                    args={"mode": "list"},
                    reputation_delta=0,
                    memory_note="",
                )
            return NpcDecision(
                speech=f"Fine, {p} — take this redemption task. Zero Emeralds, only Guild standing.",
                emotion="warning",
                tool="offer_quest",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        tier_key = "low_rep_hated" if ctx.reputation <= -50 else "low_rep_scorned"
        pool = (ctx.low_rep_lines or {}).get(tier_key) or []
        if pool:
            tmpl = ctx.line_picker(tier_key, pool) if ctx.line_picker else random.choice(pool)
            speech = tmpl.replace("{player}", p)
        else:
            speech = f"The Guild scorns you, {p} — ask for a redemption task instead."
        return NpcDecision(
            speech=speech,
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Natural "come here" movement request for any visiting Merchant NPC!
    if not is_declining(ctx.message) and _has_any(msg, ("come here", "come over", "step closer", "walk over", "follow me", "lại đây", "qua đây", "đến đây")):
        return NpcDecision(
            speech=f"Coming right over, {p} — hold steady a moment!",
            emotion="friendly",
            tool="come_here",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if ctx.guide_line and not ware and (is_asking(ctx.message) or not is_declining(ctx.message)):
        return NpcDecision(
            speech=ctx.guide_line, emotion="friendly", tool="none", args={}, reputation_delta=0, memory_note="",
        )

    # Personality resonance check (works even 100% offline!)
    reaction = evaluate_message_resonance(npc, ctx.message, ctx.trust_score, ctx.mood)
    if reaction.matched_dislikes and not ware and not _has_any(msg, ("buy", "purchase", "mua", "quest", "nhiệm vụ")):
        return NpcDecision(
            speech=ctx.lore_line if chat_topic(ctx.message) == "insult" and ctx.lore_line else f"Mind your words, {p}. I do not care for such talk.",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=-2,
            memory_note=f"{p} offended {npc} by mentioning {reaction.matched_dislikes[0]}.",
        )
    errand = _role_errand(ctx, msg, default_speech)
    if errand.tool != "none" or not errand.stock or not reaction.matched_likes or is_question_like(ctx.message):
        return errand
    return NpcDecision(
        speech=f"Hah, now you speak my language, {p}! Such talk brightens my day — ask me anything or browse my wares!",
        emotion="friendly",
        tool="none",
        args={},
        reputation_delta=2,
        memory_note=f"{p} bonded warmly with {npc} over {reaction.matched_likes[0]}.",
    )


def _role_errand(ctx: FallbackContext, msg: str, default_speech: str) -> NpcDecision:
    """What the player wants done: hiring, deals, trades, quests, services."""
    p, npc = ctx.player, ctx.npc_id
    if ctx.active_quest_summary and names_quest(ctx.message) and not is_quest_turn_in(ctx.message):
        return NpcDecision(
            f"You already carry a Guild task, {p}: {ctx.active_quest_summary[:130]}. Bring back the goods when ready!",
            "friendly", "quest_info", {"mode": "list"}, 0, "",
        )
    just_looks = re.search(r"\bjust (?:looking|browsing)\b|^(?:chi )?(?:xem|ngam) (?:thoi|choi|hang)\b", _clean(strip_tags(ctx.message)))
    if just_looks or is_refusal(ctx.message) or (is_declining(ctx.message) and not is_asking(ctx.message)):
        if _has_any(msg, ("trial", "challenge", "thử thách")):
            rest = "No shame in waiting: the trial will keep."
        elif _has_any(msg, _BUY_WORDS) or _wares_named(npc, msg, True):
            rest = "My wares can wait."
        else:
            rest = "I am here when you need me."
        return NpcDecision(f"As you wish, {p}. {rest}", "friendly", "none", {}, 0, "", final=True)
    if re.search(r"\bremember me\b|\bnho (?:toi|minh|em|con|ta) (?:khong|chu)\b", _clean(strip_tags(ctx.message))):
        fact = next(iter(ctx.known_facts or []), "")
        line = f"We have hardly met, {p}. Tell me about yourself." if ctx.familiarity == "Stranger" else f"Of course I do, {p}. {fact}".strip()
        return NpcDecision(line, "friendly", "none", {}, 0, "")
    # Master Cedric: Hire Guild Master Builder (Bram — Apprentice / Journeyman / Grandmaster)
    # Naming a hireling is no wish for him: "Sera is pretty", "I hired Bram yesterday"
    wants_help = asks_about_hiring(msg) or looks_for_someone(msg) or bool(re.search(
        r"\b(?:need|want|give me|sell me|buy|send|call|summon|bring|can|mua|muon|cho|goi|giup|xay ho|san phang)\b|^(?:recruit |veteran |elite )?\w+(?: recruit| veteran| elite| please)?$", _clean(strip_tags(msg))
    ))
    if re.search(r"\bi (?:have |already |just )*hired\b|\bda thue\b|\bthue (?:\w+ )+(?:roi|hom qua)$", _clean(msg)):
        wants_help = False
    if npc == "cedric" and wants_help and _has_any(msg, ("hire builder", "builder", "bram", "thợ xây", "tho xay", "thuê thợ", "thue tho", "xây hộ", "xay ho", "san phẳng", "san phang")):
        tier = "journeyman"
        if _has_any(msg, ("grandmaster", "master", "fast", "nhanh", "cao cấp", "cao cap", "tier 3")):
            tier = "grandmaster"
        elif _has_any(msg, ("apprentice", "cheap", "rẻ", "re", "học việc", "hoc viec", "tier 1")):
            tier = "apprentice"
        return NpcDecision(
            speech=f"Splendid choice, {p}! Summoning Bram the Guild Builder ({tier.title()}) with a Surveyor's Wand — remember, my friends earn up to -30% off labor!",
            emotion="friendly",
            tool="hire_builder",
            args={"tier": tier},
            reputation_delta=1,
            memory_note=f"{p} hired Bram the Guild Builder ({tier}) via Master Cedric.",
        )

    # Check Special Deal acceptance ("take the special deal", "buy the deal", "chốt ưu đãi")
    if ctx.special_deal_id and _has_any(msg, DEAL_WORDS):
        return NpcDecision(
            speech=f"A shrewd eye for a bargain, {p}! Sealing your Special Deal for {ctx.special_deal_label} right now!",
            emotion="amused",
            tool="execute_trade",
            args={"trade_id": ctx.special_deal_id},
            reputation_delta=1,
            memory_note="",
        )

    # Check natural-language purchase across all 10 merchants (regular + VIP + Daily Mythic)!
    trade_match = _match_natural_trade(npc, msg, ctx.vip_unlocked)
    if trade_match and not trade_match[0].startswith("vip_") or trade_match and ctx.vip_unlocked:
        tid, label = trade_match
        return NpcDecision(
            speech=f"A fine choice, {p}! Let us seal the deal for {label} right now.",
            emotion="friendly",
            tool="execute_trade",
            args={"trade_id": tid},
            reputation_delta=1,
            memory_note="",
        )

    # Quest completion / offer detection across Guild NPCs
    if is_quest_turn_in(ctx.message) and (ctx.active_quest_summary or names_quest(ctx.message)):  # "I finished my house" is no task
        return NpcDecision(
            speech=f"Let us inspect what you brought, {p}!",
            emotion="friendly",
            tool="complete_quest",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if asks_for_quest(ctx.message):
        if ctx.active_quest_summary:  # "any more work?"
            return NpcDecision(f"One task at a time, {p}: finish the one you carry.", "friendly", "quest_info", {"mode": "list"}, 0, "")
        if npc in {"cedric", "freya", "orin", "lyra"}:
            return NpcDecision(
                speech=f"Splendid initiative, {p}! I have an urgent Guild errand for you — complete it and fine Emeralds are yours!",
                emotion="friendly",
                tool="offer_quest",
                args={},
                reputation_delta=0,
                memory_note="",
            )

    if npc == "eldrin" and not trade_match and _has_any(msg, ("book", "tome", "enchantment", "sách", *_OTHER_TOMES)):
        return NpcDecision(f"My tomes, {p}: Unbreaking, Efficiency, Protection and Feather Falling. Name one, and I name its price.", "solemn", "none", {}, 0, "")
    if not trade_match and (_has_any(msg, ("buy", "purchase", "sell me", "mua", "bán cho", *_ASKS_STOCK)) or re.search(r"(?<!\w)bán .*không\W*$", msg) or (_has_any(msg, _WISHES) and _NOT_THE_METAL.search(msg))) and not (
        npc == "thorne" and _has_any(msg, ("sera", "finn", "elara", "garrick"))
    ) and not _BOUGHT.search(_clean(msg)) and not re.search(
        r"\bdo you have (?:a |any |some )?(?:time|minute|moment|name|idea|news|advice|room|fun)\b", _clean(msg)
    ):
        shelf = ", ".join(label for _, tid, label in _WARES[npc] if not tid.startswith(("vip_", "mythic_", "book_*")))
        return NpcDecision(f"That is not on my shelf, {p}. I have: {shelf}.", "friendly", "none", {}, 0, "")

    if npc == "thorne":
        if wants_help and _has_any(msg, ("sera", "knight", "tank", "backup", "guard", "cận chiến", "vệ sĩ")):
            return NpcDecision(
                speech=f"A sturdy choice, {p}! Sera the Shieldmaiden shall guard your flank — let her step forth!",
                emotion="friendly",
                tool="hire_companion",
                args={"companion_id": "sera"},
                reputation_delta=1,
                memory_note="",
            )
        if wants_help and _has_any(msg, ("finn", "archer", "bowman", "cung thủ")):
            return NpcDecision(
                speech=f"Sharp eyes win battles, {p}! Finn the Pathfinder joins your expedition!",
                emotion="friendly",
                tool="hire_companion",
                args={"companion_id": "finn"},
                reputation_delta=1,
                memory_note="",
            )
        if wants_help and _has_any(msg, ("elara", "healer", "cleric", "buffer", "hồi máu", "chữa thương")):
            return NpcDecision(
                speech=f"Dawn's grace upon you, {p}! Elara the Dawnmender joins to heal and hasten you!",
                emotion="friendly",
                tool="hire_companion",
                args={"companion_id": "elara"},
                reputation_delta=1,
                memory_note="",
            )
        if wants_help and _has_any(msg, ("garrick", "lancer", "horseman", "kỵ sĩ")):
            return NpcDecision(
                speech=f"Mount up, {p}! Garrick the Iron Lancer rides to your side!",
                emotion="friendly",
                tool="hire_companion",
                args={"companion_id": "garrick"},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            stock=True,
            speech=(
                f"Captain Thorne of the Mercenary Guild, {p}! Hire Sera (Shield Tank), Finn (Archer Scout), Elara (Healer/Buffer), or Garrick (Mounted Lancer)!"
            ),
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "eldrin":
        if orders_cleansing(msg) or mentions(msg, "cursed", "bị nguyền") or (
            _has_any(msg, ("curse", "giải nguyền", "xóa nguyền")) and _has_any(msg, (*_PRICE_WORDS, "can you lift", "can you remove", "can you cleanse", "need", "want", "please", "get rid of"))
        ):  # the director names the price first unless it is an order
            return NpcDecision(
                speech=f"Hold thy cursed relic aloft, {p} — for 8 Emeralds, arcane fire shall sever every dark binding!",
                emotion="solemn",
                tool="cleanse_curse",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Arcane greetings, {p}. I offer Unbreaking III, Efficiency IV, Protection III, Feather Falling IV, Lapis, and Curse Cleansing!",
            stock=True,
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "cedric":
        greet = "Welcome back, master builder" if ctx.familiarity in {"Familiar", "Confidant"} else "Well met, architect"
        return NpcDecision(
            speech=f"{greet} {p}! I supply Deepslate Bricks, Terracotta, Copper, Froglights, and Scaffolding — or ask me for a builder's quest!",
            stock=True,
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "freya":
        return NpcDecision(
            speech=f"Warm hearth and full baskets, {p}! I trade Golden Carrots, Honeycomb, Leads, Cherry Saplings, and Cakes — or ask for a harvest errand!",
            stock=True,
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "xylar":
        return NpcDecision(
            speech=f"Beyond the dragon's sky, trade endures, {p}. Ask for Elytra Rockets, End Rods, Dragon's Breath, Shulker Shells, or Chorus Fruit!",
            stock=True,
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "barnaby":
        if _has_any(msg, ("scam", "rip off", "stupid", "thief", "shut up", "ngu", "cút", "lừa đảo")):
            return NpcDecision(
                speech=f"Watch that tongue, {p}! Insulting Barnaby's fine wares is a swift way to pay full price!",
                emotion="warning",
                tool="none",
                args={},
                reputation_delta=-2,
                memory_note="",
            )
        if _has_any(msg, ("discount", "haggle", "bargain", "vip", "deal", "secret", "cheaper", "handsome", "giảm giá", "mặc cả", "ưu đãi", "bạn hiền")) or trade_match:
            if ctx.vip_unlocked:
                return NpcDecision(
                    speech=f"My secret VIP chest is already open for you, {p}! Ask me in chat for a Discount Name Tag, Heart of the Sea, or Sniffer Egg!",
                    emotion="amused",
                    tool="none",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )
            if ctx.reputation >= 10:
                return NpcDecision(
                    speech=f"Haha, a respected friend of Valoria, {p}! Very well — Barnaby unlocks his secret VIP stock (ask me in chat for Name Tags, Heart of the Sea & Sniffer Eggs)!",
                    emotion="amused",
                    tool="unlock_vip_discount",
                    args={},
                    reputation_delta=2,
                    memory_note=f"Unlocked VIP stock for {p} after reaching Valoria Reputation >= 10.",
                )
            return NpcDecision(
                speech=f"Steady now, {p}! Earn at least 10 Valoria Reputation first to unlock Barnaby's secret VIP deals!",
                emotion="amused",
                tool="none",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            stock=True,
            speech=random.choice([
                f"Welcome, {p}! I carry Saddles, Name Tags, Slimeballs, Nautilus Shells, and Moss — right-click me or tell me what you'd like to buy!",
                f"Finest curiosities across the seven seas, {p}! Try haggling with Barnaby if you're after my secret VIP stock!",
            ]),
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "orin":
        about_trials = _has_any(msg, ("trial", "ascension", "arena", "challenge", "thử thách", "đấu trường"))
        if about_trials and (is_trial_order(ctx.message) or is_asking(ctx.message) or is_consent(ctx.message) or len(msg.split()) <= 3 or _has_any(msg, ("want", "need", "ready", "muốn"))):
            return NpcDecision(
                speech=f"Hah! Now that's the fire of a true champion, {p}! Sound the iron bell — thy Ascension Trial begins!",
                emotion="amused",
                tool="start_ascension_trial",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        about_pay = _has_any(msg, ("bounty", "bounties", "reward", "claim", "pay me", "my money", "tiền thưởng", "phần thưởng", "nhận thưởng", "lĩnh thưởng", "trả tiền"))
        if about_pay and not is_asking(ctx.message) and ctx.unclaimed_bounties <= 0 and _has_any(msg, ("claim", "pay me", "my", "give", "nhận", "lĩnh")):
            return NpcDecision(f"No bounty stands open for you, {p}. Bring down an outlaw and come back.", "neutral", "none", {}, 0, "", final=True)
        if ctx.unclaimed_bounties > 0 and not about_pay:
            return NpcDecision(
                f"There is coin waiting for you, {p}: {ctx.unclaimed_bounties} outlaw(s) down. Say 'I claim my bounty'.",
                "friendly", "none", {}, 0, "", final=chat_topic(ctx.message) in {"", "greet"} and not is_question_like(ctx.message),
            )
        if ctx.unclaimed_bounties > 0 and not is_declining(ctx.message) and (not is_asking(ctx.message) or mentions(msg, "my", "these", "those")):
            return NpcDecision(
                speech=f"Hah! Fine steelwork, {p}! Word reached my forge that you felled {ctx.unclaimed_bounties} brigand(s) — take your bounty in gleaming Emeralds!",
                emotion="friendly",
                tool="claim_bounty",
                args={},
                reputation_delta=2,
                memory_note="",
            )
        return NpcDecision(
            stock=True,
            speech=random.choice([
                f"Hmph, {p}! Need an Anvil, rare Sentry/Dune Armor Trims, or forged iron? Just say what you need — or bring down Riven or Sir Kaelen for bounty coin!",
                f"Don't wander into twilight with a dull blade, {p}. Right-click me or tell me what steel you seek from my forge.",
            ]),
            emotion="neutral",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "lyra":
        recent = ctx.recent_events or []
        recent_death = next(
            (e["summary"] for e in recent if e.get("event_type") == "player_death" and (e.get("actor") or "").lower() == p.lower()),
            None,
        )
        if recent_death:
            return NpcDecision(
                speech=f"The stars told of thy recent misfortune, {p} ({recent_death[:75]}). Ask me for Golden Carrots or brewing reagents before venturing out again.",
                emotion="friendly",
                tool="none",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            stock=True,
            speech=random.choice([
                f"The constellations shine kindly upon thee, {p}. Ask me for XP bottles, Nether Wart, Blaze Powder, Glowstone, or Golden Carrots whenever thou hast need.",
                f"Every vial holds a spark of Valoria's magic, {p}. Prepare thy draughts well before descending into the Nether.",
            ]),
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "vesper":
        if _has_any(msg, ("discount", "haggle", "bargain", "vip", "deal", "secret", "vault", "back shelf", "skull", "ghast", "giảm giá", "mặc cả")) or trade_match:
            if ctx.vip_unlocked:
                return NpcDecision(
                    speech=f"My forbidden vault is already open to you, {p}. Ask for Ghast Tears or a Wither Skull — if you carry enough Gold Ingots.",
                    emotion="amused",
                    tool="none",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )
            syn_rep = ctx.syndicate_rep if ctx.syndicate_rep is not None else ctx.reputation
            if syn_rep >= 15:
                return NpcDecision(
                    speech=f"Heh, sharp eye for rare ash, {p}. Vesper unlocks his forbidden Nether vault — ask in chat for Ghast Tears and Wither Skulls!",
                    emotion="amused",
                    tool="unlock_vip_discount",
                    args={},
                    reputation_delta=2,
                    memory_note=f"Unlocked forbidden Nether VIP stock for {p}.",
                )
            return NpcDecision(
                speech=f"Gold and daring earn my secret vault, {p}. Prove yourself across Valoria first, or stick to Obsidian and Ender Pearls!",
                emotion="neutral",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            stock=True,
            speech=random.choice([
                f"Welcome to the Pit's finest stall, {p}. Obsidian, Crying Obsidian, Ender Pearls, Magma Cream, and Quartz — all traded for Gold Ingots!",
                f"Lost your portal flint or short on Pearls, {p}? Right-click me or simply name the Nether ware you wish to buy!",
            ]),
            emotion="amused",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Aldric the Chronicler (ONLY for aldric — never bleed into other role NPCs!)
    if npc == "aldric":
        if _has_any(msg, ("leaderboard", "death tally", "bảng tử")) or (is_question_like(ctx.message) and _has_any(msg, ("death", "died", "die", "killed", "fell", "fallen", "chết", "tử nạn"))) or (
            _has_any(msg, ("most", "nhiều nhất")) and _has_any(msg, ("death", "died", "chết"))
        ):
            board = ctx.death_leaderboard or []
            if not board:
                return NpcDecision(
                    speech="My mortality ledger remains spotless — not a single hero has fallen in Valoria yet! Most admirable!",
                    emotion="amused",
                    tool="none",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )
            summary = ", ".join(f"{name} ({cnt}x)" for name, cnt in board[:4])
            return NpcDecision(
                speech=f"According to the Royal Chronicle of Valoria, the fallen tally stands thus: {summary}. May their future blades strike truer!",
                emotion="amused",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )

        recent = ctx.recent_events or []
        asks_news = mentions(msg, "news", "new", "recent", "recently", "happened", "tale", "tales", "tin tức", "tin", "có gì mới", "chuyện gì")
        if asks_news and not recent:
            return NpcDecision(f"Today's page is still blank, {p}. Go and give me something to write.", "amused", "none", {}, 0, "")
        if recent:
            highlights = " | ".join(e["summary"] for e in recent[:2])
            return NpcDecision(
                stock=not asks_news,
                speech=f"The freshest ink in Valoria's Chronicle reads: {highlights[:210]}",
                emotion="solemn",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            stock=True,
            speech=(
                f"Greetings, {p}! Valoria's Chronicle awaits great deeds. Ask me of fallen heroes, recent tales, or request maps, books, and rare Shulker Shells."
            ),
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    return NpcDecision(
        speech=default_speech or f"Greetings, {p}! Tell me what wares or aid you seek.",
        stock=True,
        emotion="friendly",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )
