"""Aldric's Quest Ledger helpers: bilingual quest intents, guides, and formatting (HT.6)."""

from __future__ import annotations

import math
import re
import unicodedata
from pathlib import Path
from typing import Any

import yaml

from .memory_store import normalize_fts_text as _strip_vi

# Known quest-giver NPC aliases for natural-language target extraction
_QUEST_NPC_ALIASES: dict[str, tuple[str, ...]] = {
    "cedric": ("cedric",),
    "freya": ("freya",),
    "orin": ("orin",),
    "lyra": ("lyra",),
    "aldric": ("aldric",),
    "barnaby": ("barnaby",),
    "eldrin": ("eldrin",),
    "thorne": ("thorne",),
    "vesper": ("vesper",),
    "xylar": ("xylar",),
    "valen": ("valen",),
    "god_aetherion": ("aetherion", "seraph", "god"),
}

_CONFIRM_EXACT: frozenset[str] = frozenset({
    "yes", "yeah", "yep", "confirm", "ok", "okay", "sure",
    "yes please", "oke", "okie",
    "u", "uh", "co", "dong y", "xac nhan", "chot", "bo di", "duoc", "vang", "da", "da vang",
    "u bo di", "uh bo di", "vang bo di", "dong y bo",
})

_DENY_EXACT: frozenset[str] = frozenset({
    "no", "nope", "cancel", "keep", "stop",
    "khong", "thoi", "huy", "giu lai", "dung",
})

_NPC = "|".join(a for aliases in _QUEST_NPC_ALIASES.values() for a in aliases)
_EN_QUEST = r"(?:quests?|tasks?|errands?|decrees?)"

# Words that name a quest. Without one of these (or a quest item), how/where/reward questions are ordinary chat.
_QUEST_NOUN_RE = re.compile(rf"\b(?:{_EN_QUEST}|ledger|nhiem vu|sac lenh|viec (?:nay|do|cua))\b")

_KEEP_RE = re.compile(
    r"\b(?:not|never|don't|dont|won't|wont|can't|cannot|didn't)(?: [\w']+){0,3} (?:abandon|drop|cancel|quit|skip|give up)\b"
    r"|\b(?:dung|khong|chua|chang)(?: (?:co|bao gio|muon|duoc|he|tu))* (?:bo|huy)\b"
)

_ABANDON_RES: tuple[re.Pattern[str], ...] = (
    re.compile(rf"\b(?:abandon|drop(?! off)|cancel|quit|skip|give up|never mind|nevermind|forget)\b(?: [\w']+){{0,3}}? {_EN_QUEST}\b"),
    re.compile(
        rf"\b(?:don't|dont|do not|no longer) want (?!another|any|an?\b|more|new|to (?:fail|lose|miss))(?:[\w']+ ){{0,4}}?{_EN_QUEST}\b"
    ),
    re.compile(r"\b(?:bo|huy)(?: (?:qua|het|cai|luon|cac))* (?:nhiem vu|sac lenh|viec (?:nay|do|cua))\b"),
    re.compile(r"\bkhong (?:muon )?(?:lam|theo) (?:cai )?(?:nhiem vu|sac lenh|viec nay)\b"),
    re.compile(rf"\b(?:drop|abandon|cancel|quit|bo|huy) (?:nhiem vu |viec |cua |my )*(?:{_NPC})\b"),
)

_GUIDE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(how|where)\s+(do\s+i|to|can\s+i)\s+(get|find|farm|mine|gather|obtain|craft|complete|finish|do)\b"),
    re.compile(r"\b(guide|tip|tips|hint)\s+(for|on|about)\b"),
    re.compile(r"\b(kiem|tim|lay|thu\s+thap|dao)\b.{0,28}\b(o\s+dau|nhu\s+the\s+nao|the\s+nao|sao)\b"),
    re.compile(r"\b(?:lam\s+sao|lam\s+the\s+nao)\s+(?:de\s+)?(?:kiem|tim|lay|farm|dao|thu\s+thap|che\s+tao|hoan\s+thanh|lam\s+nhiem\s+vu|xong)\b"),
    re.compile(r"\blam\s+(?:nhiem\s+vu|sac\s+lenh|viec)\b.{0,12}\b(?:the\s+nao|ra\s+sao|kieu\s+gi)\b"),
    re.compile(r"\b(cach\s+kiem|cach\s+tim|cach\s+farm|cach\s+dao|cach\s+lam|huong\s+dan)\b"),
)

