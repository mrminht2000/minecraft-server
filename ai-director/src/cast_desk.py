"""What some outlaws do besides fighting to the death: Rosalind asks for a duel first, Pip gives up, pairs travel
together, and Captain Thalassa races boats and shows the way to a shipwreck."""

from __future__ import annotations

import logging
import math
import random
import re
import time
from typing import TYPE_CHECKING, Any

from .guardrails import compass_direction, sanitize_player
from .loot_and_combat import pvp_defeat_xp, roll_loot_drops
from .rcon_client import QUIET_TAG
from .worker_chat import _clean, is_consent, is_declining, is_refusal, strip_tags

if TYPE_CHECKING:
    from .log_watcher import LogEvent
    from .world_director import ActiveRoamingNpc

log = logging.getLogger("mc1.cast")

OFFER_SEC = 60.0
SQUAD_CHANCE = 0.15
# how much of his strength alone each of two brings, from measured fights: only one of them is at close range at a time
PAIRS = {("garrett", "riven"): 0.71, ("riven", "vexia"): 0.90, ("sylas", "morrigan"): 0.63}
FIXED_PAIR_SHARE = 0.74  # Brute and Doc
PAIR_SHARE = 0.60
PRACTICE_PAIR = ("rosalind", "pip")  # nobody dies in it
WRECK_SEC = 1500.0
WRECK_REST_SEC = 1800
WRECK_NEAR = 40.0
LEAVING_SEC = 40.0  # the mod tells when somebody who gave up is out of sight; past this its line got lost
RACE_LOST_SEC = 240.0  # the mod ends every race after three minutes
RACE_PRIZE = (("minecraft:emerald", 6), ("minecraft:prismarine_crystals", 4), ("minecraft:nautilus_shell", 1))

_RACE = re.compile(r"\b(?:rac(?:e|ing)|regatta|dua thuyen|dua ghe|dua voi)\b")
_TOLD = re.compile(r"\b(?:(?:i|we) (?:have |just |already )?(?:found|saw|won|lost|raced|love|like|hate)|yesterday|last (?:race|night|time)|horses?|human race|hom qua|da (?:thang|thua|tim thay)|(?:tim|nhin) thay)\b")
_WRECK = re.compile(r"\b(?:ship ?wrecks?|wrecks?|sunken ships?|tau dam|xac tau|thuyen dam)\b")


def _today() -> str:
    return time.strftime("%Y%m%d", time.gmtime())


