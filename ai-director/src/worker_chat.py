"""Shared bilingual EN/VI worker chat intents, confirmation gate, proactive banter, and return summary (H0.5)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import get_close_matches
from typing import Any

from .memory_store import normalize_fts_text as _strip_vi


@dataclass(frozen=True)
class WorkerChatContext:
    display_name: str
    worker_type: str
    units_done: int
    wages_paid: int
    balance_remaining: int
    last_stop_reason: str = ""
    queue_pos: int = 0
    eta_min: int = 0


_INTENT_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mark_drop_chest", ("drop chest", "shared chest", "inbox chest", "ruong chung", "do chung")),
    ("cancel_trip", ("cancel trip", "cancel the trip", "cancel my trip", "call off", "huy chuyen", "huy don", "thoi chuyen")),
    ("approve_bell", ("approve bell", "dig under the bell", "dig near the bell", "cho dao gan chuong", "cho dao vung chuong", "duoc dao vung chuong")),
    ("set_pen", ("this is the pen", "set pen", "set the pen", "animal pen here", "chuong thu day", "day la chuong", "chon chuong", "dat chuong")),
    ("propose_layout", ("propose", "suggest layout", "storage layout", "de xuat", "chia kho", "sap xep lai kho")),
    ("label_chest", ("this chest", "label a chest", "label chests", "label the chest", "dan nhan", "ruong nay de", "ruong nay chua", "de o ruong nay", "in this chest")),
    ("set_pen_cap", ("gioi han chuong", "pen cap", "cap the pen", "cap pen", "max animals", "toi da chuong")),
    ("bonemeal_off", ("don t use bone meal", "do not use bone meal", "no bone meal", "stop bone meal", "disable bone meal", "without bone meal", "bonemeal off", "no bonemeal", "stop using bone meal", "stop using bonemeal", "dung dung bone meal", "khong dung bone meal", "ngung dung bone meal", "tat bone meal", "bo bone meal", "khong bon phan", "dung bon phan")),
    ("bonemeal_on", ("use bone meal", "use bonemeal", "enable bone meal", "bonemeal on", "dung bone meal", "bon phan", "bot xuong")),
    ("feeding_off", ("stop feeding", "disable feeding", "don t feed", "do not feed", "no feeding", "leave the animals", "ngung cho thu an", "dung cho thu an", "khong cho thu an", "tat cho thu an", "ngung cho an")),
    ("feeding_on", ("feed the animals", "feed animals", "start feeding", "enable feeding", "cho thu an", "cho an thu", "nuoi thu")),
    ("add_field", ("add this field", "add field", "add a field", "add another field", "add a second field", "second field", "them ruong", "mo them ruong")),
    ("mine_ores_off", ("don t mine ore", "do not mine ore", "no ores", "stop mining ore", "leave ores", "leave the ores", "khong dao quang", "dung dao quang", "ngung dao quang", "de nguyen quang")),
    ("mine_ores_on", ("mine ores", "mine ore", "dig ores", "take ores", "collect ores", "allow ores", "dao quang", "lay quang", "dao luon quang", "dao ca quang", "dao het quang", "dao tat ca quang", "lay het quang", "mine everything", "lay luon quang", "lay ca quang")),
    ("discard_cobble_off", ("keep cobble", "keep cobblestone", "don t discard cobble", "giu da vun", "khong bo da")),
    ("discard_cobble_on", ("discard cobble", "drop cobble", "bo bot da vun", "bo da vun", "vut da vun", "vut da cuoi", "vut bot da", "bo bot da cuoi")),
    ("dig_tunnel", ("dig tunnel", "dig stairs", "dig shaft", "dig north", "dig south", "dig east", "dig west", "excavate", "dao ham", "dao cau thang", "dao duong ham")),
    ("treasure_map", ("buried treasure map", "treasure map", "ban do kho bau", "ve ban do kho bau", "kho bau chon")),
    ("map_fill", ("fill map", "chart area", "survey map", "map fill", "mo ban do", "ve ban do vung", "khao sat vung", "ve ban do quanh day",
                  "ve ban do khu nay", "ban do quanh day", "map around here", "map of this area", "map this area", "chart the land")),
    ("explorer_map", ("explorer map", "structure map", "ban do chi duong", "ve ban do chi duong", "ve ban do")),
    ("guide_escort", ("guide me", "escort me", "lead me to", "dan duong", "di cung toi")),
    ("scout_hint", ("scout", "do tin", "trinh sat", "tim duong", "do tham")),
    ("reroll_quest", ("reroll task", "reroll quest", "change quest", "new task instead", "doi viec khac", "doi nhiem vu", "doi viec")),
    ("turn_in_quest", ("turn in", "hand in", "deliver task", "deliver quest", "complete task", "complete quest", "nop nhiem vu", "tra nhiem vu", "nop hang", "giao hang", "hoan thanh nhiem vu")),
    ("daily_quest", ("task today", "quest today", "daily task", "daily quest", "hom nay co viec", "co viec gi khong", "nhiem vu hom nay", "a task", "any task", "any work", "errand", "co nhiem vu", "nhiem vu gi")),
    ("broker_status", ("sold today", "selling best", "sells best", "ban chay", "how much sold", "ban bao nhieu", "ban duoc gi", "daily cap", "hom nay ban bao nhieu", "ban duoc bao nhieu", "tran hom nay")),
    ("allow_sell", ("sell", "cho phep ban")),
    ("stop", ("quit", "dismiss", "leave my service", "you can leave", "you may leave", "fire you", "you re fired", "you are fired",
              "cancel the contract", "cancel our contract", "cancel contract", "end the contract", "end our contract", "end contract",
              "nghi viec", "thoi viec", "duoi viec", "sa thai", "huy hop dong", "ket thuc hop dong", "cham dut hop dong",
              "cho nghi", "tra do", "don t need you any more", "don t need you anymore", "khong can co nua", "khong can anh nua", "khong can ong nua", "khong can bac nua")),
    ("pause", ("pause", "hold on", "wait here", "go home", "take a rest", "take a break", "tam dung", "dung lai", "nghi mot chut", "nghi di", "nghi tay", "nghi chut", "nghi mot lat")),
    ("resume", ("resume", "continue", "go on", "keep going", "keep working", "carry on", "back to work", "start again", "lam tiep", "tiep tuc",
                "lam viec lai", "lam viec di", "lam lai di", "bat dau lai")),
    ("expand_zone", ("expand", "bigger area", "widen zone", "new area", "vung moi", "khu vuc moi", "doi khu vuc", "doi vung", "doi noi lam", "doi cho lam", "chuyen khu vuc", "chuyen noi lam", "chuyen cho lam",
                     "change your area", "change the area", "change area", "change your work area", "change the work area", "move your area", "change where you work", "mo rong", "noi rong", "them vung")),
    ("change_task", ("switch to", "change task", "do instead", "doi viec", "chuyen sang", "lam viec khac")),
    ("ask_price", ("how much", "cost", "price", "rate", "wage", "fee", "gia bao nhieu", "bao nhieu", "ton bao nhieu", "phi")),
    ("queue_status", ("queue", "wait", "my turn", "your turn", "whose turn", "turn is it", "hang cho", "bao lau", "thu may")),
    ("status", ("status", "progress", "balance", "done", "tien do", "con bao nhieu", "so du", "lam duoc")),
)

_CONFIRM_REQUIRED_INTENTS: frozenset[str] = frozenset({"expand_zone", "change_task", "stop", "propose_layout", "feeding_on"})

_YES = frozenset({
    "yes", "yeah", "yep", "yup", "aye", "sure", "ok", "okay", "oke", "okie", "confirm", "agree", "agreed", "deal", "accept",
    "go ahead", "do it", "of course", "absolutely", "please do", "sounds good", "go for it", "chot don",
    "i ll take it", "i will take it", "buy it", "take it", "lay luon", "lay di", "mua luon", "mua di",
    "u", "uh", "um", "vang", "da", "co", "duoc", "dong y", "chap nhan", "chot", "xac nhan", "nhat tri", "hop tac", "lam di",
})
_YES_TAIL = frozenset({
    "please", "do it", "go ahead", "send him", "send her", "send for him", "send for her", "call him", "call her",
    "goi di", "goi han di", "goi anh ay di", "goi co ay di", "goi ho di", "cedric", "thorne", "hire him", "hire her", "hire them", "deal", "thanks", "thank you", "let s go", "yes",
    "ok", "okay", "oke", "i ll take it", "i will take it", "buy it", "take it", "mua", "mua luon", "mua di", "lay luon", "lay di",
    "di", "nhe", "nha", "a", "luon", "thue di", "thue luon", "thue nhe", "ban oi", "em", "anh", "roi", "ngay", "dong y", "vang",
})
_NO = frozenset({
    "no", "nope", "nah", "forget it", "no wait", "wait no", "oh no", "no no", "no stop", "cancel", "deny", "decline", "never mind", "nevermind", "not now", "no thanks", "no thank you", "stop",
    "khong", "thoi", "huy", "thoi huy", "huy di", "thoi khong", "khong can", "khong thue", "de sau", "thoi de sau", "dung", "khoi",
})
_START = frozenset({"start", "begin", "done", "ready", "start work", "bat dau", "bat dau di", "xong", "xong roi", "san sang", "lam di"})

_CREW_NAMES = "bram|rurik|sera|finn|elara|garrick"
_NAMES = r"mira|isolde|tomas|alder|odette|lucan|dorin|brokk|kestrel|wren"
_POLITE = rf"(?:(?:please|ok|okay|hey|no|now|just|can you|could you|you|must|should|i|said|want|need|to|thoi|hay|xin|nay|{_NAMES})\s+)*"
# "stop" and up to four more words; "stop at y 11" and "stop by" tell something else.
_STOP_EN = re.compile(
    _POLITE + r"(?:stop|halt)(?:\s+(?!(?:at|by|when|before|after|if|until|worrying|talking)\b)\w+){0,4}"
    rf"|{_POLITE}(?:don t|dont|do not)\s+(?:work|harvest|sort|farm)(?:\s+(?:any ?more|now|today|for now))?"
)
_NO_DIG_EN = re.compile(r"\b(?:don t|dont|do not|never|no more)\s+(?:dig|digging|mine|mining|tunnel\w*)\b")
_STOP_VI = re.compile(
    r"^(?:(?!đừng|không|sao|vì|khi)\S+\s+){0,3}(?:dừng|ngừng|ngưng)(?:\s+(?!chưa|vậy)\S+){0,4}$"
    r"|(?<!\w)(?:đừng|không cần|dừng|ngừng)(?:\s+có)?\s+đào(?!\w)|(?<!\w)(?:đừng(?:\s+\S+){1,3}|không\s+(?:đào|làm|xếp|gặt)(?:\s+\S+){0,2})\s+nữa(?!\w)"
)
_STOP_VI_PLAIN = re.compile(
    _POLITE + r"(?:dung|ngung)(?:\s+(?:lai|di|dao|lam|viec|ngay|nua|tay|thoi|nhe|ham))*|.*\b(?:dung|khong can)\s+dao\b.*|.*\bkhong dao\b.*\bnua"
)
_ANOTHER_NO = re.compile(r"\b(?:feed\w*|bone ?meal|ores?|sell\w*|cobble\w*|thu an|ga an|bo an|bon phan|bot xuong|quang|ban|bo da)\b")


def is_stop_order(message: str) -> bool:
    """The worker shall stop what it is doing ("stop", "stop digging", "đừng đào nữa"), not just one habit of it."""
    raw = re.sub(r"\s+", " ", strip_tags(message).lower()).strip(" .!")
    plain = _clean(raw)
    if re.search(r"\d", plain) or _ANOTHER_NO.search(plain):
        return False
    if _STOP_EN.fullmatch(plain) or _NO_DIG_EN.search(plain):
        return True
    # "đúng", "dùng", "đừng" and "dừng" are one word without accents, so accents decide as soon as there are any
    return bool(_STOP_VI.search(raw) if _strip_vi(raw) != raw else _STOP_VI_PLAIN.fullmatch(plain))


# Any of these makes a sentence a question, a doubt or a refusal, never an order to hire.
_NOT_AN_ORDER = re.compile(
    r"\b(?:can i|could|should|would i|may|might|maybe|if|when|how|what|who|why|which|where|any|anyone|anybody|someone|"
    r"somebody|don t|dont|not|never|no|later|cost|price|is there|are there|do you|tell me|about|"
    r"khong|dung|chua|neu|khi|bao nhieu|gia|ai|co the|duoc|sao|nao|the nao|tai sao|lam gi|gi|thu)\b"
)
_HIRE_VERB = r"(?:hire|recruit|employ|thue|tuyen)"


_SLANG = {
    "ko": "không", "kg": "không", "hok": "không", "hông": "không", "hem": "không", "dc": "được", "đc": "được", "bn": "bao nhiêu",
    "nhiu": "nhiêu", "ntn": "như thế nào", "thik": "thích",
}


def spell_out(message: str) -> str:
    """ "bán dc bao nhiu ko" in full words. The added accents would tell the matchers that a message without any has some."""
    low = (message or "").lower()
    accented = _strip_vi(low) != low
    return re.sub(
        r"(?<![\w@])(?:" + "|".join(_SLANG) + r")(?!\w)",
        lambda m: _SLANG[m[0].lower()] if accented else _strip_vi(_SLANG[m[0].lower()]), message or "", flags=re.IGNORECASE,
    )


def _clean(text: str) -> str:
    plain = _strip_vi(text or "")
    plain = re.sub(r"[^a-z0-9\s]", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def strip_tags(message: str) -> str:
    """The message without its leading or inline @mentions."""
    return re.sub(r"\s+", " ", re.sub(r"@\w+[,:]?", " ", message or "")).strip()


def _says_right(message: str) -> bool:
    """ "đúng" (right). Without its accents it reads like "dừng" (stop)."""
    return bool(re.fullmatch(r"(?:dạ |vâng |ừ )?đúng(?: rồi| vậy| thế)?(?: ạ)?", strip_tags(message).lower().strip(" .!")))


def is_consent(message: str) -> bool:
    """True only for a message that is nothing but a clear yes."""
    if "?" in (message or ""):
        return False
    plain = _clean(strip_tags(message))
    if plain not in _YES:  # "yess", "okk"
        plain = re.sub(r"^(\w+?)(\w)\2+(?=\s|$)", lambda m: m[1] + m[2] if m[1] + m[2] in _YES else m[0], plain)
    if plain in _YES or _says_right(message):
        return True
    head = next((y for y in sorted(_YES, key=len, reverse=True) if plain.startswith(y + " ")), "")
    if not head:
        return False
    rest = plain[len(head) :].strip()
    while rest:
        tail = next((t for t in sorted(_YES_TAIL, key=len, reverse=True) if rest == t or rest.startswith(t + " ")), "")
        if not tail:
            return False
        rest = rest[len(tail) :].strip()
    return True


_NO_VI = re.compile(  # "thôi khỏi", "thôi không cần đâu", "không mua nữa": nothing but words of refusal
    r"(?:a|o|um|uh|oh|well) (?:thoi|khong|no)|(?:thoi|khong|no) (?:nham|mac qua|dat qua|de sau|cam on|sorry|wrong|too expensive)(?: roi)?|(?:mac qua|dat qua|nham roi|too expensive) (?:thoi|khong|no)"
    r"|(?:(?:thoi|khoi|khong|huy|no|nah)\s+)+(?:thoi|khoi|can|mua|thue|lay|dau|nua|nhe|nha|a|cam on|thanks|thank you)(?:\s+(?:dau|nua|nhe|nha|a|cam on))*"
)


def is_refusal(message: str) -> bool:
    plain = _clean(strip_tags(message))
    return (plain in _NO or bool(_NO_VI.fullmatch(plain))) and not _says_right(message)


def is_start_word(message: str) -> bool:
    return _clean(strip_tags(message)) in _START


def is_question(message: str) -> bool:
    plain = _clean(strip_tags(message))
    return "?" in (message or "") or bool(
        re.match(
            r"(?:can|could|would|will|should|may|do(?! not\b)|does|did|have|has|had|is|are|was|were|what|how|who|where|when|why|which)\b", plain
        )
        or re.search(r"\b(?:khong|bao nhieu|the nao|cho nao|o dau|gi vay|bao gio|khi nao|lam sao|thi sao|ra sao|nhu nao|sao vay)$", plain)
        or re.search(r"\bmấy (?:block|khối|emerald|phút|giờ|tiếng|stack|bậc)\b|\bcó nguy hiểm\b", strip_tags(message).lower())
        or re.search(r"\bchưa$", strip_tags(message).lower().strip(" .!"))
    )


_ASKING = re.compile(
    r"\b(?:what|how|why|which|who|where|when|if|whether|costs?|prices?|tell me|explain|about(?! to)|know|ask|wonder|want to sell|muon ban|"
    r"bao nhieu|gia|la gi|nhu nao|the nao|lam sao|tai sao|vi sao|bao gio|khi nao|o dau|cho hoi|muon hoi)\b|\bgi$"
)
_DECLINING = re.compile(
    r"^(?:(?:no|please|hey|but)\s+)*(?:don t|dont|do not|never)\b(?! have| let)"
    r"|\b(?:don t|dont|do not|won t|wont|cannot|can t|not|never|no longer)\s+(?:\w+\s+)?"
    r"(?:want|need|buy|afford|interested|ready|going|now|yet|sure)\b"
    r"|\b(?:khong|chua|khoi|chang|dung)\s+(?:he\s+|co\s+)?(?:muon|can|mua|lay|thue|dam|san sang|du tien)\b"
)


def is_asking(message: str) -> bool:
    """A question anywhere in the message, also without a question mark. Wider than is_question: use it before paying."""
    return is_question(message) or bool(_ASKING.search(_clean(strip_tags(message))))


def is_declining(message: str) -> bool:
    """A no, alone or inside a sentence ("I don't want to buy", "đừng dịch chuyển")."""
    text = strip_tags(message)
    accented = _strip_vi(text.lower()) != text.lower()
    return is_refusal(message) or bool(_DECLINING.search(_clean(text))) or (accented and mentions(text, "đừng"))


def is_trial_order(message: str) -> bool:
    """ "start trial", "accept the challenge", "trial 3"; merely talking about a trial starts none."""
    plain = _clean(strip_tags(message))
    if re.search(r"\b(?:win|beat|pass|finish|clear|watch|see|leave|stop|end|cancel|thang|vuot|xem|dung|ket thuc|huy)\b", plain):
        return False
    return not is_asking(message) and not is_declining(message) and bool(
        re.search(r"\b(?:start|begin|accept|open|enter|want|ready for|continue|resume|go on with|call|hold|"
                  r"mo|nhan|vao|bat dau|muon|tiep tuc|goi)\s+(?:\w+\s+){0,3}?(?:trial|challenge|thu thach)\b", plain)
        or re.search(r"^(?:valen |orin |god )?(?:trial|tier|thu thach|bac)\s+[1-5]"
                     r"(?: (?:here|now|anyway|all at once|tat ca|o day|cung luc|one (?:on|vs) one|1 ?(?:on|vs?|choi) ?1|"
                     r"one (?:at a time|by one)|in (?:waves|turns)|tung nguoi(?: mot)?|(?:danh )?tay doi|luan phien|theo dot|please|di|nhe))*$", plain)
    )


def asks_trial_status(message: str) -> bool:
    """ "how long left?", "how many are left?", "còn bao lâu nữa?"; not "how long will the tunnel take?" """
    return not mentions(
        message, "tunnel", "work", "job", "field", "crops", "build", "building", "house", "bridge", "trip", "map", "contract",
        "take", "finish", "hầm", "ruộng", "xây", "nhà", "cầu", "bản đồ", "hợp đồng", "xong",
    ) and bool(re.search(
        r"\b(?:how long|how much time|time left|how many (?:are |foes |of them )?(?:left|remain|more)|bao lau|"
        r"con (?:may|bao nhieu) (?:ten|nguoi|dua|phut|ke))\b", _clean(strip_tags(message))
    ))


# Wishes that change a contract, a sign or what may be sold. A question is never such a wish.
CHANGING_INTENTS = frozenset({
    "mine_ores_on", "mine_ores_off", "discard_cobble_on", "discard_cobble_off", "bonemeal_on", "bonemeal_off",
    "feeding_on", "feeding_off", "set_pen_cap", "set_pen", "add_field", "approve_bell", "label_chest",
    "allow_sell", "revoke_sell", "reroll_quest", "expand_zone", "resume", "pause", "stop", "forget_place",
})


def is_polite_request(message: str) -> bool:
    """ "can you mine ores?": wants something, but worded as a question."""
    return bool(re.match(r"(?:can|could|would|will) you\b", _clean(strip_tags(message))))


def is_doubtful(message: str) -> bool:
    """A question or a "don't": never an order. "can you follow me?" still is one."""
    return (is_question(message) and not is_polite_request(message)) or mentions(
        message, "no", "not", "never", "don't", "dont", "won't", "can't", "cannot", "không", "đừng", "chưa"
    )


def is_sell_command(message: str) -> bool:
    """The sentence itself orders the sale ("sell wheat", "hãy bán lúa mì"), it does not just talk about selling."""
    return not is_question(message) and bool(re.match(
        r"(?:(?:please|ok|okay|yes|now|and|also|just|you (?:can|may|should)|i (?:want|allow|need) you to|i d like you to|let s|"
        r"hay|nho|giup|lam on|cu|duoc roi|gio|cho phep|duoc phep|ta muon|toi muon|minh muon|ta|toi|minh|em)\s+)*"
        r"(?:sell|ban)\b", _clean(strip_tags(message))
    ))


def asks_about_hiring(message: str) -> bool:
    return bool(re.search(rf"\b(?:{_HIRE_VERB[3:-1]}|hiring|hired|for hire)\b", _clean(strip_tags(message))))


def is_hire_order(message: str, names: tuple[str, ...]) -> bool:
    """True when the message itself orders this hire ("hire Dorin", "thuê Dorin"); questions and doubts never do."""
    if "?" in (message or ""):
        return False
    # "cần" (need) and "đừng"/"không" (don't) must not be confused with English "can" or lost to accent folding.
    raw = re.sub(r"\bcần\b", "muon", strip_tags(message).lower())
    plain = _clean(raw)
    name = "|".join(re.escape(_clean(n)) for n in names)
    if not re.search(rf"\b{_HIRE_VERB}\s+(?:\w+\s+){{0,2}}?(?:{name})\b", plain):
        return False
    return not _NOT_AN_ORDER.search(plain)


def mentions(message: str, *phrases: str) -> bool:
    """Whole-word search. Accents count when the player typed them, so "thanh" is not "than" and "năm" is not "nam"."""
    return find_mention(message, *phrases) >= 0


def find_mention(message: str, *phrases: str) -> int:
    """Position of the first of these words in the message, or -1."""
    found: list[int] = []
    raw = re.sub(r"\s+", " ", (message or "").lower())
    plain = _clean(message)
    accented = _strip_vi(raw) != raw
    for ph in phrases:
        low = ph.lower()
        has_accent = _strip_vi(low) != low
        hay, needle = (raw, low) if (accented and has_accent) else (plain, _clean(low))
        if needle not in hay:  # no need for the pattern
            continue
        in_raw = re.search(rf"(?<!\w){re.escape(low)}(?!\w)", raw)
        if accented and not has_accent and in_raw is None:
            continue
        hit = re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", hay)
        if hit:
            found.append((in_raw or hit).start())
    return min(found, default=-1)


# Who can be hired (key = worker type, "bram" or "companion"): names, then the work people ask for.
_HIRELINGS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "mira": (("mira", "isolde"), ("storage", "storehouse", "warehouse", "sorting", "sort", "xếp kho", "xếp rương", "xếp đồ", "dọn kho", "thủ kho")),
    "tomas": (("tomas", "alder"), (
        "farm", "farming", "farmer", "crops", "harvest", "herd", "nông trại", "làm ruộng", "trồng trọt", "thu hoạch", "chăn nuôi", "trồng lúa",
        "trồng cây", "nông dân", "làm vườn")),
    "dorin": (("dorin", "brokk"), ("tunnels", "mine", "mining", "miner", "dig", "digging", "tunnel", "caving", "cave", "đào", "đào hầm", "đi hang", "thợ mỏ")),
    "kestrel": (("kestrel", "wren"), ("scout", "scouting", "explorer", "guide", "find a village", "find a place", "find a structure",
                                      "trinh sát", "dẫn đường", "tìm đường", "tìm làng")),
    "odette": (("odette", "lucan"), ("broker", "sell my goods", "môi giới", "bán hàng")),
    "bram": (("bram", "rurik"), ("build", "building", "builder", "construction", "thợ xây", "xây nhà", "xây")),
    "companion": (("sera", "finn", "elara", "garrick"), (
        "guard", "bodyguard", "fighter", "companion", "mercenary", "healer", "fight for me", "fights", "vệ sĩ", "bảo vệ", "đồng đội",
        "lính đánh thuê", "đánh nhau", "đánh giỏi", "archer", "cung thủ", "hồi máu", "chữa thương")),
}


# "How much does a miner cost?": a price for a person, not for a ware
_PERSON = re.compile(
    rf"\b(?:{_NAMES}|{_CREW_NAMES}|miner|digger|farmer|builder|scout|guide|guard|bodyguard|fighter|companion|mercenary|healer|broker"
    r"|tho (?:mo|dao|xay)|thu kho|ve si|dong doi|linh danh thue|moi gioi)\b"
)


def looks_for_someone(message: str) -> bool:
    plain = _clean(strip_tags(message))
    return asks_about_hiring(message) or bool(
        re.search(r"\b(?:who|anyone|anybody|someone|somebody|ai|(?:can|tim|kiem|muon) (?:mot |1 |them |co )?(?:nguoi|tho))\b", plain)
        or (_PERSON.search(plain) and re.search(r"\b(?:how much|costs?|price|bao nhieu|gia)\b", plain))
    )


# "Can you build me a house?", "my chests are a mess", "xây nhà cho tôi": work he wants done, said without asking for anybody
_WORK_FOR_ME = re.compile(
    r"\b(?:can|could|will|would) you\b|\b(?:i|we) (?:need|want|d like|m looking for|am looking for)\b"
    r"|\b(?:build|dig|sort|find|make|farm|guard|flatten) (?:me|my|us|our|this)\b|\bprotect me\b|\b(?:lend|send|get|give) me\b|\b(?:is|are) (?:a mess|too big)\b"
    r"|\b(?:cho|giup|ho|gium) (?:toi|minh|em|con|ta|tui|anh)\b|\b(?:toi|minh|em|con|ta|tui) (?:can|muon)\b|\b(?:san phang|bao ve toi|tim lang|treasure map|ban do kho bau|ve ban do|map (?:the area|this area|of my base))\b|\b(?:xay|dao|don|xep)\b.*\bduoc khong$"
)
# Words for that work which are too common to name anybody by themselves
_WORKPLACES: dict[str, tuple[str, ...]] = {
    "mira": ("chests", "rương", "kho"),
    "tomas": ("farm", "field", "fields", "ruộng"),
    "kestrel": ("village", "stronghold", "fortress", "mansion", "monument", "làng", "thành cổ", "treasure map", "bản đồ kho báu", "vẽ bản đồ", "map the area", "map this area", "map of my base"),
    "bram": ("flatten", "san phẳng"),
    "companion": ("protect me", "guard me", "guard my house", "backup", "tank", "bảo vệ tôi"),
}


def _asks_the_work(message: str) -> bool:
    plain = _clean(strip_tags(message))
    return bool(_WORK_FOR_ME.search(plain)) and not is_declining(message) and not re.search(r"\b(?:teach|learn|day toi|chi toi cach)\b", plain)


def wants_work_done(message: str) -> bool:
    return looks_for_someone(message) or _asks_the_work(message) or bool(_work_ordered(message))


def _work_ordered(message: str) -> str:
    """ "Build a bridge", "sell my wheat": whose work a merchant is told to do. "Sell" alone is about the merchant's own wares."""
    work = wished_trade(message)
    asks = is_asking(message) and not is_polite_request(message)  # "where is the nearest village?"
    if asks or complains(message) or (work == "odette" and not parse_sell_order(message).items) or any(mentions(message, *names) for names, _ in _HIRELINGS.values()):
        return ""  # "Bram xây đẹp lắm" is praise, "xây xấu quá" is none
    return work


