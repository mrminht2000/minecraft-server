"""Who a player may meet in PvP: a rank he earns, a floor on his combat power, and his last ten fights.

Also who gets what when a PvP NPC falls: spoils by share of the damage, the hired ally's blows counted half, and rank
only for the player's own blows.
"""

from __future__ import annotations

import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .guardrails import sanitize_player
from .rcon_client import is_player_name
from .combat_power import Item, armor_grade
from .loot_and_combat import Standing, holds_back, pvp_defeat_xp, roll_loot_drops
from .worker_chat import is_consent, is_refusal

if TYPE_CHECKING:
    from .world_director import ActiveRoamingNpc

log = logging.getLogger("mc1.ranks")

GROUPS = ("easy", "medium", "hard", "boss")
RANK_NAMES = ("Recruit", "Warrior", "Veteran", "Legend")
WINS_TO_RISE = (2, 3, 3)  # wins against the group of that rank, or a harder one
POWER_FLOOR = {"hard": 170.0, "boss": 280.0}
RECENT = 10
PEACE_SEC = 3600.0  # after two losses in a row
DARE_SEC = 60.0
# chance of each group by the share of the last ten fights won: below 45 %, up to 65 %, above
_LOSING, _EVEN, _WINNING = (65, 30, 5, 0), (30, 45, 22, 3), (15, 37, 40, 8)
FULL_SHARE, HALF_SHARE = 0.35, 0.10
HIDDEN_KIT = 1.25  # stronger than this against the power the NPC was equipped for: less spoils and credit
PORTION = {"full": 1.0, "half": 0.5, "little": 0.25}


@dataclass
class Rank:
    level: int = 0
    progress: float = 0.0
    beaten: set[str] = field(default_factory=set)  # groups he has won against
    peace_until: float = 0.0
    recent: list[bool] = field(default_factory=list)  # the last ten fights, oldest first; True = won

    def losses_in_a_row(self) -> int:
        n = 0
        for won in reversed(self.recent):
            if won:
                break
            n += 1
        return n

    def add(self, group: str, credit: float) -> bool:
        """One fight: `credit` is his own share of the win, 0 a loss. True when he rises a rank."""
        if credit <= 0.0 or credit >= HALF_SHARE:
            self.recent = [*self.recent, credit > 0.0][-RECENT:]
        if credit >= HALF_SHARE:
            self.beaten.add(group)
        if credit <= 0.0 or self.level >= len(WINS_TO_RISE) or GROUPS.index(group) < self.level:
            return False
        self.progress = round(self.progress + min(1.0, credit), 2)
        if self.progress < WINS_TO_RISE[self.level]:
            return False
        self.level, self.progress = self.level + 1, 0.0
        return True


def open_groups(level: int, power: float) -> list[str]:
    return [g for g in GROUPS[: level + 1] if power >= POWER_FLOOR.get(g, 0.0)]


def group_weights(recent: list[bool], groups: list[str]) -> list[int]:
    """The chances of `groups`; what belongs to a group left out is spread over the others by itself."""
    rate = sum(recent) / len(recent) if len(recent) >= 3 else 0.5
    row = _LOSING if rate < 0.45 else _WINNING if rate > 0.65 else _EVEN
    return [row[GROUPS.index(g)] for g in groups]


def kill_verdicts(
    shares: dict[str, Any] | None, killer: str | None, mode: str, *, together: bool = False
) -> list[tuple[str, str, float]]:
    """(player, "full"/"half"/"little", credit for his rank) of everybody who had a part in this kill, the one who struck
    last first. Without shares (an older mod), or when the last or most blows were nobody's, the mod's MODE decides."""
    own, ally, total = {}, {}, 0.0
    if shares and shares.get("last"):
        own = {str(p): float(v) for p, v in (shares.get("own") or {}).items() if is_player_name(p)}
        ally = {str(p): float(v) for p, v in (shares.get("ally") or {}).items() if is_player_name(p)}
        total = float(shares.get("total") or 0.0)
    fought = sum(own.values()) + sum(ally.values())
    if total <= 0.0 or fought <= total / 2:
        if mode == "NONE" or not killer:
            return []
        return [(killer, "full", 1.0) if mode == "FULL" else (killer, "little", 0.0)]
    out = []
    for p in sorted({*own, *ally}, key=lambda p: (p != shares["last"], -own.get(p, 0.0))):
        loot = (own.get(p, 0.0) + ally.get(p, 0.0) / 2) / total
        portion = "full" if loot >= (HALF_SHARE if together else FULL_SHARE) else "half" if loot >= HALF_SHARE else "little"
        out.append((p, portion, own.get(p, 0.0) / fought))
    return out


