"""Shared bilingual EN/VI worker chat intents, confirmation gate, proactive banter, and return summary (H0.5)."""

from __future__ import annotations

import re
from dataclasses import dataclass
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
    ("propose_layout", ("propose", "suggest layout", "storage layout", "de xuat", "chia kho", "sap xep lai kho")),
    ("label_chest", ("this chest", "ruong nay de", "ruong nay chua", "de o ruong nay", "in this chest")),
    ("set_pen_cap", ("gioi han chuong", "pen cap", "cap the pen", "cap pen", "max animals", "toi da chuong")),
    ("bonemeal_off", ("don t use bone meal", "do not use bone meal", "no bone meal", "stop bone meal", "disable bone meal", "without bone meal", "bonemeal off", "dung dung bone meal", "khong dung bone meal", "ngung dung bone meal", "tat bone meal", "bo bone meal", "khong bon phan", "dung bon phan")),
    ("bonemeal_on", ("use bone meal", "enable bone meal", "bonemeal on", "dung bone meal", "bon phan")),
    ("feeding_off", ("stop feeding", "disable feeding", "don t feed", "do not feed", "no feeding", "ngung cho thu an", "dung cho thu an", "khong cho thu an", "tat cho thu an", "ngung cho an")),
    ("feeding_on", ("feed the animals", "feed animals", "start feeding", "enable feeding", "cho thu an", "cho an thu", "nuoi thu")),
    ("add_field", ("add this field", "add field", "them ruong", "mo them ruong")),
    ("mine_ores_off", ("don t mine ore", "do not mine ore", "no ores", "stop mining ore", "leave ores", "khong dao quang", "dung dao quang", "ngung dao quang", "de nguyen quang")),
    ("mine_ores_on", ("mine ores", "mine ore", "dig ores", "allow ores", "dao quang", "duoc phep dao quang")),
    ("discard_cobble_off", ("keep cobble", "keep cobblestone", "don t discard cobble", "giu da vun", "khong bo da")),
    ("discard_cobble_on", ("discard cobble", "drop cobble", "bo bot da vun", "bo da vun", "vut da vun")),
    ("dig_tunnel", ("dig tunnel", "dig stairs", "dig shaft", "dig north", "dig south", "dig east", "dig west", "excavate", "dao ham", "dao cau thang", "dao duong ham")),
    ("treasure_map", ("buried treasure map", "treasure map", "ban do kho bau", "ve ban do kho bau", "kho bau chon")),
    ("explorer_map", ("explorer map", "structure map", "ban do chi duong", "ve ban do chi duong", "ve ban do")),
    ("map_fill", ("fill map", "chart area", "survey map", "map fill", "mo ban do", "ve ban do vung", "khao sat vung")),
    ("guide_escort", ("guide me", "escort me", "lead me to", "dan duong", "di cung toi")),
    ("scout_hint", ("scout", "do tin", "trinh sat", "tim duong", "do tham")),
    ("reroll_quest", ("reroll task", "reroll quest", "change quest", "new task instead", "doi viec khac", "doi nhiem vu", "doi viec")),
    ("turn_in_quest", ("turn in", "hand in", "deliver task", "deliver quest", "complete task", "complete quest", "nop nhiem vu", "tra nhiem vu", "nop hang", "giao hang", "hoan thanh nhiem vu")),
    ("daily_quest", ("task today", "quest today", "daily task", "daily quest", "hom nay co viec", "co viec gi khong", "nhiem vu hom nay")),
    ("broker_status", ("sold today", "how much sold", "daily cap", "hom nay ban bao nhieu", "ban duoc bao nhieu", "tran hom nay")),
    ("allow_sell", ("sell", "ban lua", "ban giay", "ban ca rot", "ban khoai", "ban mia", "ban bi", "ban dua", "ban thit", "cho phep ban")),
    ("stop", ("quit", "dismiss", "stop working", "leave", "fire you", "nghi viec", "thoi viec", "cho nghi", "tra do")),
    ("pause", ("pause", "hold on", "wait here", "tam dung", "dung lai", "nghi mot chut")),
    ("resume", ("resume", "continue", "keep going", "lam tiep", "tiep tuc")),
    ("expand_zone", ("expand", "bigger area", "widen zone", "mo rong", "noi rong", "them vung")),
    ("change_task", ("switch to", "change task", "do instead", "doi viec", "chuyen sang", "lam viec khac")),
    ("ask_price", ("how much", "cost", "price", "rate", "wage", "fee", "gia bao nhieu", "bao nhieu", "ton bao nhieu", "phi")),
    ("queue_status", ("queue", "wait", "turn", "hang cho", "bao lau", "thu may")),
    ("status", ("status", "progress", "balance", "done", "tien do", "con bao nhieu", "so du", "lam duoc")),
    ("confirm_no", ("thoi huy", "cancel", "deny", "khong", "thoi", "no")),
    ("confirm_yes", ("dong y", "chap nhan", "confirm", "agree", "chot", "yes", "ok", "co")),
)