def asks_about_trade(message: str, worker_type: str) -> bool:
    """ "How do you dig a tunnel?", said to the one whose work it is."""
    return is_question(message) and mentions(strip_tags(message), *_HIRELINGS.get(worker_type, ((), ()))[1])


_WISH_LEAD = (r"^(?:(?:please|hey|ok|okay|now|and|then|so|come|go|(?:can|could|would|will) you|i (?:want|need) you to|help me(?: to)?|let s|help|"
              rf"hay|giup|nho|lam on|xin|ban|anh|co|bac|em|ong|chi|(?:toi|minh) (?:muon|can) (?:ban|anh|co|bac|em|ong)?|{_NAMES}|{_CREW_NAMES})\s+)*")
_WISHES: tuple[tuple[str, re.Pattern[str]], ...] = tuple((k, re.compile(_WISH_LEAD + p)) for k, p in (
    ("dorin", r"(?:(?:dig|mine|excavate)\b|build (?:me )?(?:a |some |the )?(?:tunnel|stairs|staircase)\b|dao\b(?! (?:qua|thai)))"),
    ("tomas", r"(?:(?:harvest|reap|sow|plant|farm)\b|(?:feed|breed) (?:\w+ )?(?:animals?|cows?|chickens?|pigs?|sheep|herd)\b|thu hoach\b|gat\b|trong (?:cay|lua|rau|khoai|ca rot)\b|cho (?:bo|ga|heo|cuu|thu) an\b)"),
    ("mira", r"(?:(?:sort|tidy|organi[sz]e|arrange)\b|(?:sap )?xep (?:lai )?(?:do|kho|ruong)\b|phan loai\b|don kho\b)"),
    ("odette", r"(?:sell(?! (?:me|us)\b)|ban (?!la\b|co\b|di\b|oi\b|cho (?:toi|minh|em|con|tui|ta)\b))\b"),
    ("bram", r"(?:(?:build|construct|flatten)\b|level (?:the|this|my)\b|xay\b|san phang\b)"),
    ("companion", r"(?:heal|protect|guard|defend) (?:me|us|my)\b|" + _WISH_LEAD + r"(?:fight (?:with|for|beside)|(?:kill|attack|shoot) (?:that|the|this|those|him|her|them))\b|" + _WISH_LEAD + r"(?:hoi mau|bao ve (?:toi|minh|ta|nha)|chua cho)\b"),
    ("kestrel", r"(?:scout\b|guide me\b|draw (?:me )?a map\b|(?:find|locate) (?:me )?(?:a|the|the nearest) (?:village|stronghold|biome|mansion|fortress|temple|shipwreck)\b|tim lang\b|dan duong\b)"),
))
_WISH_ACCENTS = {"dao": "đào", "ban": "bán", "gat": "gặt", "xay": "xây"}  # "bạn" is not "bán", "gạt" is not "gặt"


