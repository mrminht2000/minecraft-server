"""Aldric's Quest Ledger helpers: bilingual quest intents, guides, and formatting (HT.6)."""

from __future__ import annotations

import math
import re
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
    "god_aetherion": ("aetherion", "seraph", "god", "than"),
}

_CONFIRM_EXACT: frozenset[str] = frozenset({
    "yes", "yeah", "yep", "confirm", "ok", "okay", "sure",
    "u", "uh", "co", "dong y", "xac nhan", "chot", "bo di", "duoc",
})

_DENY_EXACT: frozenset[str] = frozenset({
    "no", "nope", "cancel", "keep", "stop",
    "khong", "thoi", "huy", "giu lai", "dung",
})

_ABANDON_PHRASES: tuple[str, ...] = (
    "abandon quest", "abandon my quest", "abandon task", "abandon this task",
    "abandon", "drop quest", "drop my quest", "drop task", "drop this quest",
    "drop the quest", "cancel quest", "cancel my quest", "cancel task",
    "quit quest", "quit task", "skip task", "give up quest", "give up this task",
    "bo nhiem vu", "huy nhiem vu", "bo viec nay", "bo viec", "huy viec",
    "tu bo nhiem vu", "bo qua nhiem vu", "khong lam nhiem vu",
)

_GUIDE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(how|where)\s+(do\s+i|to|can\s+i)\s+(get|find|farm|mine|gather|obtain|craft|complete|finish)\b"),
    re.compile(r"\b(guide|tip|tips|hint)\s+(for|on|about)\b"),
    re.compile(r"\b(kiem|tim|lay|thu\s+thap|dao)\b.{0,28}\b(o\s+dau|nhu\s+the\s+nao|the\s+nao|sao)\b"),
    re.compile(r"\b(?:lam\s+sao|lam\s+the\s+nao)\s+(?:de\s+)?(?:kiem|tim|lay|farm|dao|thu\s+thap|che\s+tao|hoan\s+thanh|lam\s+nhiem\s+vu|xong)\b"),
    re.compile(r"\b(cach\s+kiem|cach\s+tim|cach\s+farm|cach\s+dao|huong\s+dan)\b"),
)

_WHERE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bwhere\s+(is|are)\s+(freya|cedric|orin|lyra|aldric|barnaby|eldrin|thorne|vesper|xylar|valen|aetherion|seraph|my\s+npc|the\s+npc)\b"),
    re.compile(r"\bwhere\s+(do\s+i|to|can\s+i|should\s+i)\s+(turn\s+in|hand\s+in|deliver|return|report)\b"),
    re.compile(r"\b(tra|nop|giao)\b.{0,24}\b(o\s+dau)\b"),
    re.compile(r"\b(dang\s+o\s+dau|o\s+dau\s+roi|gap\s+o\s+dau)\b"),
)

_LIST_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bwhat\s+are\s+my\s+(quests?|tasks?|errands?)\b"),
    re.compile(r"\b(show|list|view|check|see)\s+(my\s+)?(active\s+)?(quests?|tasks?|ledger)\b"),
    re.compile(r"\b(my\s+active\s+quests?|active\s+quests?|quest\s+list|quest\s+progress|quest\s+ledger)\b"),
    re.compile(r"\bhow\s+many\s+.{0,24}\b(left|remaining|missing|more)\b"),
    re.compile(r"\bwhat('s|\s+is)\s+(the\s+)?reward\b"),
    re.compile(r"\bwhat\s+is\s+my\s+(quest|task|errand)\b"),
    re.compile(r"\b(dang\s+co|co)\s+nhiem\s+vu\s+gi\b"),
    re.compile(r"\bnhiem\s+vu\s+(cua\s+toi|dang\s+lam|hien\s+tai|con\s+lai)\b"),
    re.compile(r"\b(con\s+)?thieu\s+bao\s+nhieu\b"),
    re.compile(r"\btien\s+do\s+nhiem\s+vu\b"),
    re.compile(r"\b(thuong\s+gi|phan\s+thuong)\b"),
    re.compile(r"\b(xem\s+so|so\s+nhiem\s+vu|aldric'?s?\s+ledger)\b"),
)

_DROP_TARGET_RE = re.compile(r"\b(?:drop|abandon|cancel|quit|bo|huy)\s+(?:nhiem\s+vu\s+|viec\s+|my\s+)?([a-z0-9_]+)")


