"""What is worth doing next: `!next`, or asking Aldric. Fixed rules over what the director knows, no language model."""

from __future__ import annotations

import re
import time
from typing import Any

from .combat_harness import inspect_player_gear
from .guardrails import sanitize_player
from .personality import is_guild_traitor
from .worker_chat import _clean, strip_tags
from .worker_desk import _COMPANIONS, _HIRED_THROUGH

_THEN = r"(?: (?:next|now|first|today|here|then|bram|aldric))*$"
_ADVICE = re.compile(
    rf"\bwhat (?:should|can|could|shall|do|must) i do{_THEN}|\bwhat to do{_THEN}|^what (?:now|next)$|\bwhat is next$"
    r"|\b(?:any|some|your|give me|need|want) (?:advice|counsel|suggestions?|ideas?)\b(?! (?:on|about|for)\b)"
    r"|\b(?:nen|phai|biet|gio|bay gio) lam gi(?: (?:tiep|tiep theo|bay gio|day|gio|nua|truoc|nhi|ta|a|vay|khong))*$"
    r"|\bi (?:am|m) new\b|\bnew here\b|\bmoi (?:vao )?choi\b|\bmoi vao (?:game|server|day)\b"
    r"|\blam gi (?:tiep|tiep theo|bay gio|truoc)(?: (?:day|nhi|ta|a|vay))*$"
    r"|\b(?:co|cho|xin)(?: \w+)? (?:loi khuyen|goi y)(?: (?:nao|gi|khong|di|nhe|voi))*$"
)


def asks_for_advice(message: str) -> bool:
    """A general "what should I do next?", not "what should I do with this sword?"."""
    return bool(_ADVICE.search(_clean(strip_tags(message))))


class NextStepsMixin:
    """Mixed into WorldDirector, which provides rcon, memory, settings, messages and the NPC helpers."""

    async def _next_steps(self, player: str) -> list[str]:
        """Up to three things this player can do now, most useful first. Each names the words to say."""
        p, now = sanitize_player(player), time.time()
        p_key = p.lower()
        pos = self.player_positions.get(player)
        here = pos[3] if pos else ""
        near: dict[str, tuple[int, str]] = {}  # merchants in this dimension: distance, "120 blocks north"
        for npc in self.active_roles:
            where, dist, _ = self._npc_location_hint(player, npc)
            if dist is not None:
                near[npc] = (dist, where.rstrip("."))
        traitor = is_guild_traitor(await self.memory.get_reputation(p))
        steps: list[str] = []

        def add(key: str, merchant: str = "", /, **facts: Any) -> None:
            if merchant in near:
                facts = {"npc": self._short_npc_name(merchant), "where": near[merchant][1], "target": merchant, **facts}
            steps.append(self._msg(f"next_{key}", **facts))

        offer = self._odette_pending_offers.get(p_key)
        if offer and now <= offer["expires_at"] and self.settings.worker_odette:
            add("odette")
        tasks = await self._resolve_quest_ledger_entries(p)
        for task in tasks:
            if task["ready"] and task["npc_id"] in near:  # God and Odette settle finished tasks by themselves
                add("task_ready", task["npc_id"])
        contracts = await self._seen_contracts(p)
        for c in contracts:
            if c.get("unpaid") == "true" or (c.get("paused") == "true" and c.get("reason") != "owner"):
                add("worker_idle", npc=self._worker_first_name(c["worker"]), target=c["worker"])
        if await self._paused_builder_news(p):
            add("worker_idle", npc="Bram", target="bram")
        if "orin" in near and not traitor and await self.memory.count_unclaimed_bounties(p):
            add("bounty", "orin")
        for task in tasks:
            if not task["ready"]:
                add("task_open", npc=task["npc_short"])
                break
        if here == "minecraft:overworld" and not await self._is_player_near_bell(player, now):
            if "cedric" in near and not traitor:
                add("bell_cedric", "cedric")
            else:
                add("bell")
        giver = await self._task_giver(p, near, traitor)
        if giver:
            add("redeem" if traitor else "task_new", giver)
        if not traitor and not contracts and not self._bram_boss(player):
            for hireling, merchant in _HIRED_THROUGH.items():
                if (
                    merchant in near and hireling != "companion" and self._takes_work(hireling)
                    and not await self.memory.get_kv(f"worker_unlocked:{hireling}:{p_key}")
                ):
                    add("hire", merchant, name=self._worker_first_name(hireling), skill=self._wmsg(f"skill_{hireling}"))
                    break
        if any(c.get("cave") == "0" for c in contracts) and not await self.memory.get_kv(f"cave_went:{p_key}"):
            add("caving")
        gear = (await inspect_player_gear(self.rcon, p)).gear_tier
        free = next((c for c in _COMPANIONS if c in self.roaming_cfgs and c not in self.active_roaming and not self._companion_rests(c)), "")
        if (
            free and "thorne" in near and not traitor and gear <= 3 and p_key not in self.paused_companions
            and not any(a.is_companion and a.owner_player.lower() == p_key for a in self.active_roaming.values())
        ):
            add("companion", "thorne", name=free.capitalize())
        trial = self._next_trial(int((await self.memory.get_ascension(p))["highest_tier"]))
        if self._waiting_trial(p):
            add("trial_waits")
        elif (
            trial and gear >= 5 and not self.active_trials
            and (await self.memory.check_cooldown(f"trial:{p_key}:{trial}"))[0]
        ):
            add("trial" if trial <= 2 else "trial_hard", tier="I" * trial if trial <= 3 else ("IV", "V")[trial - 4])
        if len(steps) < 2 and here == "minecraft:overworld" and (await self.memory.check_cooldown(f"god:locate:{p_key}"))[0]:
            add("village")
        return steps[:3]

    async def _task_giver(self, p: str, near: dict[str, tuple[int, str]], traitor: bool) -> str:
        """The nearest merchant who would give this player a task right now, or ""."""
        active = await self.memory.get_active_quests(p)
        if len(active) >= 2:
            return ""
        for npc in sorted(near, key=near.__getitem__):
            if (
                self._quest_pool(npc, traitor) and all(q["npc_id"] != npc for q in active)
                and await self.memory.get_daily_count(f"quest_daily:{npc}:{p.lower()}") < 3
                and (await self.memory.check_cooldown(f"quest_abandon:{npc}:{p.lower()}"))[0]
            ):
                return npc
        return ""

    async def _show_next_steps(self, player: str, steps: list[str]) -> None:
        await self.rcon.send_lines(
            sanitize_player(player), [self._msg("next_title"), *(steps or [self._msg("next_nothing")])]
        )