def wished_trade(message: str) -> str:
    """Whose work is wished for: "dig me a tunnel" -> "dorin", whoever hears it; "" when it is no such wish."""
    text = strip_tags(message).lower()
    plain = _clean(text)
    if re.search(r"^where (?:is|are|s) (?:the |a )?(?:nearest|closest) |\b(?:lang|ngoi lang|biome|den) gan nhat\b", plain):
        return "kestrel"
    if is_doubtful(text):
        return ""
    for who, words in _WISHES:
        if m := words.search(plain):
            last = m[0].split()[-1]
            if last == "ban" and _strip_vi(text) == text and not parse_sell_order(text).items:
                continue  # "ban lam duoc gi": "bạn", not "bán"
            if _strip_vi(text) == text or last not in _WISH_ACCENTS or mentions(text, _WISH_ACCENTS[last]):
                return who
    return ""


_COMPLAINS = re.compile(
    r"\byou (?:are|re) (?:so |too |very |really |such )?(?:slow|lazy|late)\b|\byou (?:did|do|have done|ve done) nothing\b|\bnot (?:working|done|finished)\b"
    r"|\b(?:is|are|looks?) (?:so |too |still |really |all )?(?:a mess|messy|crooked|ugly|wrong|broken|empty)\b|\b(?:the|in|a) wrong (?:chest|place|way)\b|\b(?:was|were) wrong\b"
    r"|\bwhy (?:is|are) there (?:no|nothing|so)\b|\bwhy (?:isn t|aren t|hasn t|haven t)\b|\b(?:blew up|destroyed|trampled|ruined) (?:the|my|our)\b"
    r"|\bcham (?:qua|vay|the|nhu)\b|\blon xon\b|\bsao (?:\w+ )?(?:chua|van|cham)\b|\b(?:de|bo|xep|lam) nham\b|\b(?:xau|te) (?:qua|the|vay)\b|\bchang lam gi\b|\bkhong lam gi\b"
)


def complains(message: str) -> bool:
    """ "you are slow", "why is there no wheat?", "đồ vẫn lộn xộn": about the work, so how it stands is the answer."""
    return bool(_COMPLAINS.search(_clean(strip_tags(message))))


_AGAIN = re.compile(r"\b(?:how much|how long|cost|price|what was that|(?:say|tell me) (?:that |it )?again|repeat|bao nhieu|gia|bao lau|noi lai)\b|^what$|^(?:gi|sao)(?: co)?$")


def asks_again(message: str) -> bool:
    """ "how much then?", "nói lại đi": about the price or plan just named, so that is said again."""
    plain = _clean(strip_tags(message))
    return len(plain.split()) <= 6 and not re.search(r"\d|\byou (?:cost|charge|take)\b", plain) and bool(_AGAIN.search(plain))


_CORRECTS = re.compile(r"^(?:(?:no|nope|wait(?=\s*[,.!])|sorry|oops|actually|không|khong|nhầm|nham|nhầm rồi|à|ấy|ý (?:tôi|mình|em|anh) là|i mean(?:t)?|not that|wrong|make it|make that|change (?:it|that) to|đổi thành|doi thanh|đổi sang|doi sang)(?:[\s,.!]+|$))+", re.IGNORECASE)


def corrected(message: str) -> str:
    """What comes after "no, ...": "no, east" -> "east"; "" when nothing is taken back."""
    text = strip_tags(message)
    m = _CORRECTS.match(text)
    return text[m.end():].strip() if m else ""


_OTHER_CHEST = re.compile(r"\b(?:other|another|different|next|khac|kia|ben canh|con lai)\b")


def means_other_chest(message: str) -> bool:
    """ "no, the other chest", "không phải, rương kia": the one just taken is the wrong one."""
    if re.match(r"(?:khong phai (?:cai |ruong )?(?:nay|do|kia)|not (?:this|that) (?:one|chest|box))\b", _clean(strip_tags(message))):
        return True
    rest = _clean(corrected(message))
    return bool(rest) and len(rest.split()) <= 6 and bool(_OTHER_CHEST.search(rest)) and mentions(message, *_CHEST_WORDS, "one", "cái")


_OWN_DIGGING = re.compile(
    r"\b(?:myself|dug|digging|mined)\b|\bi (?:ll|will) dig\b|\b(?:toi|minh|tao|tui|ta) (?:di|dang|se|tu|vua|da) (?:\w+ )?dao\b|\btu dao\b|\bdao (?:nhanh|gioi|cham|dep|kheo|hay)\b|\bde (?:toi|minh|tao|tui) (?:tu )?dao\b"
)
_ABOUT_DIGGING = re.compile(
    r"^(?:(?:so|well|and|but|haha|wow)\s+)*(?:i|he|she|they|it|the|this|that|my|his|her|our|your|nice|great|good|somebody|someone|people)\b(?! (?:want|need|would like|d like|wish|wanna)\b)"
)


def talks_of_digging(message: str) -> bool:
    """ "the tunnel is great", "my friend is digging a hole", "để tôi tự đào": it tells something and orders no tunnel."""
    text = strip_tags(message)
    plain = _clean(text)
    exact = any(p.length or p.direction or p.target_y is not None for p in parse_tunnel_plan(text))
    return (bool(_OWN_DIGGING.search(plain)) and not is_polite_request(text) and not plain.startswith("keep digging")) or (not exact and bool(_ABOUT_DIGGING.search(plain)))


def asks_bond(message: str) -> bool:
    """ "How close are we?", "thân thiết tới đâu rồi?"; not "how close are we to the end?" and not "đào than tới đâu" (coal)."""
    text = strip_tags(message)
    plain = _clean(text)
    return bool(re.search(
        r"\bhow close (?:are|r) (?:we|you and i|you and me)\b(?! to (?!each other))|\bhow (?:well|long) do you know me\b"
        r"|\b(?:our|your) (?:bond|friendship)\b|\bbond level\b|\b(?:do|how much do) you trust me\b"
        r"|\bthan thiet\b.*\b(?:dau|nao|sao|may|chua|khong)\b|\b(?:muc|do)(?: do)? than thiet\b", plain
    )) or (mentions(text, "thân") and bool(re.search(
        r"(?<!dao )(?<!lay )(?<!ban )\bthan (?:nhau )?(?:(?:toi|den) (?:dau|muc nao)|the nao|chua)\b", plain
    )))


def hiring_topics(message: str, *, of_a_merchant: bool = False) -> list[str]:
    """The hirelings a message is about: named ones, or those doing the work somebody is wanted for. A merchant, who does
    no such work himself, also hears it in "can you build me a house?"."""
    text = strip_tags(message)
    named = [h for h, (names, _) in _HIRELINGS.items() if mentions(text, *names)]
    if named or not (wants_work_done(message) if of_a_merchant else looks_for_someone(message)):
        return named
    meant = [h for h, (_, work) in _HIRELINGS.items() if mentions(text, *work, *(_WORKPLACES.get(h, ()) if of_a_merchant and _asks_the_work(message) else ()))]
    return meant or ([_work_ordered(message)] if of_a_merchant and _work_ordered(message) else [])


