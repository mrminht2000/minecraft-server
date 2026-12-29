"""Mercy for beginners, and the ransom it costs.

The mod stops the blow only of an NPC that promised mercy (`humanai mercy arm`), then waits: the director asks for up
to 8 Emeralds or one good item. An item taken this way is written down with all its data and comes back when that NPC
is beaten. A tag on the player goes into the same file as his inventory, so after a crash it tells whether the server
still knows that the item was taken or given back.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .combat_power import Item, parse_items, weapon_dps
from .guardrails import sanitize_player
from .purchase_ledger import npc_purchase, transfer_purchase
from .worker_chat import _clean, is_consent, is_declining, is_refusal, strip_tags

if TYPE_CHECKING:
    from .log_watcher import LogEvent
    from .world_director import ActiveRoamingNpc

log = logging.getLogger("mc1.mercy")

ANSWER_SEC = 15.0
MAX_RANSOM = 8
WEAK_SHARE = 0.70  # weaker than this share of the NPC: mercy also after the first rank
FIGHT_SEC = 900.0  # a spared player gets nothing from this NPC for so long: it is still the same fight
BETRAYED_SEC = 3 * 86400.0
KEEP_GIVEN_SEC = 600.0  # the server saves every 5 minutes; until then a crash may undo the return

_GIVE = re.compile(r"^(?:here|take|give|pay|i (?:will )?(?:give|pay)|fine|dua|tra|cam lay|lay di)\b")
_REFUSE = re.compile(r"^(?:never|refuse|i refuse|fight|come on|tu choi|khong bao gio|danh)\b")
# What goes into a command again unchanged. An item with anything else (a name, contents, a book's text) is never asked.
_PLAIN_DATA = {f"minecraft:{c}" for c in ("enchantments", "stored_enchantments", "damage", "repair_cost", "trim", "potion_contents")}
_WORTH = {"golden_apple": 45, "diamond": 40, "ender_pearl": 15, "gold_ingot": 10, "iron_ingot": 5}
_GEAR = re.compile(r"^(diamond|iron|golden)_(?:sword|axe|pickaxe|shovel|spear|helmet|chestplate|leggings|boots)$")
_GEAR_WORTH = {"diamond": 50, "iron": 20, "golden": 12}


def item_spec(text: str) -> str | None:
    """`{count: 1, components: {...}, id: "minecraft:x"}` as a command names it: `minecraft:x[a=1,b={...}]`.
    None when it holds data that would not survive, or that a player wrote."""
    item = re.search(r'\bid:\s*"(minecraft:[a-z0-9_]+)"', text)
    start = re.search(r"\bcomponents:\s*\{", text)
    if not item:
        return None
    if not start:
        return item[1]
    entries, buf, depth = [], "", 0
    for tok in re.findall(r'"(?:\\.|[^"\\])*"|\S', text[start.end():]):
        if tok in "}]" and depth == 0:
            break
        depth += (tok in "{[") - (tok in "}]")
        if tok[0] == '"' and not re.fullmatch(r'"[a-z0-9_.:/-]+"', tok):
            return None
        if tok == "," and depth == 0:
            entries.append(buf)
            buf = ""
        else:
            buf += tok
    parts = []
    for entry in filter(None, [*entries, buf]):
        m = re.fullmatch(r'"?(minecraft:[a-z_]+)"?:(.+)', entry)
        if not m or m[1] not in _PLAIN_DATA:
            return None
        parts.append(f"{m[1]}={m[2]}")
    return f"{item[1]}[{','.join(parts)}]" if parts else item[1]


def _worth(it: Item) -> int:
    gear = _GEAR.match(it.id)
    return _GEAR_WORTH[gear[1]] + 5 * sum(it.enchants.values()) if gear else _WORTH.get(it.id, 0)


def ransom_item(inventory: str, held_slot: int | None) -> tuple[str, str] | None:
    """(item for the command, its name) of the best item he can spare. Never what he wears or holds, his best weapon, a
    named or written thing, a box with something in it, nor anything too dear to lose (netherite, elytra, totem)."""
    everything = parse_items(inventory, 1)
    hotbar = [i for i in everything if i.slot is not None and 0 <= i.slot <= 8]
    best_weapon = max((i for i in hotbar if weapon_dps(i.id, i.enchants)), key=lambda i: weapon_dps(i.id, i.enchants), default=None)
    protected, free = set(), []
    for it in everything:
        spec = item_spec(it.text)
        in_hand = it in hotbar if held_slot is None else it.slot == held_slot
        if spec is None or in_hand or it is best_weapon or it.slot is None or not 0 <= it.slot <= 35:
            protected.add(it.id)
        elif _worth(it):
            free.append((_worth(it), spec, it.id))
    # `clear` takes the first match: with a protected one of the same kind it could take that
    free = [f for f in free if f[2] not in protected]
    if not free:
        return None
    _, spec, name = max(free)
    return spec, name.replace("_", " ")


@dataclass
class Mercy:
    npc_id: str
    npc_ids: set[str]  # it and whoever fought at its side
    emeralds: int = 0
    item: str = ""
    label: str = ""
    asked: bool = False  # the answer is still open
    timer: asyncio.Task[None] | None = field(default=None, repr=False)


def _held_key(player: str) -> str:
    return f"pvp_ransom:{player.lower()}"


def _tag(token: str) -> str:
    return f"mc1_ransom_{token}"


class MercyMixin:
    def _init_mercy(self: Any) -> None:
        self._mercies: dict[str, Mercy] = {}  # by player, until the NPC is gone or fights again
        self._ransoms_checked: set[str] = set()
        self._ransom_lock = asyncio.Lock()

    # ------------------------------------------------------------------ the promise

    async def _promise_mercy(self: Any, active: ActiveRoamingNpc, player: str) -> None:
        """Tell the mod whom this NPC would spare. Never a boss, a trial or a practice duel."""
        group, low = self._group_of(active.npc_id), player.lower()
        if not group or group == "boss" or active.trial_id or active.spar_player or active.is_companion or low in active.mercy_asked:
            return
        active.mercy_asked.add(low)
        if group in self._rank(player).beaten:
            return
        if self.player_rank(player) > 0 and not (active.power and await self.player_power(player) < WEAK_SHARE * active.power):
            return
        spared_at, never_until = await self.memory.get_mercy(active.npc_id, player)
        now = time.time()
        if now < never_until or (spared_at and time.strftime("%Y%m%d", time.gmtime(spared_at)) == time.strftime("%Y%m%d", time.gmtime(now))):
            return
        await self.rcon.command(f"humanai mercy arm {active.mc_name} {sanitize_player(player)}")

    async def _was_spared(self: Any, npc_id: str, player: str) -> bool:
        return time.time() - (await self.memory.get_mercy(npc_id, player))[0] < FIGHT_SEC

    def _npc_shows_mercy(self: Any, npc_id: str) -> bool:
        return any(npc_id in m.npc_ids for m in self._mercies.values())

    # ------------------------------------------------------------------ the talk

    async def _on_mercy(self: Any, ev: LogEvent) -> None:
        bot_name, _, what = ev.text.partition("|")
        low, active = ev.player.lower(), self._find_active_roaming_by_bot(bot_name)
        if what == "SPARES":
            await self._spare(ev.player, active)
            return
        m = self._mercies.pop(low, None)
        if m and m.timer:
            m.timer.cancel()
        if active is None:
            return
        if what == "MERCY_REFUSED":
            await self._mercy_say(active, ev.player, "mercy_refused")
        elif what == "MERCY_BETRAYED":
            await self.memory.set_mercy(active.npc_id, ev.player, never_until=time.time() + BETRAYED_SEC)
            await self._mercy_say(active, ev.player, "mercy_betrayed")

    async def _spare(self: Any, player: str, active: ActiveRoamingNpc | None) -> None:
        if active is None:
            await self.rcon.command(f"humanai mercy leave {sanitize_player(player)}")
            return
        await self.memory.set_mercy(active.npc_id, player, spared_at=time.time())
        at_its_side = {
            a.npc_id for a in self.active_roaming.values()
            if not a.is_companion and (a is active or (active.squad_id and a.squad_id == active.squad_id)
                                       or (a.stance == "hostile" and a.fight_target.lower() == player.lower()))
        }
        m = self._mercies[player.lower()] = Mercy(active.npc_id, at_its_side)
        self.combat_barks.clear_fight(active.npc_id, player, active.squad_id)
        m.emeralds = min(MAX_RANSOM, await self._emeralds_of(player))
        if not m.emeralds and (good := await self._spare_item(player)):
            m.item, m.label = good
        if not m.emeralds and not m.item:
            await self._mercy_say(active, player, "mercy_empty")
            await self._part(player, m)
            return
        self._new_question(player)
        m.asked = True
        price = f"{m.emeralds} Emerald{'s' if m.emeralds > 1 else ''}" if m.emeralds else f"your {m.label}"
        await self._mercy_say(active, player, "mercy_ask", price=price)
        await self.rcon.system_notice(player, self._msg("mercy_how", price=price), "gold")
        m.timer = asyncio.create_task(self._ransom_silence(player, m))

    async def _answer_ransom(self: Any, player: str, message: str) -> bool:
        m = self._mercies.get(player.lower())
        if m is None or not m.asked or not self._is_said_to(message, m.npc_id):
            return False
        plain = _clean(strip_tags(message))
        if (is_consent(message) or is_refusal(message)) and not self._is_for_npc(player, message):
            return False  # a plain yes or no may be for somebody else in the chat; 'give' and 'refuse' are not
        gives = is_consent(message) or bool(_GIVE.match(plain))
        if is_declining(message) or _REFUSE.match(plain):
            gives = False
        elif not gives:
            return False
        m.asked = False
        if m.timer:
            m.timer.cancel()
        active = self.active_roaming.get(m.npc_id)
        if gives and await self._take_ransom(player, m):
            if active:
                await self._mercy_say(active, player, "mercy_paid_item" if m.item else "mercy_paid")
            await self._part(player, m)
            return True
        self._mercies.pop(player.lower(), None)
        if active:
            await self._mercy_say(active, player, "mercy_cheated" if gives else "mercy_refused")
        await self.rcon.command(f"humanai mercy fight {sanitize_player(player)}")
        return True

    async def _ransom_silence(self: Any, player: str, m: Mercy) -> None:
        await asyncio.sleep(ANSWER_SEC)
        if not m.asked:
            return
        m.asked = False
        try:
            taken = bool(m.emeralds) and await self._take_ransom(player, m)
            if active := self.active_roaming.get(m.npc_id):
                await self._mercy_say(active, player, "mercy_silence_paid" if taken else "mercy_silence")
        except Exception as exc:  # noqa: BLE001
            log.warning("Ransom of %s not settled: %s", player, exc)
        await self._part(player, m)

    async def _end_ransom_talk(self: Any, player: str, *, counted: bool = False) -> None:
        """He died of something else or left the realm while the NPC waited: nothing is taken any more.
        `counted`: his defeat is written down elsewhere."""
        m = self._mercies.get(player.lower())
        if m is None or not m.asked:
            return
        m.asked = False
        if m.timer:
            m.timer.cancel()
        if counted:
            await self.rcon.command(f"humanai mercy leave {sanitize_player(player)}")
        else:
            await self._part(player, m)

    async def _part(self: Any, player: str, m: Mercy) -> None:
        """He lives and the NPC leaves: a lost fight, and the same quiet time as after a death."""
        await self.rcon.command(f"humanai mercy leave {sanitize_player(player)}")
        self.post_death_grace_until[player.lower()] = time.time() + FIGHT_SEC
        await self.record_result(player, m.npc_id, 0.0)

    async def _mercy_say(self: Any, active: ActiveRoamingNpc, player: str, key: str, **values: Any) -> None:
        cfg = self.roaming_cfgs[active.npc_id]
        await self.rcon.npc_say(
            player, active.display_name, cfg["title"], cfg["chat_color"], self._msg(key, player=player, **values), cfg["icon"],
            to_player=player, origin=active.mc_name, radius=32, bubble_host=active.mc_name,
        )

    def _forget_mercies(self: Any) -> None:
        """The NPC is gone, whichever way."""
        for low, m in list(self._mercies.items()):
            if not m.asked and not m.npc_ids & set(self.active_roaming):
                self._mercies.pop(low, None)

    # ------------------------------------------------------------------ the ransom

    async def _emeralds_of(self: Any, player: str) -> int:
        p = sanitize_player(player)
        return (await self.guardrails._count_item(p, "minecraft:emerald")
                + 9 * await self.guardrails._count_item(p, "minecraft:emerald_block"))

    async def _spare_item(self: Any, player: str) -> tuple[str, str] | None:
        p = sanitize_player(player)
        slot = re.search(r"entity data:\s*(\d)\b", await self.rcon.command(f"data get entity {p} SelectedItemSlot") or "")
        return ransom_item(await self.rcon.command(f"data get entity {p} Inventory") or "", int(slot[1]) if slot else None)

    async def _take_ransom(self: Any, player: str, m: Mercy) -> bool:
        async with self._ransom_lock:
            if m.emeralds:
                return await self._take_ransom_emeralds(player, m.emeralds)
            good = await self._spare_item(player)  # he had time to put it on or into his hand
            return good is not None and good[0] == m.item and await self._take_ransom_item(player, m)

    @npc_purchase
    async def _take_ransom_emeralds(self: Any, player: str, amount: int) -> bool:
        return await self._take_emeralds_or_blocks(player, amount)

    @npc_purchase
    async def _take_ransom_item(self: Any, player: str, m: Mercy) -> bool:
        p, token = sanitize_player(player), self.memory.new_token()
        await self.rcon.command(f"tag {p} add {_tag(token)}")
        if not await self.guardrails.take_item(p, m.item, 1):
            await self.rcon.command(f"tag {p} remove {_tag(token)}")
            return False
        held = await self.memory.get_kv(_held_key(player), {})
        held[token] = {"npc_id": m.npc_id, "item": m.item, "label": m.label, "give": "", "at": time.time()}
        await transfer_purchase(self, kv={_held_key(player): held})
        return True

    async def _return_ransom(self: Any, player: str, npc_id: str) -> None:
        """He beat the NPC that holds his things."""
        async with self._ransom_lock:
            held = await self.memory.get_kv(_held_key(player), {})
            due = [r for r in held.values() if r["npc_id"] == npc_id and not r["give"]]
            if not due:
                return
            for r in due:
                r["give"], r["at"] = self.memory.new_token(), time.time()
            await self.memory.set_kv(_held_key(player), held)
        await self.rcon.system_notice(
            player, self._msg("ransom_returned", items=", ".join(r["label"] for r in due),
                              npc=self.roaming_cfgs[npc_id]["display_name"]), "gold")
        await self._check_ransoms(player)

    async def _tick_ransoms(self: Any) -> None:
        """Once after somebody joined (or either side was restarted), and again while something could not be given."""
        self._ransoms_checked &= {p.lower() for p in self.online_players}
        for player in [p for p in self.online_players if p.lower() not in self._ransoms_checked]:
            await self._check_ransoms(player)

    async def _check_ransoms(self: Any, player: str) -> None:
        """Bring the ledger and the player's file together. His tag stands for "the item is away"."""
        p, low = sanitize_player(player), player.lower()
        async with self._ransom_lock:
            held = await self.memory.get_kv(_held_key(player), {})
            if not held:
                self._ransoms_checked.add(low)
                return
            reply = await self.rcon.command(f"tag {p} list")
            if "tag" not in (reply or ""):
                return  # not there yet
            settled = True
            for token, r in list(held.items()):
                away = _tag(token) in reply
                if r["give"] and away:
                    given, _ = await self._run_once(r["give"], f"give {p} {r['item']} 1")
                    if given:
                        await self.rcon.command(f"tag {p} remove {_tag(token)}")
                    else:
                        settled = False
                        if given == 0:
                            await self._forget_ledger_tokens(r["give"])
                            r["give"] = self.memory.new_token()
                elif not away and (not r["give"] or time.time() - r["at"] > KEEP_GIVEN_SEC):
                    # given back and saved; or the server fell before it had saved the loss, so he still has it
                    held.pop(token)
                    if r["give"]:
                        await self._forget_ledger_tokens(r["give"])
            await self.memory.set_kv(_held_key(player), held)
            if settled:
                self._ransoms_checked.add(low)