def _clean_plain(text: str) -> str:
    plain = _strip_vi(text or "")
    plain = re.sub(r"[^a-z0-9'\s]", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def extract_quest_npc_hint(raw_message: str) -> str | None:
    plain = _clean_plain(raw_message)
    if not plain:
        return None
    for npc_id, aliases in _QUEST_NPC_ALIASES.items():
        for alias in aliases:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", plain):
                return npc_id
    return None


def detect_quest_chat_intent(raw_message: str) -> tuple[str | None, str | None]:
    """Single shared EN/VI (accented & unaccented) quest intent detector for offline fallback & guards."""
    plain = _clean_plain(raw_message)
    if not plain:
        return None, None
    # Ambiguous phrases MUST never trigger abandon!
    if plain in {"thoi", "khoi", "met qua", "chan qua", "never mind", "nevermind", "forget it"}:
        return None, None

    npc_hint = extract_quest_npc_hint(raw_message)

    # 1. Explicit abandon intent (always requires 30s server confirmation downstream!)
    if any(re.search(rf"(?<![a-z0-9]){re.escape(ph)}(?![a-z0-9])", plain) for ph in _ABANDON_PHRASES):
        return "abandon_quest", npc_hint
    m_drop = _DROP_TARGET_RE.search(plain)
    if m_drop and m_drop.group(1) in {a for al in _QUEST_NPC_ALIASES.values() for a in al}:
        return "abandon_quest", npc_hint

    # 2. How-to / where-to-find guide query
    if any(pat.search(plain) for pat in _GUIDE_PATTERNS):
        return "quest_info_guide", npc_hint

    # 3. Where is NPC / turn-in location query
    if any(pat.search(plain) for pat in _WHERE_PATTERNS):
        return "quest_info_where", npc_hint

    # 4. Active quest list / missing count / reward query
    if any(pat.search(plain) for pat in _LIST_PATTERNS):
        return "quest_info_list", npc_hint

    return None, None


def is_abandon_confirm(raw_message: str) -> bool:
    plain = _clean_plain(raw_message)
    return plain in _CONFIRM_EXACT


def is_abandon_deny(raw_message: str) -> bool:
    plain = _clean_plain(raw_message)
    return plain in _DENY_EXACT


def compass_dir_and_dist(
    src: tuple[float, float, float], dst: tuple[float, float, float], lang: str = "en"
) -> tuple[str, int]:
    """Return cardinal/intercardinal direction from src to dst and rounded block distance."""
    dx = dst[0] - src[0]
    dz = dst[2] - src[2]
    dist = int(round(math.hypot(dx, dz)))
    # MC coords: -Z north, +Z south, +X east, -X west
    angle = math.degrees(math.atan2(dx, -dz)) % 360.0
    dirs_en = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")
    dirs_vi = ("bắc", "đông bắc", "đông", "đông nam", "nam", "tây nam", "tây", "tây bắc")
    idx = int(((angle + 22.5) % 360.0) // 45.0)
    return (dirs_vi[idx] if lang == "vi" else dirs_en[idx]), dist


def format_time_left(seconds: float, lang: str = "en") -> str:
    sec = max(0, int(seconds))
    if sec >= 3600:
        h = max(1, (sec + 1800) // 3600)
        return f"còn {h} giờ" if lang == "vi" else f"{h} hour{'s' if h != 1 else ''} left"
    m = max(1, (sec + 30) // 60)
    return f"còn {m} phút" if lang == "vi" else f"{m}m left"


def format_ledger_lines(entries: list[dict[str, Any]], completed_count: int, lang: str = "en") -> list[str]:
    """Format private Aldric's Ledger lines (sorted ready-first, completed footer)."""
    is_vi = lang == "vi"
    lines = ["✦ Sổ nhiệm vụ của Aldric" if is_vi else "✦ Aldric's Ledger"]
    if not entries:
        lines.append(
            "• Hiện chưa có nhiệm vụ nào đang làm."
            if is_vi
            else "• No active tasks right now."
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
                ready_lbl = "Sẵn sàng!" if is_vi else "Ready!"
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
    lines.append(f"Đã hoàn thành: {completed_count}." if is_vi else f"Completed: {completed_count}.")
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
        plain = _clean_plain(raw_message)
        if not plain:
            return None
        extra_aliases: dict[str, tuple[str, str]] = {
            "pumpkin": ("deliver_item", "minecraft:pumpkin"),
            "bi ngo": ("deliver_item", "minecraft:pumpkin"),
            "wheat": ("deliver_item", "minecraft:wheat"),
            "lua mi": ("deliver_item", "minecraft:wheat"),
            "cobblestone": ("deliver_item", "minecraft:cobblestone"),
            "da cuoi": ("deliver_item", "minecraft:cobblestone"),
            "clay": ("deliver_item", "minecraft:clay_ball"),
            "dat set": ("deliver_item", "minecraft:clay_ball"),
            "copper": ("deliver_item", "minecraft:raw_copper"),
            "dong": ("deliver_item", "minecraft:raw_copper"),
            "apple": ("deliver_item", "minecraft:apple"),
            "tao": ("deliver_item", "minecraft:apple"),
            "redstone": ("deliver_item", "minecraft:redstone"),
            "amethyst": ("deliver_item", "minecraft:amethyst_shard"),
            "thach anh tim": ("deliver_item", "minecraft:amethyst_shard"),
            "iron": ("deliver_item", "minecraft:iron_ingot"),
            "sat": ("deliver_item", "minecraft:iron_ingot"),
            "wool": ("deliver_item", "minecraft:white_wool"),
            "len": ("deliver_item", "minecraft:white_wool"),
            "leather": ("deliver_item", "minecraft:leather"),
            "da thuoc": ("deliver_item", "minecraft:leather"),
            "paper": ("deliver_item", "minecraft:paper"),
            "giay": ("deliver_item", "minecraft:paper"),
            "ink": ("deliver_item", "minecraft:ink_sac"),
            "muc": ("deliver_item", "minecraft:ink_sac"),
            "quartz": ("deliver_item", "minecraft:quartz"),
            "thach anh": ("deliver_item", "minecraft:quartz"),
            "netherrack": ("deliver_item", "minecraft:netherrack"),
            "magma cream": ("deliver_item", "minecraft:magma_cream"),
            "kem dung nham": ("deliver_item", "minecraft:magma_cream"),
            "lapis": ("deliver_item", "minecraft:lapis_lazuli"),
            "luu ly": ("deliver_item", "minecraft:lapis_lazuli"),
            "arrow": ("deliver_item", "minecraft:arrow"),
            "mui ten": ("deliver_item", "minecraft:arrow"),
            "end stone": ("deliver_item", "minecraft:end_stone"),
            "chorus": ("deliver_item", "minecraft:chorus_fruit"),
            "bandit": ("slay_bandit", "any"),
            "brigand": ("slay_bandit", "any"),
            "outlaw": ("slay_bandit", "any"),
            "cuop": ("slay_bandit", "any"),
        }
        for alias, pair in sorted(extra_aliases.items(), key=lambda kv: len(kv[0]), reverse=True):
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", plain):
                return pair
        return None

    def next_tip(
        self,
        player: str,
        quest_type: str,
        target: str,
        lang: str = "en",
        *,
        hired_workers: set[str] | None = None,
        self_only: bool = False,
    ) -> str:
        entry = self.get_guide(quest_type, target)
        if not entry:
            return (
                "Ta chưa rõ cách kiếm món đó."
                if lang == "vi"
                else "I do not have reliable notes on gathering that."
            )
        tips_key = "tips_vi" if lang == "vi" else "tips_en"
        tips = [str(t).strip() for t in (entry.get(tips_key) or []) if str(t).strip()]
        if not tips:
            tips = [str(t).strip() for t in (entry.get("tips_en") or []) if str(t).strip()]
        if not tips:
            return ""
        key = (player.lower(), self.key_for(quest_type, target), lang)
        prev_idx = self._last_tip_idx.get(key, -1)
        idx = (prev_idx + 1) % len(tips)
        self._last_tip_idx[key] = idx
        tip = tips[idx]
        worker_id = str(entry.get("worker_hint_id", "")).strip().lower()
        if worker_id and (not self_only) and hired_workers and worker_id in {w.lower() for w in hired_workers}:
            hint_key = "worker_hint_vi" if lang == "vi" else "worker_hint_en"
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
            return (
                "QUEST GUIDE: No entry exists for this item/task — say you are unsure and DO NOT invent methods or coordinates."
            )
        tips = [str(t).strip() for t in (entry.get("tips_en") or []) if str(t).strip()]
        lines = [
            "QUEST GUIDE (GROUNDED — cite ONLY facts below; NEVER invent recipes, coordinates, or hidden bandit positions):"
        ]
        for t in tips:
            lines.append(f"- {t}")
        worker_id = str(entry.get("worker_hint_id", "")).strip().lower()
        if worker_id and (not self_only) and hired_workers and worker_id in {w.lower() for w in hired_workers}:
            wh = str(entry.get("worker_hint_en", "")).strip()
            if wh:
                lines.append(f"- {wh}")
        return "\n".join(lines)