_CHEST_WORDS = ("chest", "barrel", "box", "paybox", "rương", "hòm", "hộp", "thùng")
_CHEST_ROLES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("drop", ("drop chest", "shared chest", "inbox chest", "rương chung", "đồ chung")),
    ("pay", ("pay chest", "paybox", "pay box", "wage chest", "wages", "salary", "lương")),
    ("stock", ("stock chest", "stock", "goods chest", "goods", "rương hàng", "hàng bán", "hàng hóa")),
    ("supply", ("supply chest", "supply", "supplies", "vật tư")),
    ("output", ("output chest", "output", "mined goods", "you dig", "you mine", "đầu ra", "đồ đào")),
    ("produce", ("produce chest", "produce", "harvest chest", "nông sản")),
    ("seeds", ("seed chest", "seeds", "poisonous potato", "poisonous potatoes", "hạt giống", "khoai độc", "khoai tây độc")),
)


def parse_chest_role(message: str) -> str:
    """Role the player gives to the chest in sight, or "" (questions about a chest give no role)."""
    if is_question(message) or not mentions(message, *_CHEST_WORDS):
        return ""
    return next((role for role, words in _CHEST_ROLES if mentions(message, *words)), "")


# ------- which chest: "this one", "the same as Mira", "place a chest here", "for everyone", "take your chest away"
_CREW = rf"(?:{_NAMES}|bram|rurik)"
_PLEASE_VI = r"(?:di|nhe|nha|luon|giup|cho|toi|ta|minh|voi|ngay|thoi|a|do)"
_PICK = re.compile(
    r"(?:(?:please|ok|okay|yes|well|then|now|use|take|pick|choose|it s|its|it is|let s|i|i d like|i want|you|you to|can|may|should|"
    r"vang|u|roi|dung|xai|lay|chon|dua|la|o|hay|cu|toi|ta|minh|em|anh|ban|nguoi)\s+)*"
    r"(?:(?:this|that)(?: (?:one|chest|box|barrel))?(?: (?:here|there))?|(?:right )?here|this is (?:it|the one|the chest)"
    r"|(?:cai )?(?:ruong|thung|hom) (?:nay|do|kia)|cai (?:nay|do|kia)|day)"
    rf"(?:\s+(?:please|then|will do|is fine|ne|nay|{_PLEASE_VI}))*"
)
_SAME = re.compile(
    r"(?:(?:please|ok|okay|yes|well|then|now|use|take|share|pick|choose|put it in|vang|u|roi|dung|xai|lay|chon|cho|vao|cu|la)\s+)*(?:"
    r"(?:the )?same(?: (?:pay )?(?:chest|one|box|barrel))?(?: (?:as|with|like) (?:{c}|(?:the )?others?|everyone|everybody))?(?: s)?(?: (?:chest|one|uses|has))*"
    r"|(?:(?:a|the|one|his|her) )?(?:chest )?(?:with|like) {c}(?: s)?(?: chest)?|{c} s (?:pay )?(?:chest|one|box|barrel)"
    r"|(?:cung )?chung(?: (?:mot|cai|ruong|thung|luong))*(?: (?:voi|cua|nhu))?(?: {c})?|ruong chung voi {c}"
    r"|cung (?:mot )?(?:cai )?ruong(?: (?:voi|nhu|cua))?(?: {c})?|(?:cai )?ruong (?:luong )?cua {c}|(?:giong|nhu)(?: ruong)?(?: cua)? {c}"
    rf")(?:\s+(?:please|then|too|{_PLEASE_VI}))*".replace("{c}", _CREW)
)
_PLACE = re.compile(
    r"(?:(?:please|ok|okay|yes|well|then|now|just|(?:can|could|will|would) you|i want you to|hay|xin|nho|giup|lam on|vang|u|roi)\s+)*"
    r"(?:(?:place|put|set|lay|give|make)(?: (?:down|up|out))?(?: (?:me|us))?|(?:dat|de)(?: (?:xuong|cho|giup|toi|ta|minh))*)"
    r"(?: (?:a|an|one|the|your|another|new|my|mot|1|cai|chiec|them|moi))*"
    r"(?P<role>(?: (?!nay\b|kia\b|this\b|that\b|in\b|into\b|on\b|vao\b|trong\b|o\b|label|sign)\w+){0,4}?) (?:chest|barrel|box|paybox|ruong|hom|thung)(?: moi)?(?P<after>(?: (?!nay\b|lam\b)\w+){0,6}?)"
    r"(?: (?:down|here|there|right here|over there|on this block|where i (?:look|am looking)|xuong|(?:o )?(?:day|kia|do|cho nay|cho kia|cho nay ne)))*"
    rf"(?:\s+(?:please|now|for me|for us|{_PLEASE_VI}))*"
)
_ITS_CHEST = r"(?:your|the|this|that|my)(?: \w+){0,2}? (?:chest|box)"
_TAKE_AWAY = re.compile(
    r"(?:(?:please|ok|okay|now|(?:can|could|will|would) you|hay|xin|nho|giup|lam on)\s+)*(?:"
    rf"(?:(?:take|clear|carry|pack|put) (?:back|away|up|down)|pick up|get rid of|clean up) {_ITS_CHEST}"
    rf"|(?:take|clear|carry|pack|put) {_ITS_CHEST} (?:away|back|down|up|with you)(?: again)?"
    r"|(?:don|cat|dep|mang|thu don|thu hoi|thu)(?: dep)?(?: (?:cai|chiec|bo))* ruong(?: (?:luong|cua (?:ban|anh|co|nguoi|ong|em)|nay|kia|do|trong))*(?: di| ve| lai)*"
    rf")(?:\s+(?:please|now|for me|from here|{_PLEASE_VI}))*"
)
_ALL_WORKERS = ("everyone", "everybody", "all of you", "you all", "each of you", "all workers", "all my workers", "all the workers", "every worker",
                "all of them", "tất cả", "mọi người", "cả bọn", "cả nhóm", "cả đám", "mọi thợ", "các thợ", "từng người")
_GETS_PAID = re.compile(
    r"\b(?:take|takes|get|gets|draw|collect|receive)\b(?: \w+){0,2}? (?:pay|wages?|salary)\b(?: \w+){0,2}? (?:here|this|that)\b"
    r"|\b(?:nhan|lay|lanh|linh) luong\b.* (?:day|nay)\b"
)


def is_chest_order(message: str) -> bool:
    """Neither a question nor a refusal, so it may choose a chest."""
    # Without accents "dung chung" is "dùng chung" (share); only "dung dung" can mean "đừng dùng"
    message = re.sub(r"^dung (?=chung|ruong|cai|thung)", "xai ", strip_tags(message).lower())
    return not (is_doubtful(message) or (is_asking(message) and not is_polite_request(message)))


def picks_chest(message: str) -> bool:
    """ "this one", "rương này", "here": nothing but a word for what the player looks at."""
    return is_chest_order(message) and bool(_PICK.fullmatch(_clean(strip_tags(message))))


def parse_same_chest(message: str) -> str | None:
    """Whose chest to share: "the same as Mira" -> "mira", "the same chest" -> "", anything else -> None."""
    plain = _clean(strip_tags(message))
    if not is_chest_order(message) or not _SAME.fullmatch(plain) or "chúng" in message.lower():
        return None
    named = re.search(rf"\b{_CREW}\b", plain)
    return next((h for h, (names, _) in _HIRELINGS.items() if named and named[0] in names), "")


def parse_place_chest(message: str) -> str | None:
    """Role of the chest to put down: "place an output chest here" -> "output", "đặt rương ở đây" -> "". None: no such order."""
    text = strip_tags(message).lower()
    m = _PLACE.fullmatch(_clean(text))
    if not m or is_doubtful(message) or (_strip_vi(text) != text and not mentions(text, "đặt", "để")) or "ruộng" in text:
        return None
    extra = f"{m['role']} {m['after']}".strip()
    return next((r for r, words in _CHEST_ROLES if mentions(text, *words)), None) if extra else ""


def is_pay_for_all(message: str) -> bool:
    """ "this is the pay chest for everyone", "all of you take your pay here", "rương này trả lương cho tất cả"."""
    text = strip_tags(message)
    return is_chest_order(message) and mentions(text, *_ALL_WORKERS) and (
        parse_chest_role(text) == "pay" or bool(_GETS_PAID.search(_clean(text)))
    )


def takes_chest_away(message: str) -> bool:
    """ "take your chest away", "dọn rương đi": the chest the worker once put down, not the goods in it."""
    text = strip_tags(message).lower()
    return bool(_TAKE_AWAY.fullmatch(_clean(text))) and not is_doubtful(message) and "ruộng" not in text


_NOT_HIS_CHEST = ("treasure", "buried", "shipwreck", "loot", "ender chest", "kho báu", "tàu đắm", "rương ender")
_WHICH_CHEST = re.compile(
    r"\b(?:which|what|where)\b.*\b(?:chests?|barrels?|box|paybox)\b|\b(?:chests?|paybox)\b.*\b(?:which|where)\b"
    r"|\b(?:ruong|thung|hom|hop)\b.*\b(?:o dau|cho nao|nao|la gi)\b"
)
_CHANGES_CHEST = re.compile(r"\b(?:change|switch|swap|replace|instead|new|another|doi|thay|chuyen|moi|khac)\b")
_WORK_WORDS = ("work chest", "working chest", "work", "working", "làm việc", "công việc", "goods", "harvest", "shared", "hàng", "nông sản", "đồ đào", "chung")
_PAY_WORDS = ("pay", "wages", "salary", "lương", "trả công", "tiền")


def asks_about_chests(message: str) -> bool:
    """ "which chest do you use?", "rương làm việc của bạn ở đâu": about the worker's own chests, not what to put in one."""
    text = strip_tags(message)
    return is_question_or_which(text) and mentions(text, *_CHEST_WORDS) and not mentions(text, *_NOT_HIS_CHEST, "put", "bỏ", "để gì", "đựng")


@dataclass(frozen=True)
class ChestQuestion:
    kind: str  # "all", "role", "number", "this" (the chest he looks at)
    role: str = ""
    number: int = 0


# A sentence made of these words alone asks about the NPC's own chests. One more word, and it is about something else.
_CHEST_NOUN = frozenset("chest chests barrel barrels box boxes paybox ruong hom hop thung".split())
_CHEST_ASKS = frozenset("show see view list display highlight find locate point where wheres which what whats manage edit check xem tim hien liet chi dau nao gi quan sua".split())
_CHEST_WORDS_ONLY = _CHEST_NOUN | _CHEST_ASKS | frozenset((
    # what the chest is for
    "pay wage wages salary harvest harvested crop crops produce farm seed seeds supply supplies output stock goods sale sell shared drop inbox work working "
    "material materials building mined dug digging ore storage sorted sorting label labels labelled poisonous potato potatoes "
    "luong tra cong tien hang hoa ban nong san thu hoach dau ra do dao hat giong vat tu lieu nguyen chung lam viec nhan phan loai khoai doc tay "
    # everything around it
    "me us i you your yours my mine our the a an all of to for in at on is are was were am be do does did have has use uses used using take takes put puts keep store "
    "please can could would will want need let lets like know tell now again right here there this that these those it its and or with from hey ok okay so then "
    "number one ones each every kind kinds type types position positions location locations place places exactly also still belong belongs whose who "
    "toi minh em anh chi ban nguoi bac ong co ta tui bon cua cho vao de voi va la o day do kia nay ay cai chiec cac nhung may tat ca toan bo het moi so vi tri ke "
    "duoc khong ai a ha vay the di nhe nha giup lam on xin hay voi dang dung xai su nhung nhe nua lai roi thi phai co sach danh ly"
).split()) | frozenset(f"{_NAMES}|{_CREW_NAMES}".split("|"))
_THIS_CHEST_Q = re.compile(
    r"\b(?:is|was|are) (?:this|that|it|these)\b|\b(?:do|did) you (?:still )?(?:use|take|need|have) (?:this|that)\b|\b(?:this|that) (?:chest|box|barrel|one)\b.*\b(?:yours|for|used)\b"
    r"|\b(?:whose|what|which)\b.*\b(?:this|that)\b"
    r"|\b(?:day|nay|do|kia) (?:co )?(?:phai|la)\b|\b(?:ruong|thung|hom|hop|cai) (?:nay|do|kia)\b"
)
_GOODS_GO = (r"harvest|crops?|produce|goods|things|stuff|items|ores?|cobble(?:stone)?|seeds?|materials?|suppl(?:y|ies)|what you (?:dig|harvest|mine|sort|sell)|"
             r"pay|wages|salary")