class RankMixin:
    def _init_ranks(self: Any) -> None:
        self.ranks: dict[str, Rank] = {}
        self._fight_shares: dict[str, dict[str, Any]] = {}  # bot -> the mod's shares, just before its KILLED line
        self._boss_dares: dict[str, dict[str, Any]] = {}

    def _group_of(self: Any, npc_id: str) -> str:
        cfg = self.roaming_cfgs.get(npc_id) or {}
        return str(cfg.get("difficulty") or "medium") if cfg.get("is_bandit", True) else ""

    async def _load_ranks(self: Any) -> None:
        self.ranks = {p: Rank(**row) for p, row in (await self.memory.load_ranks()).items()}
        if await self.memory.get_kv("pvp_ranks_imported"):
            return
        # Who played before there were ranks starts where his fights would have brought him
        for player, npc_id, won in await self.memory.old_match_results():
            if self._group_of(npc_id) and player != "unknown" and player not in self._managed_bot_names:
                self.ranks.setdefault(player, Rank()).add(self._group_of(npc_id), float(won))
        await self.memory.save_ranks({p: vars(r) for p, r in self.ranks.items()}, kv={"pvp_ranks_imported": True})

    def _rank(self: Any, player: str) -> Rank:
        return self.ranks.setdefault(player.lower(), Rank())

    def player_rank(self: Any, player: str) -> int:
        return self._rank(player).level

    def _rank_text(self: Any, player: str) -> str:
        r = self._rank(player)
        text = f"PvP Rank ({player}): {RANK_NAMES[r.level]}"
        if r.level < len(WINS_TO_RISE):
            text += f", {r.progress:g} of {WINS_TO_RISE[r.level]} wins against {GROUPS[r.level]} foes to become {RANK_NAMES[r.level + 1]}"
        return text

    async def record_result(self: Any, player: str, npc_id: str, share: float) -> None:
        """One finished fight: `share` is how much of the win was his own doing (1 = alone), 0 a loss."""
        group = self._group_of(npc_id)
        if not group:
            return
        r = self._rank(player)
        rose = r.add(group, share)
        if share <= 0.0 and r.losses_in_a_row() >= 2:
            r.peace_until = time.time() + PEACE_SEC
            await self.rcon.system_notice(player, self._msg("peace_begins"), "aqua")
        await self.memory.save_ranks({player.lower(): vars(r)})
        if rose:
            await self.rcon.system_notice(
                player, self._msg("rank_up", rank=RANK_NAMES[r.level], group=GROUPS[r.level]), "gold"
            )
            await self.memory.log_world_event("pvp_rank", f"{player} rose to {RANK_NAMES[r.level]}.", player)

    # ------------------------------------------------------------------ who comes

    async def _lead_of(self: Any, player: str, now: float) -> str:
        """A group meets a foe for its strongest member, and that one is the target."""
        group = [m for m in self._eligible_group_members(self._cluster_members_for(player)) if m != player]
        best, power = player, await self.player_power(player) if group else 0.0
        for m in group:
            if self.player_positions[m][3] == self.player_positions[player][3]:
                p = await self.player_power(m)
                if p > power and not (await self._is_player_protected_from_pvp_spawn(m, now))[0]:
                    best, power = m, p
        return best

    async def choose_opponent(self: Any, player: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The candidates of one drawn group (or the friendly ones): biome, time and rest rules then pick from these."""
        friends = [c for c in candidates if not c.get("is_bandit", True)]
        weight = {c["id"]: float(c.get("spawn_weight", 20)) for c in candidates}
        everybody = sum(weight.values())
        if friends and random.random() * everybody < sum(weight[c["id"]] for c in friends):
            return friends
        r = self._rank(player)
        there = {self._group_of(c["id"]) for c in candidates} - {""}
        groups = [g for g in open_groups(r.level, await self.player_power(player)) if g in there]
        weights = group_weights(r.recent, groups)
        if not sum(weights):
            return []
        group = random.choices(groups, weights=weights, k=1)[0]
        if r.losses_in_a_row() >= 2:  # beaten twice: one step easier than the draw
            group = groups[max(0, groups.index(group) - 1)]
        return [c for c in candidates if self._group_of(c["id"]) == group]

    async def _may_ambush(self: Any, player: str, npc_ids: Any) -> list[str]:
        """Which of these may come upon him unasked in a pack: open groups only, never a boss, and no pack for a
        recruit or somebody who keeps losing."""
        r = self._rank(player)
        groups = set(open_groups(r.level, await self.player_power(player))) - {"boss"}
        fit = [n for n in npc_ids if n in self.roaming_cfgs and self._group_of(n) in groups]
        return fit[:1] if r.level == 0 or r.losses_in_a_row() >= 2 else fit

    # ------------------------------------------------------------------ a boss asks first

    async def _dare(self: Any, player: str, cfg: dict[str, Any]) -> None:
        self._new_question(player)
        self._boss_dares[player.lower()] = {"npc_id": cfg["id"], "at": time.time()}
        await self._say_from(cfg, player, "boss_dare")
        await self.rcon.system_notice(player, self._msg("boss_dare_how", npc=cfg["display_name"]), "gold")

    async def _say_from(self: Any, cfg: dict[str, Any], player: str, key: str, **values: Any) -> None:
        """Said to this player wherever the NPC stands: from afar, or after it is gone."""
        await self.rcon.npc_say(
            player, cfg["display_name"], cfg["title"], cfg["chat_color"], self._msg(key, player=player, **values), cfg["icon"],
            to_player=player, origin=sanitize_player(player), radius=8,
        )

    def _is_said_to(self: Any, message: str, npc_id: str) -> bool:
        """Without a tag it answers the open question; with one it must name that NPC."""
        tags = re.findall(r"@(\w+)", message.lower())
        return not tags or npc_id in tags or str(self.roaming_cfgs[npc_id].get("mc_name", npc_id)).lower() in tags

    def _is_for_npc(self: Any, player: str, message: str) -> bool:
        """The chat reaches everybody: with another player online a bare yes or no needs the NPC's name."""
        return "@" in message or not any(p.lower() != player.lower() for p in self.online_players)

    async def _answer_dare(self: Any, player: str, message: str) -> bool:
        dare = self._boss_dares.get(player.lower())
        if dare is None:
            return False
        if time.time() - dare["at"] > DARE_SEC or self._asked_last_at.get(player.lower(), 0.0) > dare["at"]:
            self._boss_dares.pop(player.lower(), None)
            return False
        if not self._is_said_to(message, dare["npc_id"]) or not (is_consent(message) or is_refusal(message)):
            return False
        if "accept" not in message.lower() and not self._is_for_npc(player, message):
            return False
        self._boss_dares.pop(player.lower(), None)
        cfg = self.roaming_cfgs[dare["npc_id"]]
        if is_refusal(message):
            await self._say_from(cfg, player, "boss_dare_refused")
            return True
        # He may have gone home since he was called: a Bell, an hour of peace or a rest protects him there as ever
        protected, reason = await self._is_player_protected_from_pvp_spawn(player, time.time())
        if protected or await self._is_player_near_bell(player, time.time()):
            why = "peace" if reason == "peace" else "bell" if not protected or reason.startswith("sanctuary_bell") else "rest"
            await self.rcon.system_notice(player, self._msg(f"boss_dare_{why}", npc=cfg["display_name"]), "yellow")
        elif await self.spawn_roaming_near_player(player, forced_id=dare["npc_id"], ignore_bell=False):
            await self._say_from(cfg, player, "boss_dare_taken")
        else:
            await self.rcon.system_notice(player, self._msg("boss_dare_no_ground", npc=cfg["display_name"]), "yellow")
        return True

    # ------------------------------------------------------------------ who gets what

    async def _judge_kill(
        self: Any, active: ActiveRoamingNpc, bot_name: str, killer: str | None, mode: str
    ) -> list[tuple[str, str, float]]:
        """The verdicts of this kill, without those the NPC had spared in this fight: they get nothing."""
        shares = self._fight_shares.pop(bot_name.lower(), None)
        if active.no_spoils:
            return []
        if not active.is_bandit:
            return kill_verdicts(None, killer, mode)
        verdicts = kill_verdicts(shares, killer, mode, together=self.together)
        out = []
        for p, portion, credit in verdicts:
            if await self._was_spared(active.npc_id, p):
                await self.rcon.system_notice(p, self._msg("spoils_spared", npc=active.display_name), "yellow")
                continue
            fair = await self._fair_share(active, p)
            if fair < 1.0:
                portion, credit = ("half", credit * fair) if fair >= 0.5 and portion != "little" else ("little", 0.0)
                active.overdressed.add(p.lower())
            out.append((p, portion, credit))
            # A pair is one meeting: it counts when nobody of it fights on
            if not active.trial_id and credit > 0.0 and not self._mates_of(active):
                await self.record_result(p, active.npc_id, credit * (1.0 - active.eased))
            if portion == "full":
                await self._return_ransom(p, active.npc_id)
        return out

    async def _fair_share(self: Any, active: ActiveRoamingNpc, player: str) -> float:
        """1 = he fought about as strong as the NPC was equipped for; less when he put on much better things for the fight."""
        if not active.built_for:
            return 1.0
        ratio = active.built_for / max(1.0, await self.player_power(player))
        return 1.0 if ratio >= 1.0 / HIDDEN_KIT else ratio

    async def _standing(self: Any, active: ActiveRoamingNpc, player: str) -> Standing:
        """What he fought this one with: never more than it was equipped for, so a better kit put on for the last blow earns
        nothing. And what the foe wore."""
        power, look = await self.player_power(player), self._armor_look(player)
        foe = armor_grade([Item(str(spec).partition("[")[0].removeprefix("minecraft:")) for spec in active.equipment.values()])
        return (min(power, active.built_for), min(look, active.built_look), foe) if active.built_for else (power, look, foe)

    async def _hint_better_kit(self: Any, active: ActiveRoamingNpc, player: str, standing: Standing) -> None:
        if holds_back(self.roaming_cfgs[active.npc_id], standing):
            key = f"kit_hint:{player.lower()}"
            if (await self.memory.check_cooldown(key))[0]:
                await self.memory.set_cooldown(key, 1800)
                await self.rcon.system_notice(player, self._msg("spoils_need_kit", npc=active.display_name), "yellow")

    async def _pay_helper(self: Any, active: ActiveRoamingNpc, player: str, portion: str) -> None:
        """Everybody beside the one who struck last: spoils of his own, straight into his hands."""
        if player.lower() in active.overdressed:
            await self.rcon.system_notice(player, self._msg("spoils_hidden_kit", npc=active.display_name), "yellow")
        rested = await self._farm_multiplier(player) if portion != "little" else 1.0
        part = PORTION[portion]
        p = sanitize_player(player)
        loot_pay, xp_pay = self._foe_pay(active)
        labels = []
        for item, count, label in roll_loot_drops(
            self.roaming_cfgs[active.npc_id], rested * part * loot_pay, basic_only=portion == "little", worn=active.equipment,
            standing=await self._standing(active, player),
        ):
            await self.rcon.command(f"give {p} {item} {count}")
            labels.append(label)
        xp = pvp_defeat_xp(active.tier, nemesis_rank=active.nemesis_rank, multiplier=rested * part * xp_pay)
        await self.rcon.command(f"xp add {p} {xp} points")
        if labels:
            await self.rcon.system_notice(player, self._msg("spoils_received", npc=active.display_name, items=", ".join(labels)), "green")
        else:
            await self.rcon.system_notice(player, self._msg("spoils_scraps", npc=active.display_name), "green")

    async def _farm_multiplier(self: Any, player: str) -> float:
        """Kills within 20 minutes of each other bring half the rare gear (D12)."""
        key = f"farm_loot:{player.lower()}"
        rested, _ = await self.memory.check_cooldown(key)
        await self.memory.set_cooldown(key, 1200)
        return 1.0 if rested else 0.5