_WHERE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"\bwhere(?:'s| is| are)\s+(?:{_NPC}|my\s+npc|the\s+npc)\b"),
    re.compile(rf"\bwhere\s+(?:do\s+i|can\s+i|to)\s+(?:find|meet|see)\s+(?:{_NPC})\b"),
    re.compile(r"\bwhere\s+(do\s+i|to|can\s+i|should\s+i)\s+(turn\s+in|hand\s+in|deliver|return|report)\b"),
    re.compile(r"\b(tra|nop|giao)\b.{0,24}\b(o\s+dau)\b"),
    re.compile(rf"\b(?:{_NPC})\b.{{0,12}}\bo\s+dau\b"),
)

_LIST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"\bwhat\s+(?:are|is|was|were)\s+(?:my|the)\s+(?:active\s+|current\s+)?{_EN_QUEST}\b"),
    re.compile(rf"\b(?:what|which)\s+(?:active\s+|current\s+)?{_EN_QUEST}\s+(?:do|am|have)\s+i\b"),
    re.compile(rf"\bdo\s+i\s+have\s+(?:any\s+|an?\s+)?(?:active\s+)?{_EN_QUEST}\b"),
    re.compile(r"\b(show|list|view|check|see)\s+(me\s+)?(my\s+)?(active\s+|current\s+)?(quests?|tasks?|ledger)\b"),
    re.compile(r"\b(active\s+quests?|quest\s+(?:list|progress|ledger|status|log))\b"),
    re.compile(r"\b(?:dang\s+(?:co|lam|giu|nhan)|(?:toi|ta|minh|tao|em|tui)\s+(?:con\s+)?co)\s+(?:nhung\s+)?(?:nhiem\s+vu|viec)\s+(?:gi|nao)\b"),
    re.compile(r"\bnhiem\s+vu\s+(cua\s+(?:toi|ta|minh|tao|em|tui)|dang\s+lam|hien\s+tai|con\s+lai)\b"),
    re.compile(r"\btien\s+do\s+nhiem\s+vu\b"),
    re.compile(r"\b(xem\s+so|so\s+nhiem\s+vu|aldric'?s?\s+ledger)\b"),
)

# Too vague on their own: they count only next to a quest word, or while the player holds a quest.
_BARE_LIST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bhow\s+many\b.{0,24}\b(left|remaining|missing|more)\b"),
    re.compile(r"\bwhat(?:'s| is)\s+(?:the\s+|my\s+)?reward\b"),
    re.compile(r"\bthieu\s+bao\s+nhieu\b"),
    re.compile(r"\b(thuong\s+gi|phan\s+thuong)\b"),
)

# While he holds a task, "it" is that task.
_ABOUT_MY_TASK: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("quest_info_guide", re.compile(r"\b(?:how|where) (?:do|can|should) i (?:do|get|find|make|finish) (?:it|that|them|this|those)\b|^lam (?:sao|the nao|kieu gi)$|\b(?:kiem|tim|lay) (?:no|cai do|may cai do) o dau\b")),
    ("quest_info_list", re.compile(r"\bis there (?:a|any) reward\b|\bhow much (?:will|do|would) you pay\b|\bhow (?:long|much time) do i have\b|\bwhat do i get for (?:it|that|this)\b|\b(?:duoc|tra) bao nhieu(?: tien| emerald)?$")),
)