_WHERE_GOES = re.compile(
    rf"where (?:do|does|are|will) you (?:put|store|keep|drop|leave|take|get|draw|putting|storing|keeping|taking|getting) (?:(?:the|my|all|your|our|of) )*(?P<en>{_GOODS_GO})(?: (?:in|into|from|to))?(?: now)?"
    rf"|where (?:does|do|is|are) (?:(?:the|my|all|your|our) )*(?P<go>{_GOODS_GO})(?: (?:go|goes|going|stored|kept))(?: to| in)?"
    r"|(?:(?:ban|nguoi|bac|ong|anh|co|em) )?(?:dang )?(?:de|cat|bo|chua|lay|nhan) (?P<vi>nong san|hang|do dao|do|thu hoach|hat giong|vat lieu|vat tu|luong)(?: (?:o|vao|tu))? (?:dau|cho nao|ruong nao)(?: vay| the)?"
)


def chest_question(message: str, work: str = "") -> ChestQuestion | None:
    """ "show me your chest", "where are your harvest chest", "is this your pay chest?", "rương lương ở đâu": what is asked about the
    NPC's own chests. `work` is what this NPC calls his work chest. None for an order, and for talk about anything else."""
    text = strip_tags(message).lower()
    plain = _clean(text.replace("'s", "s"))
    if ("ruộng" in text and "rương" not in text) or mentions(text, *_NOT_HIS_CHEST):
        return None
    if m := _WHERE_GOES.fullmatch(plain):
        goods = m["en"] or m["go"] or m["vi"]
        role = ("pay" if goods in {"pay", "wages", "salary", "luong"} else "seeds" if goods in {"seed", "seeds", "hat giong"} and work == "produce"
                else "supply" if goods.startswith(("suppl", "material", "seed", "vat")) or goods == "hat giong" else work)
        return ChestQuestion("role", role) if role else ChestQuestion("all")
    words = plain.split()
    nouns = set(re.findall(r"\w+", text)) if _strip_vi(text) != text else set(words) - {"hom", "hop"}
    if not (_CHEST_NOUN | {"rương", "hòm", "hộp", "thùng"}) & nouns or any(  # "hôm nay" is no "hòm"
            w not in _CHEST_WORDS_ONLY and not re.fullmatch(r"\d{1,2}", w) for w in words):
        return None
    if "ruong" in words and _strip_vi(text) == text and len(set(words) - _CHEST_ASKS - {"ruong"}) == 0:
        return None  # "xem ruong" without accents may be a field
    if "đừng" in text or re.search(r"\bwhat (?:is|are|s) in\b|\bwhats in\b", plain):
        return None  # a refusal, or a question about what lies in it
    named = chest_role_named(text, work)
    if not named and mentions(text, "material", "materials", "vật liệu", "nguyên liệu"):
        named = "supply"
    if not named and mentions(text, "harvested", "crop", "crops", "farm", "thu hoạch"):
        named = work
    asked = is_question(message) or bool(re.search(r"\b(?:whose|gi|nao|ai|khong|a|ha)$|^(?:whose|what|which)\b", plain))
    if _THIS_CHEST_Q.search(plain) and asked and "duoc" not in words:  # "rương này được không" asks whether it will do
        return ChestQuestion("this", named)
    if not _CHEST_ASKS & set(words) or re.search(r"\b(?:put|puts|keep|store|take)\b", plain) and not re.match(r"(?:where|which|what)\b", plain):
        return None
    if number := re.search(r"\b\d{1,2}\b", plain):
        return ChestQuestion("number", number=int(number[0]))
    return ChestQuestion("role", named) if named else ChestQuestion("all")


def is_question_or_which(text: str) -> bool:
    plain = _clean(text)
    return bool(_WHICH_CHEST.search(plain)) and not re.search(r"\b(?:nao cung|di nao|nhe nao)\b", plain)


def chest_role_named(message: str, work: str) -> str:
    """Role of the chest in the player's words; `work` is what this worker calls his work chest."""
    text = strip_tags(message)
    named = next((role for role, words in _CHEST_ROLES if mentions(text, *words)), "")
    return named or ("pay" if mentions(text, *_PAY_WORDS) else work if mentions(text, *_WORK_WORDS) else "")


_ADDS_CHEST = re.compile(
    r"\b(?:too|also|as well|besides|additional|extra|second|third|one more)\b|\b(?:add|another) (?:\w+ ){0,2}?(?:chest|barrel|box)\b"
)
_THIS_CHEST = re.compile(r"\b(?:this|that|here|nay|do|kia|day)\b")


def adds_chest(message: str) -> bool:
    """ "this chest too", "dùng thêm rương này", "place another chest here": one more chest for a role that has one already."""
    text = strip_tags(message)
    plain = _clean(text)
    if not is_chest_order(text) or mentions(text, *_NOT_HIS_CHEST) or not _THIS_CHEST.search(plain):
        return False
    if not mentions(text, *_CHEST_WORDS) and not re.search(r"\b(?:this|that) one\b|\bcai (?:nay|do|kia)\b", plain):
        return False
    if mentions(text, "change", "switch", "swap", "replace", "instead", "đổi", "thay", "chuyển"):
        return False
    if mentions(text, "put", "store", "keep", "bỏ", "cất") and not (parse_chest_role(text) or mentions(text, "harvest")):
        return False  # "I also put wood in this chest" is news
    return bool(_ADDS_CHEST.search(plain)) or mentions(text, "thêm", "nữa", "cũng")


_MATERIAL_WORDS = ("material", "materials", "supply", "supplies", "build with", "building", "vật liệu", "nguyên liệu", "vật tư", "đồ xây", "làm việc", "work")


def names_material_chest(message: str) -> bool:
    """ "this is the material chest", "đổi rương vật liệu sang rương này", said to a builder."""
    text = strip_tags(message)
    return is_chest_order(text) and mentions(text, *_CHEST_WORDS) and mentions(text, *_MATERIAL_WORDS) and bool(
        re.search(r"\b(?:this|that|here|nay|do|kia|day|sang)\b", _clean(text))
    )


def moves_to_chest(message: str) -> bool:
    """ "đổi rương này", "use this chest instead", "rương này là rương làm việc": a chest shall take over a role."""
    text = strip_tags(message)
    return is_chest_order(text) and mentions(text, *_CHEST_WORDS) and not mentions(text, *_NOT_HIS_CHEST) and (
        bool(_CHANGES_CHEST.search(_clean(text))) or picks_chest(text)
        or bool(re.search(r"\b(?:this|that) (?:chest|barrel|box) (?:is|shall be|will be)\b|\b(?:ruong|thung|hom) (?:nay|do|kia) (?:la|lam)\b|\bas (?:the|your|a) \w+ chest\b|\blam ruong\b", _clean(text))
                and mentions(text, *_WORK_WORDS[:6]))
    )


@dataclass(frozen=True)
class ForgetOrder:
    kind: str  # chest | field | pen | area | label | "" when only a number was said, or "ruong" without accents
    number: int  # its number in the worker's list, 0 when not said
    role: str  # "the pay chest", "rương chung": found without looking at it
    every: bool = False  # "all chests", "bỏ hết rương"


_FORGET_NOUNS = {
    "chest": r"chests?|barrel|box|paybox|hom|hop", "": r"ruong|thung", "pen": r"pen|paddock|chuong(?: thu| trai)?",
    "field": r"field|farm|farmland|plot|nong trai", "area": r"zone|area|site|vung|khu(?: vuc)?", "label": r"labels?|signs?|nhan|bang|bien",
}
_FORGET_WORD = (
    r"(?:this|that|the|my|your|our|these|pay|wages?|shared|inbox|drop|supply|supplies|output|produce|harvest|stock|goods|work|working|"
    r"all|every|both|old|other|unused|materials?|building|seeds?|tat ca|toan bo|het|ca|moi|cac|nhung|cu|vat lieu|nguyen lieu|hat giong|"
    r"marked|animal|number|no|on|of|from|at|cai|chiec|thua|manh|so|luong|chung|do|hang|vat tu|nong san|dau ra|lam viec|nay|kia|tren|cua|o|\d{1,2})"
)
# The whole sentence has to be this order: "bỏ gỗ vào rương này", "if you remove this chest" and "don't forget it" are none.
_FORGET = re.compile(
    r"(?:(?:please|ok|okay|hey|no|now|just|well|and|then|(?:can|could|will|would) you|you (?:can|may|should|must)|"
    r"i (?:want|need|d like|would like) you to|"
    rf"hay|xin|nho|thoi|giup|lam on|ban|tu gio|gio|{_NAMES})\s+)*"
    r"(?P<verb>remove|forget(?: about)?|delete|unmark|clear|take down|stop (?:using|tending|farming|working (?:on|in|at))|"
    r"(?:don t|dont|do not|no longer) (?:use|tend|farm)|bo|xoa|go|go bo|quen|loai bo|bo qua|"
    r"(?:dung|khong|ngung|thoi)(?: co)? (?:dung|xai|su dung|cham|cham soc|lam))"
    rf"(?P<before>(?:\s+{_FORGET_WORD})*)\s+(?P<noun>{'|'.join(_FORGET_NOUNS.values())})(?P<after>(?:\s+(?:{_FORGET_WORD}|chests?|ruong|thung))*)"
    r"(?:\s+(?:please|now|any ?more|for me|list|di|nhe|nha|nua|giup|toi|ta|minh|thoi|luon))*"
)
_FORGET_ALL = re.compile(
    r"(?:please )?(?:remove|forget|delete|bo|xoa|go)(?: (?:it|them))? (?:all|everything|tat ca|toan bo|het)(?: (?:of )?(?:them|it|those))?(?: (?:please|di|nhe|nha|luon))*"
)
_FORGET_NUMBER = re.compile(r"(?:please )?(?:remove|forget|delete|bo|xoa)(?: number| no| so)? (\d{1,2})(?: please| di| nhe)?")
_LIST_PLACES = re.compile(
    r"(?:please )?(?:(?:list|show|show me|liet ke|danh sach|cho xem|xem)(?: (?:all|the|my|your|our|of|work|farm|cac|nhung|tat ca|danh sach))*"
    r"|(?:what|which)(?: of)?(?: my)?) (?P<noun>chests|fields|places|areas|zones|pens|ruong|chuong|vung|khu vuc)\b(?P<rest>.*)"
)


_AREA = (r"(?:work(?:ing)? )?(?:areas?|zones?|fields?|farm|farmland|pens?|tunnels?|storehouse|market|sites?|plots?)"
         r"|khu vuc|khu|vung|ruong|canh dong|nong trai|chuong|duong ham|ham|kho")
_AREA_TAIL = (r"(?: (?:you|work|working|in|now|again|please|for me|are|do|tend|farm|trade|sell|dig|sort|cua|ban|nguoi|bac|ong|anh|co|em|dang|lam|viec|"
              r"trong|trot|buon|dao|sap xep|dan lang|villagers?|vung|khu|ruong|cho|lai|di|nhe|nha|voi|giup|toi|minh|xem|nay))*")
_SHOW_AREA = re.compile(
    rf"(?:(?:please|ok|okay|hey|can you|could you|will you|hay|giup|lam on|xin|nho|ban|nguoi|{_NAMES}) )*"
    r"(?:(?:show|highlight|outline|light up|let me see)(?: me| us)?|(?:cho|chi)(?: (?:toi|minh|em|ta|tui|anh))?(?: xem| thay)?|hien(?: thi)?|khoanh|(?:lam|to|bat|chieu) sang|xem)"
    rf" (?:(?:the|your|my|our|all|of|cho toi|cai|ca|cac|nhung|lai|toan bo) )*(?:(?P<noun>{_AREA}){_AREA_TAIL}|where (?:do )?you (?:work|farm|trade|sell|dig|sort)(?: now)?)"
    r"|where do you (?:work|farm|trade|sell things|dig|sort)(?: now)?"
    rf"|(?:where (?:is|are|s) (?:your|the|my)|(?:what|which)) (?:{_AREA})(?: (?:do|are) you (?:work|working|tend|tending|farm|trade)(?: in| on)?)?"
    rf"|(?P<where>{_AREA})(?: (?:lam viec|lam|trong trot|buon ban))?(?: (?:cua )?(?:ban|nguoi|bac|ong|anh|co|em|{_NAMES}))? (?:o dau|cho nao|la cho nao|o cho nao)(?: vay| the)?"
    r"|(?:(?:ban|nguoi|bac|ong|anh|co|em) )?(?:dang )?(?:lam(?: viec)?|trong trot|buon ban) (?:o |trong )?(?:khu vuc|khu|vung) nao(?: vay| the)?"
)