class CastMixin:
    def _init_cast(self: Any) -> None:
        self._offers: dict[str, dict[str, Any]] = {}  # player -> a duel or a race he was asked for
        self._wrecks: dict[str, dict[str, Any]] = {}  # player -> the wreck he is on his way to

    async def _first_win_today(self: Any, npc_id: str, player: str) -> bool:
        """True once a day; for the NPCs that pay only then."""
        key = f"daily_win:{npc_id}:{player.lower()}"
        if await self.memory.get_kv(key) == _today():
            return False
        await self.memory.set_kv(key, _today())
        return True

    async def _cast_arrives(self: Any, active: ActiveRoamingNpc) -> None:
        """What the mod has to know about him, right after he was attached."""
        cfg = self.roaming_cfgs[active.npc_id]
        if active.spar_player:
            return
        if cfg.get("yields_at"):
            await self.rcon.command(f"humanai yield {active.mc_name} {int(cfg['yields_at'])}")
        if cfg.get("offers_duel"):
            await self.rcon.command(f"humanai peaceful {active.mc_name} true")

    # ------------------------------------------------------------------ pairs

    async def _partner_for(self: Any, player: str, npc_id: str, called: bool = False) -> str:
        """Who comes along with this NPC: always for Brute, sometimes for a few others, never for a beginner or when somebody
        `called` this one NPC."""
        partner = str(self.roaming_cfgs[npc_id].get("partner") or "")
        if partner:
            return partner if partner in self.roaming_cfgs and partner not in self.active_roaming else ""
        r = self._rank(player)
        if called or r.level == 0 or r.losses_in_a_row() >= 2 or not self._can_spawn_roaming(99, npc_needed=2) or random.random() >= SQUAD_CHANCE:
            return ""
        mates = [b if a == npc_id else a for a, b in PAIRS if npc_id in (a, b)]
        if npc_id == PRACTICE_PAIR[0]:
            mates.append(PRACTICE_PAIR[1])
        return random.choice(await self._may_ambush(player, [m for m in mates if m not in self.active_roaming]) or [""])

    @staticmethod
    def _pair_share(a: str, b: str) -> float:
        return PAIRS.get((a, b)) or PAIRS.get((b, a)) or (FIXED_PAIR_SHARE if "brute" in (a, b) else PAIR_SHARE)

    def _mates_of(self: Any, active: ActiveRoamingNpc) -> list[ActiveRoamingNpc]:
        """Who still fights at his side, of a pair."""
        return [a for a in self.active_roaming.values() if a is not active and active.squad_id.startswith("duo_")
                and a.squad_id == active.squad_id and a.stance != "leaving"]

    async def _mate_falls(self: Any, active: ActiveRoamingNpc) -> None:
        for mate in self._mates_of(active):
            cfg = self.roaming_cfgs[mate.npc_id]
            ending = cfg.get("mate_falls")
            if ending not in {"flee", "surrender"}:
                continue
            mate.stance, mate.last_interaction, mate.no_spoils = "leaving", time.time(), True
            await self.rcon.command(f"humanai endfight {mate.mc_name} {'surrender' if ending == 'surrender' else 'fled'}")
            line = self._pick_variant(mate.npc_id, "surrender_line", cfg.get("surrender_line")) if ending == "surrender" else self._msg("mate_flees")
            await self.rcon.npc_say(
                "@a", mate.display_name, cfg["title"], cfg["chat_color"], line, cfg["icon"],
                origin=mate.mc_name, radius=32, bubble_host=mate.mc_name, ambient=True,
            )

    async def _gave_up(self: Any, active: ActiveRoamingNpc) -> None:
        active.stance, active.last_interaction = "leaving", time.time()

    # ------------------------------------------------------------------ a duel by agreement

    async def _make_offer(self: Any, active: ActiveRoamingNpc, player: str) -> None:
        """Right after her greeting. A player who wants quiet is not asked."""
        cfg, low = self.roaming_cfgs[active.npc_id], player.lower()
        if active.npc_id == "thalassa":
            if active.stance != "warning" or not await self._is_in_boat(player):
                return
            kind = "race"
        elif cfg.get("offers_duel") and not active.spar_player and not active.offered:
            kind = "duel"
        else:
            return
        if "failed" in (await self.rcon.command(f"execute if entity @a[name={sanitize_player(player)},tag=!{QUIET_TAG}]") or ""):
            return
        active.offered = player
        self._new_question(player)
        self._offers[low] = {"kind": kind, "npc_id": active.npc_id, "at": time.time()}
        second = next((a.mc_name for a in self._mates_of(active)), "")
        key = "race_how" if kind == "race" else "duel_pair_how" if second else "duel_how"
        await self.rcon.system_notice(player, self._msg(key, npc=active.mc_name, name=second), "aqua", ambient=True)

    async def _answer_offer(self: Any, player: str, message: str) -> bool:
        offer = self._offers.get(player.lower())
        if offer is None:
            return False
        active = self.active_roaming.get(offer["npc_id"])
        if active is None or time.time() - offer["at"] > OFFER_SEC or self._asked_last_at.get(player.lower(), 0.0) > offer["at"]:
            self._offers.pop(player.lower(), None)
            return False
        if offer["kind"] == "race" and active.stance in {"hostile", "leaving"}:  # too late for games
            self._offers.pop(player.lower(), None)
            return False
        named = active.npc_id in message.lower()
        no = is_declining(message) if named else is_refusal(message)  # "don't dig the ores" is for a worker
        if not self._is_said_to(message, active.npc_id) or not (no or is_consent(message)):
            return False
        if not self._is_for_npc(player, message):
            if not no:
                await self.rcon.system_notice(player, self._msg("yes_needs_name", npc=active.mc_name, target=active.npc_id), "yellow")
            return False
        self._offers.pop(player.lower(), None)
        if offer["kind"] == "race":
            if no:
                await self._cast_say(active, player, "race_declined")
            else:
                await self._start_race(player, active)
        elif no:
            await self._refused(active, player)
        else:
            await self._begin_duel(active, player)
        return True

    async def _cast_say(self: Any, active: ActiveRoamingNpc, player: str, key: str, **values: Any) -> None:
        cfg = self.roaming_cfgs[active.npc_id]
        lines = cfg.get(key)
        text = str(random.choice(lines)).format(player=player) if lines else self._msg(key, player=player, **values)
        await self.rcon.npc_say(
            player, active.display_name, cfg["title"], cfg["chat_color"], text, cfg["icon"],
            to_player=player, origin=active.mc_name, radius=40, bubble_host=active.mc_name,
        )

    async def _refused(self: Any, active: ActiveRoamingNpc, player: str) -> None:
        await self._cast_say(active, player, "duel_refused")
        for a in (active, *self._mates_of(active)):
            self.active_roaming.pop(a.npc_id, None)
            await self._despawn_roaming(a)

    async def _begin_duel(self: Any, active: ActiveRoamingNpc, player: str) -> None:
        p = sanitize_player(player)
        if active.spar_player or self._spar_of(player) or self._trial_of(player) or self._brawl_of(player):
            return
        mates = self._mates_of(active)
        started = await self.rcon.command("humanai spar start " + " ".join([active.mc_name, p, *(m.mc_name for m in mates)]))
        if started != "SPAR_STARTED":
            await self.rcon.system_notice(player, self._spar_refusal(started), "yellow")
            self._offers[player.lower()] = {"kind": "duel", "npc_id": active.npc_id, "at": time.time()}  # she waits a little longer
            return
        await self.player_power(player)  # what he wears now counts for what he wins
        for a in (active, *mates):
            a.spar_player, a.fight_target, a.stance, a.spawned_at = p, p, "hostile", time.time()
        await self._cast_say(active, player, "duel_begins")

    async def _duel_ends(self: Any, active: ActiveRoamingNpc, result: str) -> None:
        """A duel by agreement counts for the rank like any fight, and her first defeat of a day pays."""
        party = (active, *self._mates_of(active))
        active = next((a for a in party if self.roaming_cfgs[a.npc_id].get("offers_duel")), active)  # it was hers to ask
        player, mates = active.spar_player, [a for a in party if a is not active]
        for a in (active, *mates):
            self.active_roaming.pop(a.npc_id, None)
        if result == "WON":
            await self._cast_say(active, player, "duel_won")
            fair = await self._fair_share(active, player)
            if fair >= 0.5:
                await self.record_result(player, active.npc_id, fair * (1.0 - active.eased))
            if fair < 1.0:
                await self.rcon.system_notice(player, self._msg("spoils_hidden_kit", npc=active.display_name), "yellow")
            if await self._first_win_today(active.npc_id, player):
                await self._pay_duel(active, player, fair)
            else:
                await self.rcon.system_notice(player, self._msg("spoils_daily", npc=active.display_name), "yellow")
        elif result == "LOST":
            await self._cast_say(active, player, "duel_lost")
            await self.record_result(player, active.npc_id, 0.0)
        else:
            await self._cast_say(active, player, "spar_left")
        for a in (active, *mates):
            await self._despawn_roaming(a)

    async def _pay_duel(self: Any, active: ActiveRoamingNpc, player: str, fair: float) -> None:
        loot_pay, xp_pay = (v * fair for v in self._foe_pay(active))
        drops = roll_loot_drops(self.roaming_cfgs[active.npc_id], loot_pay, worn=None, standing=await self._standing(active, player))
        await self.memory.add_owed(sanitize_player(player), [(item, count) for item, count, _ in drops])
        await self._deliver_owed_items(player)
        await self.rcon.command(f"xp add {sanitize_player(player)} {pvp_defeat_xp(active.tier, multiplier=xp_pay)} points")
        if drops:
            await self.rcon.system_notice(
                player, self._msg("spoils_received", npc=active.display_name, items=", ".join(d[2] for d in drops)), "green")

    async def _tick_offers(self: Any, now: float) -> None:
        for low, offer in list(self._offers.items()):
            if now - offer["at"] <= OFFER_SEC:
                continue
            self._offers.pop(low, None)
            active = self.active_roaming.get(offer["npc_id"])
            if active and offer["kind"] == "duel" and not active.spar_player:
                await self._refused(active, active.offered or low)

    # ------------------------------------------------------------------ the captain's boats

    async def _is_in_boat(self: Any, player: str) -> bool:
        raw = await self.rcon.command(f"data get entity {sanitize_player(player)} RootVehicle.Entity.id")
        return bool(re.search(r'"minecraft:\w+_(?:boat|raft)"', raw or ""))

    async def _sea_talk(self: Any, player: str, active: ActiveRoamingNpc, message: str) -> bool:
        """Said to Thalassa: a race, or the way to a wreck."""
        if active.npc_id != "thalassa" or active.stance in {"hostile", "leaving"} or is_declining(message):
            return False
        plain = _clean(strip_tags(message))
        if _TOLD.search(plain):  # "I found a shipwreck", "do you race horses?": neither asks for one
            return False
        if _WRECK.search(plain):
            await self._show_wreck(player, active)
        elif _RACE.search(plain):
            await self._start_race(player, active)
        else:
            return False
        return True

    async def _start_race(self: Any, player: str, active: ActiveRoamingNpc) -> None:
        await self.rcon.command(f"humanai stance {active.mc_name} patrol")
        reply = await self.rcon.command(f"humanai race start {active.mc_name} {sanitize_player(player)}")
        if reply.startswith("RACE_STARTED"):
            active.stance, active.last_interaction = "racing", time.time()
            await self._cast_say(active, player, "race_begins")
            return
        active.stance = "friendly"
        key = {"ERR no_boat": "race_no_boat", "ERR no_water": "race_no_water", "ERR in_combat": "spar_in_combat"}.get(reply, "race_unavailable")
        await self._cast_say(active, player, key)

    async def _on_race_end(self: Any, ev: LogEvent) -> None:
        bot_name, _, result = ev.text.partition("|")
        active = self._find_active_roaming_by_bot(bot_name)
        won = result == "WON"
        if active:
            active.stance, active.last_interaction = "friendly", time.time()  # she has had her fun
            await self._cast_say(active, ev.player, {"WON": "race_won", "LOST": "race_lost"}.get(result, "race_left"))
        key = f"daily_win:race:{ev.player.lower()}"
        if won and await self.memory.get_kv(key) != _today():
            await self.memory.add_owed(sanitize_player(ev.player), list(RACE_PRIZE), kv={key: _today()})
            await self._deliver_owed_items(ev.player)
            await self.rcon.system_notice(ev.player, self._msg("race_prize"), "green")
        elif won:
            await self.rcon.system_notice(ev.player, self._msg("race_prize_daily"), "yellow")

    async def _show_wreck(self: Any, player: str, active: ActiveRoamingNpc) -> None:
        rested, wait = await self.memory.check_cooldown(f"wreck:{player.lower()}")
        if not rested:
            await self._cast_say(active, player, "wreck_rest", time=f"{max(1, wait // 60)} minutes")
            return
        reply = await self.rcon.command(f"humanai wreck {sanitize_player(player)}")
        at = re.fullmatch(r"WRECK (-?\d+) (-?\d+)", reply or "")
        if not at:
            await self._cast_say(active, player, "wreck_later" if "cooldown" in reply or "slow" in reply else "wreck_unknown")
            return
        await self.memory.set_cooldown(f"wreck:{player.lower()}", WRECK_REST_SEC)
        x, z = int(at[1]), int(at[2])
        self._wrecks[player.lower()] = {"player": player, "x": x, "z": z, "until": time.time() + WRECK_SEC}
        await self.memory.set_kv("wrecks", self._wrecks)
        pos = await self.get_player_pos(player)
        dist, way = (int(math.hypot(x - pos[0], z - pos[2])), compass_direction(x - pos[0], z - pos[2])) if pos else (0, "")
        await self._cast_say(active, player, "wreck_told", dir=way, dist=dist)
        active.stance = "friendly"

    async def _tick_wrecks(self: Any, now: float) -> None:
        """Keeps the way before his eyes; at the wreck the captain waits for him."""
        for low, w in list(self._wrecks.items()):
            pos = self.player_positions.get(w["player"])
            if now > w["until"]:
                self._wrecks.pop(low, None)
                await self.memory.set_kv("wrecks", self._wrecks)
                continue
            if w["player"] not in self.online_players or not pos or pos[3] != "minecraft:overworld":
                continue
            dx, dz = w["x"] - pos[0], w["z"] - pos[2]
            dist = math.hypot(dx, dz)
            if dist > WRECK_NEAR:
                await self.rcon.action_bar(w["player"], self._msg("wreck_way", dir=compass_direction(dx, dz), dist=int(dist)), "aqua")
                continue
            self._wrecks.pop(low, None)
            await self.memory.set_kv("wrecks", self._wrecks)
            await self.rcon.system_notice(w["player"], self._msg("wreck_reached"), "aqua")
            protected, _ = await self._is_player_protected_from_pvp_spawn(w["player"], now)
            there = self.active_roaming.get("thalassa")
            if protected or not await self._may_ambush(w["player"], ["thalassa"]) or await self._is_player_near_bell(w["player"], now) or (
                    there and there.stance not in {"friendly", "warning"}):
                continue
            if there:
                self.active_roaming.pop("thalassa", None)
                await self._despawn_roaming(there)
            if await self.spawn_roaming_near_player(w["player"], forced_id="thalassa", ignore_bell=False):
                await self._cast_say(self.active_roaming["thalassa"], w["player"], "wreck_duel")