_ASKS_FOR_QUEST = re.compile(
    rf"\b(?:give|get|have|got|want|need|take|offer|find|looking for|any|another|new|more|accept|start)\b(?: [\w']+){{0,4}}? (?:{_EN_QUEST}|missions?|work|jobs?|chores?)\b"
    rf"|\b(?:{_EN_QUEST}|missions?|work|jobs?|chores?)(?: (?:here|today|please|available))* for me\b"
    rf"|^(?:an? |the |more |new )?(?:{_EN_QUEST}|missions?|work|jobs?)(?: please| today)?$"
    r"|\b(?:cho|xin|nhan|co|muon|can|tim|giao|kiem|them)\b(?: \w+){0,4}? (?:nhiem vu|viec(?: gi| lam)?|cong viec)\b|^nhiem vu(?: (?:gi|moi|nao|di|hom nay))*(?: khong)?$|^(?:viec|nhiem vu) gi\b"
)
_NO_QUEST_WISH = re.compile(
    r"\bhow (?:do|does|did|to)\b|\b(?:what|which) (?:is|are|s) (?:your|a|an|the|my)\b|\b(?:good|great|nice|fine|hard|well) (?:job|work|task)\b|\bi (?:have|had|got) (?:a |my |to |some )?(?:job|work|task|quest|errand)\b"
    r"|\b(?:tell|know|talk)(?: \w+){0,3} about\b|\b(?:don't|dont|do not|no|not|never|already|without)\b(?! (?:you )?have)|\b(?:my|your|this|that|the) (?:quest|task|errand|work|job)\b"
    r"|\b(?:khong|dung|chua) (?:muon|can|nhan|co viec)\b|\bco viec (?:phai|roi|ban)\b|\b(?:toi|minh|em) (?:dang |phai )?co viec\b"
)


def asks_for_quest(raw_message: str) -> bool:
    """ "do you have a task?", "cho tôi nhiệm vụ"; not "what is your job?", "nice work" or "how do quests work?"."""
    plain = _clean_plain(re.sub(r"@\w+", " ", raw_message or ""))
    return bool(_ASKS_FOR_QUEST.search(plain)) and not _NO_QUEST_WISH.search(plain)


_TURN_IN_RE = re.compile(
    r"^(?:i'm |i am |it's |it is )?done$|\b(?:here (?:is|are)|here you (?:are|go)|here's|cua (?:ban|co|ong|chi|anh) day|brought|finished|completed|all done|done with"
    rf"|{_EN_QUEST} (?:is )?(?:done|complete)|(?:turn|hand)(?:ing)? (?:it |them |this )?in"
    r"|xong|hoan thanh|(?:mang|dem) (?:toi|den|du)|(?:nop|tra|giao) (?:nhiem vu|viec|do|hang)|day la|du roi)\b"
)
_NOT_TURN_IN_RE = re.compile(
    r"^ai\b|\b(?:how|where|what|which|lam sao|the nao|o dau|cach|bao gio|khi nao)\b(?!(?:'s| is) (?:the |my )?reward)"
    r"|\b(?:not|haven't|hasn't|didn't|can't|cannot|before i|chua|khong|sap)\b"
)

