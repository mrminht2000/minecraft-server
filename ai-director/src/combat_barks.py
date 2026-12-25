"""Combat bark selection, rate-safety, async dispatch, and LLM pre-draft cache (HT.3 / HT.4)."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import random
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from .messages import MessageCatalog
from .rcon_client import AsyncRconClient

log = logging.getLogger("mc1.barks")

VALID_CUE_CODES: frozenset[str] = frozenset({
    "KITED",
    "FLEEING",
    "RETURNED",
    "HIGH_GROUND",
    "HIDING",
    "TRAPPED",
    "SHIELDED",
    "PLAYER_HEALS",
    "BIG_HIT",
    "COMBO",
    "NPC_LOW",
    "ALLY_DOWN",
    "LONG_FIGHT",
})

_FORBIDDEN_BARK_STAT_RE = re.compile(
    r"%|\d|\bHP\b|\bArmor\b|Lv\.|\bRank\b|\bTier\b|§|&[0-9a-fk-or]|\{[a-z_]+\}",
    re.IGNORECASE,
)


def archetype_for_npc(npc_id: str, cfg: dict[str, Any]) -> str:
    nid = npc_id.lower()
    tier = int(cfg.get("tier", 2))
    style = str(cfg.get("combat_style", "swordsman")).lower()
    if nid == "malrec" or tier >= 5:
        return "boss"
    if nid in {"kaelen", "ignis"} or "mini-boss" in str(cfg.get("title", "")).lower():
        return "miniboss"
    if style in {"voidwalker"} or nid in {"valkyr", "thalassa"}:
        return "eldritch"
    if style in {"hexblade", "cleric"}:
        return "magic"
    if style == "archer":
        return "archer"
    if style == "rogue":
        return "rogue"
    return "knight"


def _contains_banned_word(text: str, banned_words: list[str]) -> bool:
    low = text.lower()
    for bw in banned_words:
        b = bw.strip().lower()
        if not b:
            continue
        if re.search(rf"(?<!\w){re.escape(b)}(?!\w)", low):
            return True
    return False


def validate_bark_batch(
    raw_batch: dict[str, Any] | None,
    *,
    lang: str,
    target_player: str,
    online_players: set[str],
    banned_words: list[str],
    max_total: int = 16,
    max_per_code: int = 2,
) -> dict[str, list[str]]:
    """Strictly validate LLM-drafted combat barks (HT.4 / HT-15)."""
    if not isinstance(raw_batch, dict):
        return {}
    if isinstance(raw_batch.get("lines"), dict):
        raw_batch = raw_batch["lines"]
    other_names = {
        p.lower() for p in online_players
        if p and p.lower() != target_player.lower() and len(p) >= 2
    }
    accepted: dict[str, list[str]] = {}
    total = 0
    for raw_code, raw_lines in raw_batch.items():
        if total >= max_total:
            break
        code = str(raw_code or "").strip().upper()
        if code not in VALID_CUE_CODES:
            continue
        if isinstance(raw_lines, str):
            cands = [raw_lines]
        elif isinstance(raw_lines, list):
            cands = [str(x) for x in raw_lines]
        else:
            continue
        valid_for_code: list[str] = []
        for cand in cands:
            if total >= max_total or len(valid_for_code) >= max_per_code:
                break
            if "\n" in cand or "\r" in cand:
                continue
            clean = " ".join(cand.split()).strip()
            if not clean or len(clean) > 80:
                continue
            if _FORBIDDEN_BARK_STAT_RE.search(clean):
                continue
            if _contains_banned_word(clean, banned_words):
                continue
            low_clean = clean.lower()
            if any(re.search(rf"(?<!\w){re.escape(on)}(?!\w)", low_clean) for on in other_names):
                continue
            valid_for_code.append(clean)
            total += 1
        if valid_for_code:
            accepted[code] = valid_for_code
    return accepted


@dataclass
class FightDraftState:
    calls_made: int = 0
    last_call_at: float = 0.0
    last_style_sig: str = ""
    drafted_lines: dict[str, deque[str]] = field(default_factory=dict)

    def remaining_count(self) -> int:
        return sum(len(q) for q in self.drafted_lines.values())


class CombatBarkManager:
    """Handles static & pre-drafted combat barks with zero blocking and zero gameplay side effects."""

    def __init__(
        self,
        *,
        rcon: AsyncRconClient,
        messages: MessageCatalog,
        archetypes: dict[str, dict[str, dict[str, list[str]]]],
        enabled: bool = True,
        llm_enabled: bool = True,
        lang: str = "en",
        bark_timeout_sec: float = 2.0,
    ) -> None:
        self.rcon = rcon
        self.messages = messages
        self.archetypes = archetypes
        self.enabled = enabled
        self.llm_enabled = llm_enabled
        self.lang = "vi" if str(lang).lower() == "vi" else "en"
        self.bark_timeout_sec = bark_timeout_sec
        self._last_two: dict[tuple[str, str], deque[str]] = {}
        self._last_player_chat_at: dict[str, float] = {}
        self._fight_drafts: dict[str, FightDraftState] = {}
        # Metrics counters (HT.4)
        self.metrics_llm_used: int = 0
        self.metrics_static_used: int = 0
        self.metrics_llm_dropped: int = 0

    def note_player_npc_chat(self, player: str, now: float | None = None) -> None:
        if player:
            self._last_player_chat_at[player.lower()] = time.time() if now is None else now

    @staticmethod
    def fight_key(npc_id: str, player: str, squad_id: str = "") -> str:
        sq = (squad_id or "").strip()
        if sq and sq.lower() != "none":
            return f"sq:{sq.lower()}:{player.lower()}"
        return f"npc:{npc_id.lower()}:{player.lower()}"

    def clear_fight(self, npc_id: str, player: str = "", squad_id: str = "") -> None:
        if squad_id and squad_id.lower() != "none":
            prefix = f"sq:{squad_id.lower()}:"
            for k in [k for k in self._fight_drafts if k.startswith(prefix)]:
                self._fight_drafts.pop(k, None)
        if player:
            self._fight_drafts.pop(f"npc:{npc_id.lower()}:{player.lower()}", None)
        else:
            npc_prefix = f"npc:{npc_id.lower()}:"
            for k in [k for k in self._fight_drafts if k.startswith(npc_prefix)]:
                self._fight_drafts.pop(k, None)

    def _pick_static_line(self, npc_id: str, cfg: dict[str, Any], cue_code: str, player: str) -> str | None:
        lang = self.lang
        custom = (cfg.get("combat_lines") or {}).get(cue_code) or {}
        pool = custom.get(lang) or custom.get("en")
        if not pool:
            arch = archetype_for_npc(npc_id, cfg)
            arch_map = self.archetypes.get(arch) or self.archetypes.get("knight") or {}
            entry = arch_map.get(cue_code) or {}
            pool = entry.get(lang) or entry.get("en") or []
        if not pool:
            return None
        hist = self._last_two.setdefault((npc_id.lower(), cue_code), deque(maxlen=2))
        choices = [str(ln) for ln in pool if str(ln).replace("{player}", player) not in hist]
        if not choices:
            choices = [str(ln) for ln in pool if len(hist) == 0 or str(ln).replace("{player}", player) != hist[-1]]
        if not choices:
            choices = [str(ln) for ln in pool]
        chosen = random.choice(choices).replace("{player}", player).strip()
        hist.append(chosen)
        return chosen

    def _pop_llm_line(self, key: str, cue_code: str) -> str | None:
        st = self._fight_drafts.get(key)
        if not st:
            return None
        q = st.drafted_lines.get(cue_code)
        if not q:
            return None
        line = q.popleft()
        if not q:
            st.drafted_lines.pop(cue_code, None)
        return line

    @staticmethod
    def _style_signature(snapshot: dict[str, Any]) -> str:
        melee = float(snapshot.get("meleeDmg", 0.0))
        ranged = float(snapshot.get("rangedDmg", 0.0))
        shield = float(snapshot.get("shieldSec", 0.0))
        flees = int(snapshot.get("fleeCount", 0))
        if ranged > melee * 1.3 and ranged >= 4.0:
            dom = "ranged"
        elif shield >= 4.0:
            dom = "shield"
        elif flees >= 1:
            dom = "kiter"
        elif melee >= 4.0:
            dom = "melee"
        else:
            dom = "early"
        return dom

    def build_bark_prompt_context(
        self,
        *,
        npc_name: str,
        npc_archetype: str,
        nemesis_rank: int,
        nemesis_weakness: str,
        dossier_summary: str,
        playstyle_tags: list[str],
        lesson_note: str,
        wins: int,
        losses: int,
        snapshot: dict[str, Any],
    ) -> tuple[str, str]:
        """Strictly server-recorded telemetry context (NO raw chat or chat-derived memories!)."""
        lang_lbl = "Vietnamese (no digits, no stats, do NOT use 'hắn' or 'ả')" if self.lang == "vi" else "English (no digits, no stats)"
        sys_prompt = (
            f"Draft concise Western Fantasy in-character combat taunts for {npc_name} ({npc_archetype}).\n"
            f"Language: {lang_lbl}.\n"
            "Rules: return ONLY a JSON object mapping cue codes to arrays of 1-2 short lines (<= 80 chars each).\n"
            "Valid cue codes: KITED, FLEEING, RETURNED, HIGH_GROUND, HIDING, TRAPPED, SHIELDED, PLAYER_HEALS, BIG_HIT, COMBO, NPC_LOW, ALLY_DOWN, LONG_FIGHT.\n"
            "Max 16 lines total. One line each. NO digits, NO %, NO HP/Armor/Lv/Rank/Tier, NO profanity, NO real-world insults, NO other player names.\n"
            "Reference ONLY facts present in the telemetry below."
        )
        # Whitelist strictly server-computed fields from snapshot
        safe_snap = {
            k: snapshot.get(k)
            for k in (
                "duration", "meleeDmg", "rangedDmg", "otherDmg", "avgDist",
                "shieldSec", "fleeCount", "playerHeals", "highGroundSec",
                "trappedCount", "weapon", "biome", "timePhase", "raining",
                "npcAllies", "playerAllies",
            )
            if k in snapshot
        }
        ctx_obj = {
            "npc": npc_name,
            "nemesis_rank": nemesis_rank,
            "nemesis_weakness": self.messages.weakness_phrase(nemesis_weakness, self.lang) if nemesis_weakness else "",
            "record_npc_wins": wins,
            "record_npc_losses": losses,
            "dossier_summary": (dossier_summary or "")[:240],
            "playstyle_tags": list(playstyle_tags or [])[:6],
            "npc_lesson": (lesson_note or "")[:200],
            "telemetry": safe_snap,
        }
        return sys_prompt, json.dumps(ctx_obj, ensure_ascii=False)

    async def maybe_predraft_for_snapshot(
        self,
        *,
        brain: Any,
        npc_id: str,
        cfg: dict[str, Any],
        player: str,
        squad_id: str,
        snapshot: dict[str, Any],
        nemesis_rank: int,
        nemesis_weakness: str,
        dossier_summary: str,
        playstyle_tags: list[str],
        lesson_note: str,
        wins: int,
        losses: int,
        online_players: set[str],
        now: float | None = None,
    ) -> bool:
        if not (self.enabled and self.llm_enabled):
            return False
        ts = time.time() if now is None else now
        key = self.fight_key(npc_id, player, squad_id)
        st = self._fight_drafts.setdefault(key, FightDraftState())
        if st.calls_made >= 4:
            return False
        if st.calls_made > 0 and (ts - st.last_call_at) < 90.0:
            return False
        sig = self._style_signature(snapshot)
        if st.calls_made > 0 and st.remaining_count() > 3 and sig == st.last_style_sig:
            return False

        # Reserve slot BEFORE awaiting LLM so concurrent squad snapshots cannot double-fire
        st.calls_made += 1
        st.last_call_at = ts
        st.last_style_sig = sig

        sys_p, user_ctx = self.build_bark_prompt_context(
            npc_name=str(cfg.get("display_name", npc_id)),
            npc_archetype=archetype_for_npc(npc_id, cfg),
            nemesis_rank=nemesis_rank,
            nemesis_weakness=nemesis_weakness,
            dossier_summary=dossier_summary,
            playstyle_tags=playstyle_tags,
            lesson_note=lesson_note,
            wins=wins,
            losses=losses,
            snapshot=snapshot,
        )
        draft_fn = getattr(brain, "draft_combat_barks", None)
        if draft_fn is None:
            self.metrics_llm_dropped += 1
            return False
        try:
            raw_batch, _provider = await draft_fn(sys_p, user_ctx)
        except asyncio.CancelledError:
            self.metrics_llm_dropped += 1
            return False
        except Exception as exc:  # noqa: BLE001
            log.debug("combat bark draft error (%s): %s", key, exc)
            self.metrics_llm_dropped += 1
            return False
        if not isinstance(raw_batch, dict):
            self.metrics_llm_dropped += 1
            return False
        banned = self.messages.banned_bark_words.get(self.lang, []) + self.messages.banned_bark_words.get("en", [])
        clean_batch = validate_bark_batch(
            raw_batch,
            lang=self.lang,
            target_player=player,
            online_players=online_players,
            banned_words=banned,
        )
        if not clean_batch:
            self.metrics_llm_dropped += 1
            return False
        for code, lines in clean_batch.items():
            q = st.drafted_lines.setdefault(code, deque())
            for ln in lines:
                q.append(ln)
        return True

    async def dispatch_cue(
        self,
        *,
        bot_name: str,
        player: str,
        cue_code: str,
        active: Any,
        cfg: dict[str, Any],
        player_pos: tuple[float, float, float, str] | None,
        is_afk: bool,
        now: float | None = None,
    ) -> str | None:
        if not self.enabled or active is None or is_afk:
            return None
        code = (cue_code or "").strip().upper()
        if code not in VALID_CUE_CODES:
            return None
        if active.is_companion or active.stance != "hostile":
            return None
        ts = time.time() if now is None else now
        last_chat = self._last_player_chat_at.get(player.lower(), 0.0)
        if last_chat > 0.0 and (ts - last_chat) < 10.0:
            return None
        if player_pos is None or player_pos[3] != active.dimension:
            return None
        dist = math.sqrt(
            (player_pos[0] - active.x) ** 2
            + (player_pos[1] - active.y) ** 2
            + (player_pos[2] - active.z) ** 2
        )
        if dist > 64.0:
            return None

        key = self.fight_key(active.npc_id, player, getattr(active, "squad_id", ""))
        llm_line = self._pop_llm_line(key, code)
        if llm_line:
            text = llm_line
            used_llm = True
        else:
            text = self._pick_static_line(active.npc_id, cfg, code, player) or ""
            used_llm = False
        if not text:
            return None

        async def _send() -> None:
            await self.rcon.npc_say(
                player,
                active.display_name,
                cfg["title"],
                cfg["chat_color"],
                text,
                cfg["icon"],
                to_player=player,
                origin=bot_name,
                radius=40,
                bubble_host=bot_name,
                bubble_ticks=90,
            )
            if dist > 40.0:
                await self.rcon.npc_say(
                    player,
                    active.display_name,
                    cfg["title"],
                    cfg["chat_color"],
                    text,
                    cfg["icon"],
                    to_player=player,
                    origin=None,
                    bubble_host=None,
                )

        try:
            await asyncio.wait_for(_send(), timeout=self.bark_timeout_sec)
        except asyncio.TimeoutError:
            log.debug("Dropped combat bark %s (%s) after %.1fs RCON timeout", bot_name, code, self.bark_timeout_sec)
            return None
        except Exception as exc:  # noqa: BLE001
            log.debug("Combat bark send error for %s (%s): %s", bot_name, code, exc)
            return None

        if used_llm:
            self.metrics_llm_used += 1
        else:
            self.metrics_static_used += 1
        return text