def shows_area(message: str) -> bool:
    """ "show me your area", "highlight the field", "cho tôi xem khu vực làm việc", "where do you work?": he lights up its edges."""
    text = strip_tags(message).lower()
    m = _SHOW_AREA.fullmatch(_clean(text))
    if not m or ("rương" in text and "ruộng" not in text):
        return False
    return (m["noun"] or m["where"]) != "ruong" or _strip_vi(text) != text  # "xem ruong" may be a chest


def parse_forget_order(message: str) -> ForgetOrder | None:
    """ "remove this field", "stop using that chest", "bỏ rương số 2", "remove 2"; None for everything else."""
    text = strip_tags(message).lower()
    plain = _clean(text)
    m = _FORGET_NUMBER.fullmatch(plain)
    if m:
        return ForgetOrder("", int(m[1]), "")
    if _FORGET_ALL.fullmatch(plain):
        return ForgetOrder("chest", 0, "", True)
    m = _FORGET.fullmatch(plain)
    if not m:
        return None
    verb, noun = m["verb"], m["noun"]
    kind = next(k for k, words in _FORGET_NOUNS.items() if re.fullmatch(words, noun))
    if verb in {"clear", "take down", "go"} and kind != "label" and not mentions(text, "gỡ"):
        return None  # "clear this chest" may mean its goods
    if kind != "label" and re.search(r"\b(?:on|of|from|at|tren|o)\b", m["before"]):
        return None  # "remove the goods from this chest"
    if _strip_vi(text) != text:  # accents tell "đừng dùng" from "dùng" and a field from a chest
        if (verb.startswith("dung") and not mentions(text, "đừng", "dừng")) or (verb == "bo" and "bỏ" not in text):
            return None
        kind = "field" if "ruộng" in text else "chest" if kind == "" else kind
    number = re.search(r"\d+", m["before"] + m["after"])
    role = parse_chest_role(re.sub(r"\bchests\b", "chest", text)) if kind in {"chest", ""} else ""
    if not role and kind in {"chest", ""} and mentions(text, "material", "materials", "building", "vật liệu", "nguyên liệu"):
        role = "supply"
    every = mentions(text, "all", "every", "both", "tất cả", "toàn bộ", "hết", "mọi", "cả")
    return ForgetOrder(kind, int(number[0]) if number else 0, role, every)


def parse_list_places(message: str) -> str | None:
    """ "list my fields", "liệt kê rương": "chest", "field" or "" for everything; None when no list is wanted."""
    text = strip_tags(message).lower()
    if shows_area(message):
        return "field"
    m = _LIST_PLACES.fullmatch(_clean(text))
    if not m or (re.match(r"(?:please )?(?:what|which)", m[0]) and not re.match(r" (?:do|are|have) (?:you|i|we)\b", m["rest"])):
        return None
    if m["noun"] == "ruong":
        return "field" if "ruộng" in text else "chest" if "rương" in text else ""
    return "chest" if m["noun"] == "chests" else "" if m["noun"] == "places" else "field"


_NO_WAND = re.compile(
    r"\b(?:lost|lose|broke|missing|misplaced|give me|hand me|get me|need|want|have|another|new|where is|where s)\b(?:\s+\w+){0,4}?\s+wand\b"
    r"|\bwand (?:is|was|got) (?:lost|gone|missing|broken|burnt|stolen)\b|\bwand please\b"
    r"|\b(?:mat|xin|dua|can|het|roi|muon|co|them|lam mat|cho)\b(?:\s+\w+){0,4}?\s+gay\b|\bgay\b.*\b(?:mat|bi mat|dau roi)\b"
)
_KEEPS_WAND = re.compile(
    r"\b(?:no|don t|dont|do not) (?:need|want|give|hand)\b|(?<!can )(?<!may )(?<!could )\bi (?:already )?have (?:a|the|my|your|one|still)\b|\bstill have\b"
    r"|\b(?:khong can|khong muon|khoi can|dung dua|da co|van con|ban|sell)\b"
    r"|\b(?:with|using|used|marked)\b.*\bwand\b|\bbang (?:\w+ )?gay\b"
)


def wants_wand(message: str) -> bool:
    """ "I lost my wand", "can I have a wand?", "mất gậy rồi": it costs nothing, so a polite question counts as well."""
    text = strip_tags(message).lower()
    plain = _clean(text)
    if "wand" not in plain and "gậy" not in text and _strip_vi(text) != text:
        return False  # "gãy" (broken) is another word
    return bool(_NO_WAND.search(plain)) and not _KEEPS_WAND.search(plain)


def parse_chest_label(message: str) -> list[str]:
    """What belongs in the chest: "rương này để gỗ và đá" -> ["gỗ", "đá"]. At most 4 sign lines of 15 characters."""
    text = strip_tags(message).strip(" .!?")
    for pat in (
        r"(?:put|store|keep)\s+(.+?)\s+(?:in|into)\s+(?:this|that|the)\s+chest",
        r"(?:để|cất|bỏ|de|cat|bo)\s+(.+?)\s+(?:ở|vào|trong|o|vao)\s+(?:cái\s+)?(?:rương này|ruong nay)",
        r"^this is (?:the|a|my|our)\s+(.+?)\s+(?:chest|box|barrel)$",
        r"^(?:please\s+)?(?:put|store|keep)\s+(.+?)\s+(?:in\s+)?here$",
        r"^(?:để|cất|de|cat)\s+(.+?)\s+(?:vào\s+|ở\s+|vao\s+|o\s+)?(?:đây|day)$",
        r"^(?:đây là|day la)\s+(?:cái\s+)?(?:rương|thùng|ruong|thung)\s+(.+)$",
        r"(?:this chest|rương này|ruong nay)\s*(?:is\s+)?(?:for|holds?|dùng để|để|chứa|đựng|cho|là|dung de|de|chua|dung|la)?\s*(?:để|đựng|chứa)?\s*(.+)$",
    ):
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            break
    else:
        return []
    out: list[str] = []
    for part in re.split(r"\s*(?:,|/|;|&|\+|\bvà\b|\bva\b|\band\b|\bvới\b)\s*", m.group(1), flags=re.IGNORECASE):
        part = re.sub(r"^(?:(?:all|every|any|my|the|our|of|only|just|tất cả|mọi|các|những|toàn bộ|hết|chỉ|tat ca|cac|toan bo)\s+)+", "", part.strip(), flags=re.IGNORECASE)
        word = re.sub(r"\s+(?:nhé|nha|đi|thôi|giúp ta|giúp tôi|please|only|nhe|di)$", "", part.strip(), flags=re.IGNORECASE)
        if word:
            out.append(word[:15])
    return out[:4]


_SELLABLE: tuple[tuple[tuple[str, ...], str], ...] = (
    (("rotten flesh", "thịt thối"), "rotten_flesh"),
    (("iron ingot", "iron", "sắt", "thỏi sắt", "thanh sắt"), "iron_ingot"),
    (("gold ingot", "gold", "vàng", "thỏi vàng"), "gold_ingot"),
    (("diamond", "diamonds", "kim cương"), "diamond"),
    (("wheat", "lúa mì", "lúa"), "wheat"),
    (("paper", "giấy"), "paper"),
    (("carrot", "carrots", "cà rốt"), "carrot"),
    (("potato", "potatoes", "khoai tây", "khoai"), "potato"),
    (("beetroot", "beetroots", "củ dền"), "beetroot"),
    (("pumpkin", "pumpkins", "bí ngô", "bí đỏ", "bí"), "pumpkin"),
    (("melon", "melons", "dưa hấu", "dưa"), "melon"),
    (("sugar cane", "sugarcane", "mía"), "sugar_cane"),
    (("sweet berries", "berries", "quả mọng"), "sweet_berries"),
    (("stick", "sticks", "que gỗ", "que", "gậy"), "stick"),
    (("coal", "than", "than đá"), "coal"),
    (("string", "sợi chỉ", "chỉ", "tơ"), "string"),
    (("feather", "feathers", "lông vũ", "lông gà"), "feather"),
    (("flint", "đá lửa"), "flint"),
    (("leather", "da", "da bò"), "leather"),
    (("rabbit hide", "da thỏ"), "rabbit_hide"),
    (("ink sac", "ink", "túi mực"), "ink_sac"),
    (("book", "books", "sách"), "book"),
    (("glass bottle", "chai thủy tinh"), "glass_bottle"),
    (("nether wart", "bướu nether"), "nether_wart"),
    (("clay ball", "clay", "đất sét"), "clay_ball"),
    (("quartz", "thạch anh"), "quartz"),
    (("cod", "cá tuyết"), "cod"),
    (("salmon", "cá hồi"), "salmon"),
    (("chicken", "thịt gà"), "chicken"),
    (("porkchop", "pork", "thịt heo", "thịt lợn"), "porkchop"),
    (("beef", "thịt bò"), "beef"),
    (("mutton", "thịt cừu"), "mutton"),
    (("rabbit", "thịt thỏ"), "rabbit"),
)
# Without accents these read as other words ("to", "than", "da"), so they count only in accented text.
_ACCENTS_NEEDED = frozenset({"tơ", "chỉ", "bí", "da", "than", "que", "mía", "dưa"})
_CROPS = ("wheat", "carrot", "potato", "beetroot", "pumpkin", "melon", "sugar_cane", "sweet_berries", "nether_wart")
_MEATS = ("chicken", "porkchop", "beef", "mutton", "rabbit")
_FISH = ("cod", "salmon")
# People name a kind of goods more often than each of them: "sell all crops", "bán hết nông sản"
_GROUPS: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    (("crop", "crops", "harvest", "harvests", "produce", "farm goods", "farm stuff", "farm products", "farm produce", "nông sản", "hoa màu",
      "mùa màng", "cây trồng", "đồ nông trại"), _CROPS),
    (("vegetable", "vegetables", "veggies", "rau củ quả", "rau củ", "rau"), ("carrot", "potato", "beetroot", "pumpkin")),
    (("fruit", "fruits", "trái cây", "hoa quả"), ("melon", "sweet_berries")),
    (("meat", "meats", "thịt"), _MEATS),
    (("fish", "fishes", "cá"), _FISH),
    (("food", "foods", "đồ ăn", "thức ăn", "thực phẩm"), (*_MEATS, *_FISH, "carrot", "potato", "beetroot", "melon", "sweet_berries")),
    (("ore", "ores", "mineral", "minerals", "khoáng sản", "quặng"), ("coal", "iron_ingot", "gold_ingot", "diamond", "quartz")),
    (("metal", "metals", "ingot", "ingots", "kim loại"), ("iron_ingot", "gold_ingot")),
    (("mob drop", "mob drops", "mob loot", "monster drops", "monster loot", "đồ rơi từ quái", "đồ quái", "đồ rơi"),
     ("rotten_flesh", "string", "feather", "leather", "rabbit_hide", "ink_sac")),
)
ALL_GOODS = tuple(f"minecraft:{iid}" for _, iid in _SELLABLE)
_GOODS_NAMES = sorted(
    [(n, (iid,), False) for ns, iid in _SELLABLE for n in ns] + [(n, iids, True) for ns, iids in _GROUPS for n in ns], key=lambda x: -len(x[0])
)
_ONE_WORD_NAMES = {n: (iids, group) for n, iids, group in _GOODS_NAMES if n.isascii() and " " not in n and len(n) >= 5}
# "sell everything", "bán hết đồ trong rương đi": these words and nothing that he would not know
_EVERY = re.compile(r"\b(?:everything|anything|all|whatever|stuff|things|goods|rest|others|het|tat ca|toan bo|moi thu|nhung gi|do|hang)\b")
_ABOUT_ALL = re.compile(
    r"\b(?:everything|anything|all|whatever|what|stuff|things|goods|rest|others|sell|con|khac|please|now|ok|okay|yes|my|your|the|of|it|them|in|from|chest|box|that|this|villagers?|"
    r"buys?|you|i|we|can|have|want|to|for|emeralds?|away|out|off|just|go|ahead|and|keep|leave|spare|at|least|\d+|stacks?|"
    r"ban|het|tat|ca|moi|thu|toan|bo|do|hang|trong|o|ruong|di|nhe|nha|giup|cho|toi|ta|minh|luon|sach|nhung|gi|dan|lang|mua|co the|cac|hay|so|nay|kho|"
    r"lay|giu|lai|chua|chong|duoc|roi)\b"
)
_EXCEPT = re.compile(
    r"(?<!\w)(?:except(?: for)?|excluding|(?<=anything )but|(?<=everything )but|(?<=all )but|but (?:not|don'?t sell|do not sell|never)|but keep|and keep|other than|apart from|aside from|besides|without|"
    r"ngoại trừ|ngoai tru|trừ(?: ra)?|tru|nhưng (?:không|đừng|giữ|chừa)(?: bán| lại)?|mà (?:không|đừng)(?: bán)?|, ?(?:đừng|không) bán|"
    r"(?:giữ|chừa|để) lại)(?!\w)"
)
_KEEP_FIRST = re.compile(  # "keep the diamonds and sell the rest", "đừng bán vàng, bán hết còn lại"
    r"^(?:(?:please|ok|okay|hãy)\s+)*(?:keep|don'?t sell|do not sell|never sell|(?:giữ|chừa|để)(?: lại)?|đừng bán|không bán)\s+(?!\d)(.+?)[\s,;.]*"
    r"(?:\b(?:and|but|then|rồi|nhưng|còn|thì|và)\s+)?((?:sell|bán)(?!\w).*)$"
)
_ONLY = re.compile(r"(?<!\w)(?:only|nothing but|nothing except|chỉ (?=bán)|chi (?=ban))(?!\w)|(?<!\w)chỉ(?= (?:được )?bán)")
_NO_SELL = re.compile(
    r"\bdon t you (?:dare )?sell\b|"
    r"\b(?:don t|dont|do not|stop|no longer|never|dung|khong|thoi|ngung|ngung lai|cam)\s+(?:cho\s+|phep\s+|co\s+|duoc\s+)*(?:sell|selling|ban)\b"
)