# (accented alias, needs a gathering verb right before it, quest type, target)
_ITEM_ALIASES: tuple[tuple[str, bool, str, str], ...] = tuple(
    sorted(
        (
            ("pumpkin", False, "deliver_item", "minecraft:pumpkin"),
            ("bí ngô", False, "deliver_item", "minecraft:pumpkin"),
            ("wheat", False, "deliver_item", "minecraft:wheat"),
            ("lúa mì", False, "deliver_item", "minecraft:wheat"),
            ("cobblestone", False, "deliver_item", "minecraft:cobblestone"),
            ("đá cuội", False, "deliver_item", "minecraft:cobblestone"),
            ("clay", False, "deliver_item", "minecraft:clay_ball"),
            ("đất sét", False, "deliver_item", "minecraft:clay_ball"),
            ("copper", False, "deliver_item", "minecraft:raw_copper"),
            ("đồng", True, "deliver_item", "minecraft:raw_copper"),
            ("quặng đồng", False, "deliver_item", "minecraft:raw_copper"),
            ("apple", False, "deliver_item", "minecraft:apple"),
            ("táo", True, "deliver_item", "minecraft:apple"),
            ("redstone", False, "deliver_item", "minecraft:redstone"),
            ("amethyst", False, "deliver_item", "minecraft:amethyst_shard"),
            ("thạch anh tím", False, "deliver_item", "minecraft:amethyst_shard"),
            ("iron", False, "deliver_item", "minecraft:iron_ingot"),
            ("sắt", True, "deliver_item", "minecraft:iron_ingot"),
            ("wool", False, "deliver_item", "minecraft:white_wool"),
            ("len", True, "deliver_item", "minecraft:white_wool"),
            ("leather", False, "deliver_item", "minecraft:leather"),
            ("da thuộc", False, "deliver_item", "minecraft:leather"),
            ("da", True, "deliver_item", "minecraft:leather"),
            ("paper", False, "deliver_item", "minecraft:paper"),
            ("giấy", False, "deliver_item", "minecraft:paper"),
            ("ink", False, "deliver_item", "minecraft:ink_sac"),
            ("mực", True, "deliver_item", "minecraft:ink_sac"),
            ("quartz", False, "deliver_item", "minecraft:quartz"),
            ("thạch anh", False, "deliver_item", "minecraft:quartz"),
            ("netherrack", False, "deliver_item", "minecraft:netherrack"),
            ("magma cream", False, "deliver_item", "minecraft:magma_cream"),
            ("kem dung nham", False, "deliver_item", "minecraft:magma_cream"),
            ("lapis", False, "deliver_item", "minecraft:lapis_lazuli"),
            ("lưu ly", False, "deliver_item", "minecraft:lapis_lazuli"),
            ("arrow", False, "deliver_item", "minecraft:arrow"),
            ("mũi tên", False, "deliver_item", "minecraft:arrow"),
            ("end stone", False, "deliver_item", "minecraft:end_stone"),
            ("chorus", False, "deliver_item", "minecraft:chorus_fruit"),
            ("bandit", False, "slay_bandit", "any"),
            ("brigand", False, "slay_bandit", "any"),
            ("outlaw", False, "slay_bandit", "any"),
            ("cướp", False, "slay_bandit", "any"),
        ),
        key=lambda row: len(row[0]),
        reverse=True,
    )
)
_GATHER_VERBS = ("kiếm", "tìm", "lấy", "đào", "farm", "thu thập", "cần", "thiếu", "nộp")