_CONFIRM_REQUIRED_INTENTS: frozenset[str] = frozenset({"expand_zone", "change_task", "stop", "propose_layout", "feeding_on"})


def _clean(text: str) -> str:
    plain = _strip_vi(text or "")
    plain = re.sub(r"[^a-z0-9\s]", " ", plain)
    return re.sub(r"\s+", " ", plain).strip()


def detect_worker_chat_intent(message: str) -> str:
    raw_low = (message or "").lower()
    plain = _clean(message)
    if not plain:
        return "chat"
    # Preserve Vietnamese diacritic negation (`đừng` vs `dùng` both fold to `dung` in ASCII)
    if ("bone meal" in plain or "bonemeal" in plain or "bón phân" in raw_low) and any(
        neg in raw_low for neg in ("đừng", "không", "ngừng", "tắt", "thôi", "bỏ")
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
    for intent, phrases in _INTENT_RULES:
        for ph in phrases:
            if re.search(rf"(?<![a-z0-9]){re.escape(ph)}(?![a-z0-9])", plain):
                return intent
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


def build_worker_return_summary(ctx: WorkerChatContext, lang: str = "en") -> str:
    if lang == "vi":
        return (
            f"Mừng bạn quay lại — lúc vắng mặt ta đã xử lý {ctx.units_done} đơn vị "
            f"(trừ {ctx.wages_paid} Emerald, còn {ctx.balance_remaining} Emerald)."
        )
    return (
        f"Welcome back — while you were away I completed {ctx.units_done} units "
        f"({ctx.wages_paid} Emeralds paid, {ctx.balance_remaining} remaining)."
    )


class WorkerProactiveLimiter:
    """Limits grounded template proactive lines to <= 1 / 5m / NPC, within 16m, out of combat."""

    def __init__(self, cooldown_sec: float = 300.0, max_dist: float = 16.0) -> None:
        self.cooldown_sec = cooldown_sec
        self.max_dist = max_dist
        self._last_sent: dict[tuple[str, str], float] = {}

    def can_speak(self, worker_id: str, player: str, *, dist: float, in_combat: bool, now: float) -> bool:
        if in_combat or dist > self.max_dist:
            return False
        key = (worker_id.lower(), player.lower())
        last = self._last_sent.get(key, -1e12)
        if (now - last) < self.cooldown_sec:
            return False
        self._last_sent[key] = now
        return True

    def format_template(self, char_cfg: dict[str, Any], units: int, lang: str = "en") -> str:
        pool = char_cfg.get("proactive_vi" if lang == "vi" else "proactive_en") or []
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


def parse_companion_renewal_turns(message: str) -> int | None:
    plain = _clean(message)
    m_hr = re.search(r"(?:gia han|extend|renew)\s+(\d+)\s*(?:tieng|gio|hours?|hrs?|h)\b", plain)
    if m_hr:
        return max(1, int(m_hr.group(1)) * 3)
    m_turn = re.search(r"(?:gia han|extend|renew)\s+(\d+)\s*(?:luot|turns?)?\b", plain)
    if m_turn:
        return max(1, int(m_turn.group(1)))
    return None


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