@dataclass(frozen=True)
class SellOrder:
    items: tuple[str, ...]  # minecraft:... ids, empty when no known item was named
    revoke: bool
    reserve: int
    every: bool = False  # everything there is, without `kept`
    only: bool = False  # these and nothing else
    kept: tuple[str, ...] = ()
    grouped: bool = False  # a kind of goods was named, not each of them


def _goods_in(text: str) -> tuple[list[str], bool, str]:
    """The goods named here, whether by their kind, and the words that are left."""
    rest = text.lower()
    accented = _strip_vi(rest) != rest
    items: list[str] = []
    grouped = False
    # Longest name first; a matched name is taken out so "thịt thỏ" is not also "da"/"thỏ" of another item.
    for name, iids, group in _GOODS_NAMES:
        if (accented or name not in _ACCENTS_NEEDED) and mentions(rest, name):
            items += [f"minecraft:{i}" for i in iids if f"minecraft:{i}" not in items]
            grouped |= group
            rest = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", " , ", rest)
            rest = rest if _strip_vi(name) == name else re.sub(rf"(?<!\w){re.escape(_strip_vi(name))}(?!\w)", " , ", rest)
    for iid in re.findall(r"minecraft:[a-z0-9_]+", rest):
        if iid not in items:
            items.append(iid)
    for word in re.findall(r"[a-z]{5,}", re.sub(r"minecraft:\S+", " ", rest)):  # "carots", "potatos"
        if near := get_close_matches(word, _ONE_WORD_NAMES, 1, 0.88):
            iids, group = _ONE_WORD_NAMES[near[0]]
            items += [f"minecraft:{i}" for i in iids if f"minecraft:{i}" not in items]
            grouped |= group
            rest = rest.replace(word, " , ")
    return items, grouped, rest


def parse_sell_order(message: str) -> SellOrder:
    text = strip_tags(message)
    plain = _clean(text)
    revoke = bool(_NO_SELL.search(plain))
    text = re.sub(r"\bnothing (?:except|but)\b", "only", text, flags=re.IGNORECASE)
    head, kept = text, []
    if first := _KEEP_FIRST.match(text.lower()):
        text, revoke = first[2], False
        head, kept = text, _goods_in(first[1])[0]
    for cut in _EXCEPT.finditer(text.lower()):  # "everything except diamonds", but "and keep 64" is a number to keep
        tail = text[cut.end():]
        if re.search(r"\b(?:sell|selling|ban)\b", _clean(text[:cut.start()])) and not re.match(r"\s*(?:lại\s+)?(?:\d|(?:a|one|at least|một|ít nhất)\b)", tail.lower()):
            head, kept = text[:cut.start()], [*kept, *_goods_in(tail)[0]]
            break
    only = bool(_ONLY.search(head.lower()))
    items, grouped, rest = _goods_in(_ONLY.sub(" ", head.lower()))
    if revoke and kept:  # "sell nothing except wheat"
        return SellOrder(tuple(kept), False, 0, only=True)
    every = not items and not revoke and bool(_EVERY.search(_clean(rest))) and not _ABOUT_ALL.sub("", _clean(rest)).strip()
    if every:
        items = list(ALL_GOODS)
    items = [i for i in items if i not in kept]
    reserve = 0
    m = re.search(
        r"\b(?:chua|giu|de lai|keep|reserve|leave|spare)\s+(?:lai\s+|at least\s+|it nhat\s+)?(\d{1,5}|a|one|mot)\s*(stacks?|chong)?\b", plain
    )
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else 1
        reserve = n * 64 if m.group(2) else n
    return SellOrder(tuple(items), revoke, min(reserve, 100_000), every, only and bool(items), tuple(kept), grouped)


@dataclass(frozen=True)
class TunnelPart:
    kind: str  # horizontal | stairs_down | stairs_up
    direction: str  # north | south | east | west | "" when not said
    length: int  # 0 when not said
    profile: str  # 1x2 | 2x3 | 3x3 | ""
    target_y: int | None


_DIRECTIONS = (("north", ("north", "bắc")), ("south", ("south", "nam")), ("east", ("east", "đông")), ("west", ("west", "tây")))


def parse_tunnel_plan(message: str) -> list[TunnelPart]:
    """Every stretch the player described, in order: stairs to a depth, then a tunnel, and so on."""
    parts: list[TunnelPart] = []
    splitter = r"\s*(?:[,;]|\band then\b|\bthen\b|\brồi\b|\broi\b|\bsau đó\b|\bsau do\b|\btiếp theo\b|\btiep theo\b)\s*"
    for clause in re.split(splitter, strip_tags(message).lower()):
        if not clause:
            continue
        m_prof = re.search(r"\b([123])\s*[x×]\s*([23])\b", clause)
        profile = f"{m_prof.group(1)}x{m_prof.group(2)}" if m_prof else ""
        profile = profile if profile in {"1x2", "2x3", "3x3"} else ""
        rest = clause.replace(m_prof.group(0), " ") if m_prof else clause
        m_y = re.search(r"\by\s*[=:]?\s*(-?\d{1,3})\b", rest)
        target_y = int(m_y.group(1)) if m_y else None
        rest = rest.replace(m_y.group(0), " ") if m_y else rest
        m_len = re.search(r"(?<![\w-])(\d{1,5})\b", rest)
        length = int(m_len.group(1)) if m_len else 0
        direction = next((d for d, words in _DIRECTIONS if mentions(rest, *words)), "")
        up = mentions(rest, "up", "upward", "lên")
        stairs = mentions(rest, "stair", "stairs", "staircase", "cầu thang", "bậc thang")
        down = mentions(rest, "down", "downward", "deeper", "shaft", "xuống", "sâu hơn", "sâu xuống") or (stairs and not up) or target_y is not None
        level = mentions(rest, "tunnel", "corridor", "horizontal", "hầm", "ngang", "đường", "dig", "digging", "đào", "đổi hướng")
        if not (up or down or level):
            if parts and (profile or direction or length):  # "..., 2x3, hướng bắc" describes the stretch before it
                p = parts[-1]
                parts[-1] = TunnelPart(p.kind, direction or p.direction, length or p.length, profile or p.profile, p.target_y)
            continue
        kind = "stairs_up" if up and not down else "stairs_down" if down else "horizontal"
        parts.append(TunnelPart(kind, direction, length, profile, target_y))
    # "new tunnel, dig north 40 blocks": the first words only say that it is another one
    first = parts[0] if len(parts) > 1 else None
    return parts[1:] if first and wants_new_tunnel(message) and not (first.length or first.direction or first.target_y) else parts


def wants_new_tunnel(message: str) -> bool:
    return mentions(message, "new tunnel", "another tunnel", "from here", "start here", "right here", "hầm mới", "hầm khác", "ở đây", "từ đây", "tại đây")


_FEED = re.compile(
    r"\b(?:feed|breed) (?:(?:my|the|our|all|some|those|these) )*(?:animals?|cows?|chickens?|pigs?|sheep|rabbits?|horses?|goats?|herd|cattle)\b"
    r"|\bcho (?:(?:con|may|dan|lu|cac) )*(?:bo|ga|heo|lon|cuu|tho|ngua|de|gia suc|vat nuoi) an\b"
)
_NEGATED = re.compile(r"(?<!\w)(?:don'?t|do not|stop|never|no more|đừng|không|ngừng|dừng|thôi|khong|ngung|dung cho|dung dao|dung lay)(?!\w)")


# "sort everything", "thu hoạch hết đi": his daily work, so he goes on with it
_DAILY_WORK = re.compile(
    r"(?:(?:please|ok|okay|now|go|and|hay|start|can you|could you)\s+)*(?:sort|sorting|tidy|organi[sz]e|clean|arrange|harvest|harvesting|reap|don|don dep|sap xep|phan loai|thu hoach|gat)"
    r"(?:\s+(?:up|out|all|everything|it|my|the|our|of|storage|storehouse|warehouse|stuff|things|items|goods|chests?|crops?|fields?|wheat|now|please|"
    r"kho|do|dac|lai|het|tat|ca|ruong|hom|nong|san|lua|di|nhe|nha|giup|toi|ta|minh|cho|moi|thu))+"
)
_ORE_DEPTH = (("diamond", "diamonds", "kim cương"), -58), (("redstone", "đá đỏ"), -58), (("gold", "vàng"), -16), (("lapis",), 0), (("iron", "sắt"), 16), (("copper", "đồng"), 48)
_WANTS_ORE = re.compile(r"\b(?:dig|mine|find|search|tunnel|stairs?|staircase|dao|tim(?! thay)|kiem)\b")


def ore_depth(message: str) -> int | None:
    """ "dig for diamonds", "đào sắt": the height where there is most of it; None when no ore is wanted."""
    text = strip_tags(message)
    if is_doubtful(text) or not _WANTS_ORE.search(_clean(text)):
        return None
    return next((y for words, y in _ORE_DEPTH if mentions(text, *words)), None)


_OWN_WAY = re.compile(r"^(?:(?:ok|so|well|now|sorry) )*(?:i|we|toi|tao|tui)\b(?!.*\b(?:you|your|ban|bac|ong|anh|co|em|chi|nguoi|contract)\b)")