def _clean_plain(text: str) -> str:
    plain = _strip_vi(text or "")
    plain = re.sub(r"[^a-z0-9'\s]", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def _has_accents(text: str) -> bool:
    return any(ord(ch) > 127 and ch.isalpha() for ch in text)


def find_quest_item(raw_message: str) -> tuple[str, str] | None:
    """Quest (type, target) named in the message; accented text is matched with its accents."""
    raw = unicodedata.normalize("NFC", raw_message or "").lower()
    accented = _has_accents(raw)
    text = re.sub(r"[^\w\s]", " ", raw) if accented else _clean_plain(raw)
    text = re.sub(r"\s+", " ", text)
    norm = (lambda s: s) if accented else _clean_plain
    verbs = "|".join(norm(v) for v in _GATHER_VERBS)
    for alias, needs_verb, qtype, target in _ITEM_ALIASES:
        if alias == "da" and not accented:
            continue  # unaccented "da" may be leather, stone or "already"
        prefix = rf"\b(?:{verbs})(?: \d+)? " if needs_verb else r"\b"
        if re.search(rf"{prefix}{re.escape(norm(alias))}(?:s|es)?\b", text):
            return qtype, target
    return None


def extract_quest_npc_hint(raw_message: str) -> str | None:
    plain = _clean_plain(raw_message)
    if not plain:
        return None
    for npc_id, aliases in _QUEST_NPC_ALIASES.items():
        for alias in aliases:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", plain):
                return npc_id
    return None


def is_quest_turn_in(raw_message: str) -> bool:
    """True only for an explicit 'I finished / here is your item' statement, never for a question."""
    plain = _clean_plain(re.sub(r"^\s*@\w+", "", raw_message or ""))
    return bool(_TURN_IN_RE.search(plain)) and not _NOT_TURN_IN_RE.search(plain)


def names_quest(raw_message: str) -> bool:
    return bool(_QUEST_NOUN_RE.search(_clean_plain(raw_message)))


def detect_quest_chat_intent(raw_message: str, *, has_active: bool = True) -> tuple[str | None, str | None]:
    """Shared EN/VI (accented & unaccented) quest intent detector for the offline fallback & guards.

    Returns None for ordinary merchant chat (buying, hiring, bounties) and for turn-in statements.
    """
    raw_message = re.sub(r"^\s*@\w+", "", raw_message)  # whom he speaks to: "@barnaby bạn quê ở đâu" is not "where is Barnaby"
    plain = _clean_plain(raw_message)
    if not plain:
        return None, None
    npc_hint = extract_quest_npc_hint(raw_message)

    # 1. Explicit abandon intent (always requires 30s server confirmation downstream!)
    if not _KEEP_RE.search(plain) and any(pat.search(plain) for pat in _ABANDON_RES):
        return "abandon_quest", npc_hint

    about_quest = names_quest(raw_message) or find_quest_item(raw_message) is not None

    # 2. How-to / where-to-find guide query
    if about_quest and any(pat.search(plain) for pat in _GUIDE_PATTERNS):
        return "quest_info_guide", npc_hint

    # 3. Where is NPC / turn-in location query
    if any(pat.search(plain) for pat in _WHERE_PATTERNS):
        return "quest_info_where", npc_hint

    # 4. Active quest list / missing count / reward query (never when the player is handing the quest in)
    if is_quest_turn_in(raw_message):
        return None, None
    if any(pat.search(plain) for pat in _LIST_PATTERNS):
        return "quest_info_list", npc_hint
    if (about_quest or has_active) and any(pat.search(plain) for pat in _BARE_LIST_PATTERNS):
        return "quest_info_list", npc_hint
    if has_active and (about := next((intent for intent, pat in _ABOUT_MY_TASK if pat.search(plain)), None)):
        return about, npc_hint

    return None, None


def is_abandon_confirm(raw_message: str) -> bool:
    plain = _clean_plain(raw_message)
    return plain in _CONFIRM_EXACT


def is_abandon_deny(raw_message: str) -> bool:
    plain = _clean_plain(raw_message)
    return plain in _DENY_EXACT


def compass_dir_and_dist(
    src: tuple[float, float, float], dst: tuple[float, float, float]
) -> tuple[str, int]:
    """Return cardinal/intercardinal direction from src to dst and rounded block distance."""
    dx = dst[0] - src[0]
    dz = dst[2] - src[2]
    dist = int(round(math.hypot(dx, dz)))
    # MC coords: -Z north, +Z south, +X east, -X west
    angle = math.degrees(math.atan2(dx, -dz)) % 360.0
    dirs_en = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
    idx = int(((angle + 22.5) % 360.0) // 45.0)
    return dirs_en[idx], dist


def format_time_left(seconds: float) -> str:
    sec = max(0, int(seconds))
    if sec >= 3600:
        h = max(1, (sec + 1800) // 3600)
        return f"{h} hour{'s' if h != 1 else ''} left"
    m = max(1, (sec + 30) // 60)
    return f"{m}m left"


def format_ledger_lines(entries: list[dict[str, Any]], completed_count: int) -> list[str]:
    """Format private Aldric's Ledger lines (sorted ready-first, completed footer)."""
    lines = ["✦ Aldric's Ledger"]
    if not entries:
        lines.append(
            "• No active tasks right now."
        )
    else:
        ordered = sorted(entries, key=lambda e: (not bool(e.get("ready")), int(e.get("id", 0))))
        for e in ordered:
            ready = bool(e.get("ready"))
            icon = "✔" if ready else "•"
            npc_short = str(e.get("npc_short", e.get("npc_name", "Guild")))
            need = int(e.get("required_count", 1))
            have = int(e.get("current_count", 0))
            obj_lbl = str(e.get("objective_label", "task"))
            if ready:
                loc = str(e.get("location_txt", "")).strip()
                ready_lbl = "Ready!"
                tail = f" {loc}" if loc else ""
                lines.append(f"{icon} {npc_short}: {need} {obj_lbl} ({have}/{need}). {ready_lbl}{tail}")
            else:
                parts: list[str] = []
                exp_txt = str(e.get("expires_txt", "")).strip()
                rew_txt = str(e.get("reward_txt", "")).strip()
                loc = str(e.get("location_txt", "")).strip()
                if rew_txt:
                    parts.append(rew_txt)
                if exp_txt:
                    parts.append(exp_txt)
                elif loc:
                    parts.append(loc)
                tail = f" {' '.join(parts)}" if parts else ""
                lines.append(f"{icon} {npc_short}: {need} {obj_lbl} ({have}/{need}).{tail}")
    lines.append(f"Completed: {completed_count}.")
    return lines


class QuestGuideBook:
    """Loads grounded quest guidance from `personas/quest_guides.yaml` with non-repeating rotation."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._guides: dict[str, dict[str, Any]] = {}
        self._last_tip_idx: dict[tuple[str, str, str], int] = {}
        self.reload()

    def reload(self) -> None:
        if not self.path.exists():
            self._guides = {}
            return
        raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
        self._guides = dict(raw.get("guides", {}))

    @staticmethod
    def key_for(quest_type: str, target: str) -> str:
        qt = str(quest_type or "").strip().lower()
        tg = str(target or "").strip().lower()
        if qt == "slay_bandit":
            return "slay_bandit:any"
        return f"{qt}:{tg}"

    def get_guide(self, quest_type: str, target: str) -> dict[str, Any] | None:
        return self._guides.get(self.key_for(quest_type, target))

    def find_target_from_message(self, raw_message: str) -> tuple[str, str] | None:
        return find_quest_item(raw_message)

    def next_tip(
        self,
        player: str,
        quest_type: str,
        target: str,
        *,
        hired_workers: set[str] | None = None,
        self_only: bool = False,
    ) -> str:
        entry = self.get_guide(quest_type, target)
        if not entry:
            return "I do not have reliable notes on gathering that."
        tips = [str(t).strip() for t in (entry.get("tips") or []) if str(t).strip()]
        if not tips:
            return ""
        key = (player.lower(), self.key_for(quest_type, target))
        prev_idx = self._last_tip_idx.get(key, -1)
        idx = (prev_idx + 1) % len(tips)
        self._last_tip_idx[key] = idx
        tip = tips[idx]
        worker_id = str(entry.get("worker_hint_id", "")).strip().lower()
        if worker_id and (not self_only) and hired_workers and worker_id in {w.lower() for w in hired_workers}:
            hint_key = "worker_hint"
            wh = str(entry.get(hint_key, "")).strip()
            if wh:
                tip = f"{tip} {wh}"
        return tip

    def prompt_block(
        self,
        quest_type: str,
        target: str,
        *,
        hired_workers: set[str] | None = None,
        self_only: bool = False,
    ) -> str:
        entry = self.get_guide(quest_type, target)
        if not entry:
            return "QUEST GUIDE: No entry exists for this item/task — say you are unsure and DO NOT invent methods or coordinates."
        tips = [str(t).strip() for t in (entry.get("tips") or []) if str(t).strip()]
        lines = [
            "QUEST GUIDE (GROUNDED — cite ONLY facts below; NEVER invent recipes, coordinates, or hidden bandit positions):"
        ]
        for t in tips:
            lines.append(f"- {t}")
        worker_id = str(entry.get("worker_hint_id", "")).strip().lower()
        if worker_id and (not self_only) and hired_workers and worker_id in {w.lower() for w in hired_workers}:
            wh = str(entry.get("worker_hint", "")).strip()
            if wh:
                lines.append(f"- {wh}")
        return "\n".join(lines)
