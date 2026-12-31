"""Bounded paid-operation compensation, never an exemption from NPC generation fencing.

Inventory command intents are durable before dispatch; Minecraft result tokens resolve
lost replies. Interrupted operations conservatively refund net debits, never replay a
service/spawn. A service which succeeded just before an unrelated error may be free.
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import re

from .memory_store import await_owned_write
from .rcon_client import PLAYER_NAME, RconError
from .spawn_toggle import npc_maintenance, npc_operation

_current = contextvars.ContextVar("npc_purchase", default=None)
_ITEM = re.compile(rf"^(clear|give) ({PLAYER_NAME}) (\S+) ([0-9]+)$")
_PREFIX = "npc_purchase:"


def current_purchase():
    purchase = _current.get()
    return purchase if purchase is not None and purchase.task is asyncio.current_task() and not purchase.closed else None


class Purchase:
    def __init__(self, owner, key=None, record=None):
        self.owner = owner
        self.memory, self.rcon = owner.memory, owner.rcon
        self.key = key or _PREFIX + self.memory.new_token()
        self.record = record or {"commands": []}
        self.task = asyncio.current_task()
        self.closed = False

    def committed(self):
        self.closed = True

    async def command(self, command, dispatch):
        match = _ITEM.fullmatch(command)
        if not match or int(match[4]) == 0:
            return await dispatch(command)
        kind, player, item, count = match.groups()
        entry = dict(kind=kind, player=player, item=item, count=int(count), token=self.memory.new_token(), result=None)
        self.record["commands"].append(entry)
        await self.memory.set_kv(self.key, self.record)  # before any inventory can change
        token = entry["token"]
        reply = await dispatch(f"execute unless data storage mc1:ledger {token} store result storage mc1:ledger {token} int 1 run {command}")
        removed = re.search(r"Removed ([0-9]+)", reply or "")
        given = re.search(r"Gave ([0-9]+)", reply or "")
        if kind == "clear" and removed:
            entry["result"] = int(removed[1])
        elif kind == "give" and given:
            entry["result"] = 1  # vanilla give result counts recipients, not items
        else:
            entry["result"] = await self.result(token)
        await self.memory.set_kv(self.key, self.record)
        if entry["result"] is None:
            raise RconError("Purchase inventory outcome unknown; settlement pending")
        if kind == "give" and not entry["result"]:
            raise RconError("Purchase delivery rejected; compensation retained")
        return reply

    async def result(self, token):
        # Resolve/void only an already-journaled command, never issue its debit again.
        with npc_maintenance():
            try:
                path = f"storage mc1:ledger {token}"
                await self.rcon.command(f"execute unless data {path} run data modify {path} set value 0")
                reply = await self.rcon.command(f"data get {path}")
            except Exception:
                return None
        match = re.search(r"contents: ([0-9]+)", reply or "")
        return int(match[1]) if match else None

    async def finish(self, *, refund=False, kv=None):
        if self.closed:
            return
        balances = {}
        for entry in self.record["commands"]:
            result = entry["result"]
            if result is None:
                result = await self.result(entry["token"])
                if result is None:
                    raise RconError("Purchase inventory outcome unknown; settlement pending")
                entry["result"] = result
            if refund:
                item = entry["item"]  # with its data: what comes back is the same thing
                quantity = result if entry["kind"] == "clear" else -(entry["count"] if result else 0)
                # Returning blocks after change was delivered would mint money.
                if item == "minecraft:emerald_block":
                    item, quantity = "minecraft:emerald", quantity * 9
                key = entry["player"], item
                balances[key] = balances.get(key, 0) + quantity
        refunds = [(player, item, count) for (player, item), count in balances.items() if count > 0]
        if self.record["commands"] or kv:
            await await_owned_write(self.memory.finish_purchase(self.key, refunds, kv=kv, committed=self.committed))
        self.closed = True
        # Tokens are removed only after the claim-to-owed/contract transfer committed.
        with npc_maintenance():
            for entry in self.record["commands"]:
                try:
                    await self.rcon.command(f"data remove storage mc1:ledger {entry['token']}")
                except BaseException:
                    break  # finalized already; harmless orphan token; never retry the inventory command


def npc_purchase(fn):
    """Journal a complete paid operation; no command is granted extra permission."""
    @functools.wraps(fn)
    async def run(self, *args, **kwargs):
        if current_purchase() is not None:
            return await fn(self, *args, **kwargs)
        director = getattr(self.rcon, "purchase_owner", None)
        if director is None:  # standalone guardrail fixtures without the director facade
            return await fn(self, *args, **kwargs)

        @npc_operation
        async def admitted(owner):
            purchase = Purchase(owner)
            owner._purchase_keys.add(purchase.key)
            token = _current.set(purchase)
            try:
                value = await fn(self, *args, **kwargs)
                success = value[0] if isinstance(value, tuple) else getattr(value, "executed", value)
                await purchase.finish(refund=not bool(success))
                return value
            except BaseException:
                # Keep a durable claim if resolution/storage is unavailable. ON recovery
                # must resolve it before acknowledging, including after Python restart.
                try:
                    await purchase.finish(refund=True)
                except BaseException:
                    pass
                raise
            finally:
                _current.reset(token)
                owner._purchase_keys.discard(purchase.key)
        return await admitted(director)
    return run


def purchase_handoff_committed():
    """Includes a closed purchase: cancellation must not undo its receiving runtime state."""
    purchase = _current.get()
    return purchase is not None and purchase.task is asyncio.current_task() and purchase.closed


async def transfer_purchase(owner, *, kv):
    """Atomically hand a debit to a durable contract/quest; its existing settlement owns it."""
    purchase = current_purchase()
    if purchase is not None:
        await purchase.finish(kv=kv)
    else:
        await owner.memory.add_owed("", [], kv=kv)


async def refund_purchase(owner, *, kv=None):
    purchase = current_purchase()
    if purchase is None or not purchase.record["commands"]:
        return False
    await purchase.finish(refund=True, kv=kv)
    return True


async def settle_purchases(owner):
    async with owner._purchase_recovery_lock:
        for key, record in await owner.memory.get_purchase_claims():
            if key not in owner._purchase_keys:
                await Purchase(owner, key, record).finish(refund=True)