def detect_worker_chat_intent(message: str) -> str:
    raw_low = (message or "").lower()
    message = strip_tags(message)
    plain = _clean(message)
    if not plain:
        return "chat"
    if is_consent(message):
        return "confirm_yes"
    if is_refusal(message):
        return "confirm_no"
    if parse_forget_order(message):
        return "forget_place"
    if chest_question(message):
        return "list_places"  # whatever goods, wages or places it names
    if plain in {"chest", "chests", "ruong", "your chest", "your chests"}:
        return "list_places"
    if _DAILY_WORK.fullmatch(plain) and not mentions(message, "đừng", "don't") and not plain.startswith("sap xep lai kho"):
        return "resume"
    if parse_list_places(message) is not None:
        return "list_places"
    if re.search(
        r"\bwhere (?:are|r) (?:you|u)\b|\b(?:do you|you) need (?:anything|something|any help|help)\b|\bwhat do you need\b|\bxong chua\b|\b(?:lua|ruong|ham|kho|hang|viec) (?:\w+ )?sao roi\b|^(?:\w+ )?(?:co )?can (?:them )?gi (?:khong|nua|a)$|\bwhat are you (?:doing|working on|up to)\b"
        r"|\bhow (?:is|s|goes) (?:the |your |my )?(?:work|job|tunnel|digging|farm|harvest|field|sorting|trip|selling)\b"
        r"|\bhow long (?:until|till|will|is left|left|more)\b"
        r"|\bwhy (?:did you stop|have you stopped|are you (?:not|just|still|standing|idle|waiting|doing nothing)|aren t you|don t you work)\b"
        r"|\bsao (?:\w+ )?(?:dung (?:roi|lai|im|yen)|khong lam|chua lam|nghi (?:roi|the))\b", plain
    ) or mentions(
        message, "tới đâu rồi", "đến đâu rồi", "làm tới đâu", "làm đến đâu", "đang ở đâu", "đang làm gì", "ở đâu rồi", "ở đâu vậy",
        "ở đâu đấy", "khi nào xong", "bao giờ xong", "bao lâu nữa",
    ):
        return "status"
    if not re.search(r"\b(?:gia|cost|price)\b", plain) and re.search(
        r"\bhow (?:much|many)\b.*\bdid you\b|\bhow (?:much|many)\b.*\b(?:left|remains?|remaining|earn|earned|made|dug|sorted|harvested|so far)\b|\bhow far\b(?! is the (?:nearest|closest|next))"
        r"|\bcon (?:lai )?bao nhieu\b|\b(?:duoc|xong) bao nhieu\b|\bbao nhieu\b.*\broi\b", plain
    ):
        return "status"
    if re.search(r"\bgia (?:sao|ca|tien|bao nhieu)\b|\btinh tien (?:sao|the nao|ra sao)\b|\bluong (?:\w+ )?(?:the nao|bao nhieu|sao)\b|\bper emerald\b|\b(?:1|one|mot) emerald\b.*\bbao nhieu\b|\bemerald (?:\w+ ){1,3}may\b|\bbao nhieu (?:mot |1 )?(?:ngay|gio|tieng)\b|\b(?:het|mat|ton) bao nhieu\b(?!.*\b(?:roi|da)\b)|\bper (?:crop|block|stack|hour|day)\b"
                 r"|\b(?:how much (?:do|does|is|are|would|for|to)|prices?|costs?|rates?|gia bao nhieu|gia ca|gia the nao|ton bao nhieu|bao nhieu tien|bao nhieu emerald)\b", plain):
        return "ask_price"
    role = parse_chest_role(message)
    if role and not re.search(r"\b(?:don t|dont|do not|not|never|isn t)\b", plain) and not mentions(message, "đừng", "không", "chưa"):
        return "mark_drop_chest" if role == "drop" else "use_chest"
    if re.fullmatch(r"(?:please )?(?:stop|ngung|dung) (?:selling|ban)(?: (?:now|please|everything|anything|di|nua|lai|hang))*", plain):
        return "pause"
    if _NO_SELL.search(plain):
        return "revoke_sell"
    if re.search(r"\bban\b", plain) and re.search(r"(?<!\w)bán(?!\w)|(?<!\w)ban(?!\w)", raw_low) and parse_sell_order(message).items:
        return "allow_sell"
    # Preserve Vietnamese diacritic negation (`đừng` vs `dùng` both fold to `dung` in ASCII)
    if ("bone meal" in plain or "bonemeal" in plain or "bón phân" in raw_low or "bột xương" in raw_low) and any(
        neg in raw_low for neg in ("đừng", "không", "ngừng", "tắt", "thôi", "bỏ", "don't", "do not", "stop")
    ):
        return "bonemeal_off"
    if ("cho thú ăn" in raw_low or "cho ăn thú" in raw_low or "nuôi thú" in raw_low) and any(
        neg in raw_low for neg in ("đừng", "không", "ngừng", "tắt", "thôi", "bỏ")
    ):
        return "feeding_off"
    if ("đào quặng" in raw_low or "mine ore" in plain) and any(
        neg in raw_low for neg in ("đừng", "không", "ngừng", "tắt", "thôi", "bỏ", "don't", "do not", "stop")
    ):
        return "mine_ores_off"
    if plain in {"go", "go go", "go go go", "di di"} or re.search(r"đừng (?:dừng|ngừng|nghỉ)|\b(?:don't|do not) stop(?: now)?(?:$|[,.!])", raw_low.strip(" .!")):
        return "resume"
    if is_stop_order(message):
        return "pause"
    if _FEED.search(plain):
        return "feeding_off" if _NEGATED.search(raw_low) else "feeding_on"
    if re.fullmatch(rf"(?:please )?fire (?:him|her|{_NAMES})", plain):
        return "stop"
    if re.search(r"\b(?:keep digging|dig on|dao tiep)\b", plain) and not any(p.length or p.direction for p in parse_tunnel_plan(message)):
        return "resume"
    if re.search(r"^(?:please )?(?:put|store|keep) .+ here$|^(?:cất|để) .+ (?:đây)$", plain if raw_low.isascii() else re.sub(r"@\w+\s*", "", raw_low).strip(" .!")) and parse_chest_label(message):
        return "label_chest"
    if re.search(r"^this is (?:the|a|my|our) .+ (?:chest|box|barrel)$|^day la (?:cai )?(?:ruong|thung) .", plain):
        return "label_chest"
    short = re.sub(r"\b(?:(?:the|all|my|our|any|every|those|these|of) )+(?=ores?\b)", "", plain)  # "mine all the ores"
    for intent, phrases in _INTENT_RULES:
        for ph in phrases:
            if intent in {"pause", "stop", "resume"} and _OWN_WAY.match(plain):
                continue  # "I want to go home" is about himself
            if re.search(rf"(?<![a-z0-9]){re.escape(ph)}(?![a-z0-9])", plain) or (
                intent.startswith("mine_ores") and re.search(rf"\b{re.escape(ph)}\b", short)
            ):
                return "mine_ores_off" if intent == "mine_ores_on" and _NEGATED.search(raw_low) else intent
    return "chat"


def needs_worker_confirmation(intent: str) -> bool:
    return intent in _CONFIRM_REQUIRED_INTENTS


def build_worker_llm_context(ctx: WorkerChatContext) -> str:
    parts = [
        f"Worker: {ctx.display_name} ({ctx.worker_type})",
        f"Units completed: {ctx.units_done}",
        f"Wages paid: {ctx.wages_paid} Emeralds",
        f"Balance remaining: {ctx.balance_remaining} Emeralds",
    ]
    if ctx.last_stop_reason:
        parts.append(f"Last stop reason: {ctx.last_stop_reason}")
    if ctx.queue_pos > 0:
        parts.append(f"Queue position: {ctx.queue_pos} (~{ctx.eta_min}m ETA)")
    return "\n".join(parts)


class WorkerProactiveLimiter:
    """Limits grounded template proactive lines to <= 1 / 5m / NPC, within 16m, out of combat."""

    def __init__(self, cooldown_sec: float = 300.0, max_dist: float = 16.0) -> None:
        self.cooldown_sec = cooldown_sec
        self.max_dist = max_dist
        self._last_sent: dict[tuple[str, str], float] = {}

    def ready(self, worker_id: str, player: str, now: float) -> bool:
        return now - self._last_sent.get((worker_id.lower(), player.lower()), -1e12) >= self.cooldown_sec

    def note(self, worker_id: str, player: str, now: float) -> None:
        """It just said something, for whatever reason: the pause counts from here."""
        self._last_sent[(worker_id.lower(), player.lower())] = now

    def can_speak(self, worker_id: str, player: str, *, dist: float, in_combat: bool, now: float) -> bool:
        if in_combat or dist > self.max_dist or not self.ready(worker_id, player, now):
            return False
        self.note(worker_id, player, now)
        return True

    def format_template(self, char_cfg: dict[str, Any], units: int) -> str:
        pool = char_cfg.get("proactive") or []
        if not pool:
            return ""
        return str(pool[0]).format(units=max(0, int(units)))


def parse_companion_tier(message: str) -> str:
    plain = _clean(message)
    if any(k in plain for k in ("tan binh", "recruit")):
        return "recruit"
    if any(k in plain for k in ("tinh nhue", "elite")):
        return "elite"
    return "veteran"


# "let's go home", "mình về nhà đi": both of us; "nghỉ được rồi, đánh tiếp": the rest is over
_GOES_TOGETHER = re.compile(
    r"\b(?:let s|let us|we|we ll|we should) (?:all |now )?(?:go|head|get) (?:back )?home\b|\b(?:minh|chung ta|chung minh|bon minh|tui minh|cung|cung nhau) ve\b"
    r"|\b(?:danh|di|dao|lam) tiep\b|\bstay with me\b"
)


def parse_companion_order(message: str) -> str:
    """ "follow" or "dismiss" when the message clearly orders it, for a companion too far away to talk to."""
    if is_doubtful(message):
        return ""
    together = _GOES_TOGETHER.search(_clean(strip_tags(message)))
    if not together and mentions(message, "dismiss", "dismissed", "go home", "end contract", "end the contract", "you're fired", "you are fired", "sa thải", "nghỉ đi", "nghỉ việc", "nghỉ được rồi", "về đi", "về nhà đi", "giải tán",
                "hủy hợp đồng", "tạm biệt"):
        return "dismiss"
    return "follow" if mentions(message, "follow", "come", "come with me", "stay with me", "go with me", "walk with me", "stay close", "stick with me", "protect me", "defend me", "cover me", "bảo vệ tôi", "bảo vệ ta", "bảo vệ mình", "đi theo", "theo tôi", "theo ta", "theo mình", "theo sát", "lại đây", "qua đây") else ""


def ends_companion_contract(message: str) -> bool:
    """Words that can only mean the contract, not a rest or some other thing to cancel."""
    return not is_doubtful(message) and (
        mentions(message, "you are dismissed", "sa thải", "đuổi việc") or
        _clean(strip_tags(message)) in {"cancel", "huy", "huy di", "cho nghi"}
        or mentions(message, "dismiss", "dismissed", "refund", "end contract", "end the contract", "end our contract",
                    "cancel contract", "cancel the contract", "cancel our contract", "giải tán", "hủy hợp đồng", "huỷ hợp đồng",
                    "kết thúc hợp đồng", "cho nghỉ việc", "nghỉ việc")
    )


def parse_companion_renewal_turns(message: str) -> int | None:
    if is_doubtful(message):
        return None
    plain = _clean(strip_tags(message))
    m_hr = re.search(r"(?:gia han|extend|renew)\s+(\d+)\s*(?:tieng|gio|hours?|hrs?|h)\b", plain)
    if m_hr:
        return max(1, int(m_hr.group(1)) * 3)
    m_turn = re.search(r"(?:gia han|extend|renew)\s+(\d+)\s*(?:luot|turns?)?\b", plain)
    if m_turn:
        return max(1, int(m_turn.group(1)))
    m_stay = re.search(r"\bo (?:them|lai them) (\d+) (?:luot|turns?)\b", plain)
    if m_stay:
        return max(1, int(m_stay.group(1)))
    # "@sera renew" alone: one turn
    return 1 if re.fullmatch(r"(?:please )?(?:gia han|extend|renew)(?: (?:the |your |my )?contract| hop dong)?(?: please| nhe| di)?", plain) else None


_STATUS_WORDS = ("status", "how are you", "how long left", "how much longer", "how much time", "time left", "how is your health",
                 "trạng thái", "tình hình", "còn bao lâu", "bao lâu nữa", "hết hạn", "sao rồi", "khỏe không", "ổn không")
_STATUS_TOPICS = ("balance", "paid", "extend", "renew", "số dư", "gia hạn", "do you cost", "price", "bao nhiêu tiền", "giá bao nhiêu")
# These count only when the question is about the companion: "where can I find golden apples?" is small talk
_STATUS_OWN = ("health", "hurt", "wounded", "apple", "apples", "potion", "potions", "level", "experience",
               "máu", "táo", "bình thuốc", "thuốc", "cấp", "kinh nghiệm", "bị thương")
_ABOUT_YOU = ("you", "your", "left", "còn", "cô", "anh", "em", "bạn", "ngươi", "mấy")


def asks_companion_status(message: str) -> bool:
    """ "@sera status", "how long left?", "máu còn nhiều không": a question about the companion itself."""
    text = strip_tags(message)
    about_itself = mentions(text, *_STATUS_TOPICS) or (mentions(text, *_STATUS_OWN) and mentions(text, *_ABOUT_YOU))
    return mentions(text, *_STATUS_WORDS) or (is_asking(text) and about_itself) or bool(
        re.search(r"\bhow long (?:do|are|will|can|have) (?:you|i|we) (?:still )?(?:have|got|stay|left|paid)", _clean(text))
    )


def migrate_legacy_builders_dict(
    legacy: Any,
    existing_v2: Any,
    already_migrated: bool,
) -> tuple[dict[str, dict[str, Any]], list[str], bool]:
    """One-time pure migration from legacy 30m `active_builders` KV to indefinite `bram_v2_contracts`."""
    merged: dict[str, dict[str, Any]] = {}
    if isinstance(existing_v2, dict):
        for k, v in existing_v2.items():
            if isinstance(v, dict):
                merged[str(k).lower()] = dict(v)
    if already_migrated or not isinstance(legacy, dict) or not legacy:
        return merged, [], already_migrated
    newly_migrated: list[str] = []
    for k, v in legacy.items():
        if not isinstance(v, dict):
            continue
        pk = str(k).lower()
        if pk in merged:
            continue
        owner = str(v.get("owner") or k).strip()
        tier = str(v.get("tier") or "journeyman").strip().lower()
        mc_name = str(v.get("mc_name") or "Bram").strip()
        merged[pk] = {
            "owner": owner,
            "tier": tier,
            "mc_name": mc_name,
            "v2": True,
            "contract_id": f"bram-{pk}",
        }
        newly_migrated.append(pk)
    return merged, newly_migrated, True
