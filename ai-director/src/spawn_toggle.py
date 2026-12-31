"""Global NPC suppression. Java owns durable mode; Python owns its contract settlement.

The operation lock serializes toggle with spawning/hiring, while generation fencing also
rejects delayed detached tasks. No removal or restore is performed by name-based selectors.
"""
from __future__ import annotations

import asyncio
import contextvars
import functools
import logging
import re
import time
from contextlib import contextmanager

from .rcon_client import AsyncRconClient, RconError, is_readonly_command

log = logging.getLogger("mc1.spawn_toggle")

npc_generation = contextvars.ContextVar("npc_generation", default=None)
_maintenance = contextvars.ContextVar("npc_maintenance", default=False)
_MODE = re.compile(r"^SPAWNMODE (on|off) epoch=([0-9]+) pending=(true|false) healthy=(true|false)$")


@contextmanager
def npc_maintenance():
    """Only for existing refund/ledger settlement, never for spawn or hire operations."""
    token = _maintenance.set(True)
    try:
        yield
    finally:
        _maintenance.reset(token)


def npc_accounting(*, refund=False):
    """Finish a bounded item-only transaction after ON; never wrap spawning/work starts.

    New payments check the current generation before admission. Once admitted, the
    existing helper must finish its change/partial-refund sequence while settlement
    waits for its enclosing operation. Durable owed-item delivery is always allowed.
    """
    def decorate(fn):
        @functools.wraps(fn)
        async def run(self, *args, **kwargs):
            check = getattr(self.rcon, "check_payment_generation", None)
            if not refund and not _maintenance.get() and check is not None:
                check()
            with npc_maintenance():
                return await fn(self, *args, **kwargs)
        return run
    return decorate


def npc_operation(fn):
    """Concurrent operations; only settlement drains them. Toggle control never waits here."""
    @functools.wraps(fn)
    async def run(self, *args, **kwargs):
        task = asyncio.current_task()
        if task in self._npc_operations:
            return await fn(self, *args, **kwargs)
        message = str(args[1] if len(args) > 1 else kwargs.get("message", ""))
        if fn.__name__ == "handle_log_event":
            event = args[0] if args else kwargs.get("ev")
            message = getattr(event, "text", "") if getattr(event, "kind", None) == "chat" else ""
        toggle = fn.__name__ in {"handle_log_event", "_handle_chat", "_handle_spawn_toggle"} and message.strip().lower().split()[:1] == ["!spawntoggle"]
        if toggle:
            return await fn(self, *args, **kwargs)
        exclusive = fn.__name__ == "_settle_removed_population"
        previous = npc_generation.get()
        epoch = getattr(self.rcon, "npc_epoch", None)
        if not exclusive and previous is not None and epoch is not None and previous != epoch:
            # A stale child may be awaited by an active reader. Reject before waiting
            # for the writer, otherwise reader -> child -> writer -> reader deadlocks.
            raise RconError("NPC operation belongs to a removed population")
        async with self._npc_condition:
            while self._npc_writer is not None:
                await self._npc_condition.wait()
            if exclusive:
                self._npc_writer = task
                try:
                    while self._npc_operations:
                        await self._npc_condition.wait()
                except BaseException:
                    self._npc_writer = None
                    self._npc_condition.notify_all()
                    raise
            self._npc_operations.add(task)
        token = None
        try:
            previous = npc_generation.get()
            epoch = getattr(self.rcon, "npc_epoch", None)
            if previous is not None and epoch is not None and previous != epoch:
                raise RconError("NPC operation belongs to a removed population")
            token = npc_generation.set(epoch)
            return await fn(self, *args, **kwargs)
        finally:
            if token is not None:
                npc_generation.reset(token)
            async with self._npc_condition:
                self._npc_operations.discard(task)
                if self._npc_writer is task:
                    self._npc_writer = None
                self._npc_condition.notify_all()
    return run


class NpcCommandClient(AsyncRconClient):
    """Reuse every existing RCON helper, routing its mutations through the Java gate."""
    def __init__(self, raw):
        self.raw = raw
        self.npc_epoch = None
        self.npc_suppressed = False

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def check_payment_generation(self):
        epoch = npc_generation.get()
        if self.npc_suppressed or (epoch is not None and self.npc_epoch is not None and epoch != self.npc_epoch):
            raise RconError("NPC payment belongs to a removed population")

    async def command(self, cmd: str) -> str:
        from .purchase_ledger import current_purchase
        purchase = current_purchase()
        if purchase is not None:
            return await purchase.command(cmd, self._command)
        return await self._command(cmd)

    async def _command(self, cmd: str) -> str:
        control = cmd.startswith(("humanai spawntoggle ", "humanai spawnnames ", "humanai spawnack "))
        read_or_notice = is_readonly_command(cmd) or cmd.startswith(("tellraw ", "title ", "humanai afk ", "humanai notechat ", "gamerule players_sleeping_percentage "))
        if self.npc_epoch is not None and not control and not read_or_notice and not _maintenance.get():
            epoch = npc_generation.get()
            if epoch is None:
                epoch = self.npc_epoch
            cmd = f"humanai npccommand {epoch} {cmd}"
        reply = await self.raw.command(cmd)
        if "ERR NPC_" in (reply or ""):
            raise RconError(reply)
        return reply


class SpawnToggleMixin:
    def _init_spawn_toggle(self):
        self._spawn_toggle_lock = asyncio.Lock()
        self._spawn_capture_runtime = False
        self._purchase_keys = set()
        self._purchase_recovery_lock = asyncio.Lock()
        self._npc_condition = asyncio.Condition()
        self._npc_operations = set()
        self._npc_writer = None
        self._spawn_suppressed = False  # startup must handshake before any gameplay action
        self._spawn_known = False  # the server itself said on or off; otherwise NPCs only wait
        self._spawn_pending = False
        self._spawn_initialized = False
        self._spawn_needs_startup = False
        self._spawn_told_at: dict[str, float] = {}

    def _accept_spawn_status(self, reply: str):
        match = _MODE.fullmatch((reply or "").strip())
        self._spawn_known = bool(match and match[4] == "true")
        if not self._spawn_known:
            self._spawn_suppressed = True
            self.rcon.npc_suppressed = True
            raise RconError("Spawn mode unavailable/unhealthy; matching Java mod required: " + str(reply))
        self._spawn_suppressed = match[1] == "on"
        self.rcon.npc_suppressed = self._spawn_suppressed
        self._spawn_pending = match[3] == "true"
        self.rcon.npc_epoch = int(match[2])
        npc_generation.set(self.rcon.npc_epoch)
        return match

    async def _sync_spawn_mode(self):
        # The server mixes up replies when another RCON client asks in the same moment. It is only a question: ask again, or
        # everybody would hear for a while that all NPCs were sent away.
        self._spawn_known = False
        for _ in range(3):
            reply = await self.rcon.command("humanai spawntoggle status")
            if _MODE.fullmatch((reply or "").strip()):
                break
            await asyncio.sleep(0.1)
        self._accept_spawn_status(reply)
        if not self._spawn_initialized:
            # One name per command: the argument is a single vanilla "word", and a comma ends a word. A refused name
            # costs only that NPC (the mod brings the built-in names itself), never all of them.
            for name in sorted(self._managed_bot_names):
                reply = await self.rcon.raw.command(f"humanai spawnnames {name}")
                if reply != "NPC_NAMES_OK":
                    log.warning("The server refused the NPC name %s: %s", name, reply)
            from .purchase_ledger import settle_purchases
            await settle_purchases(self)
            self._spawn_initialized = True
        if self._spawn_suppressed:
            await self._settle_removed_population()

    @npc_operation
    async def _settle_removed_population(self):
        epoch = self.rcon.npc_epoch
        if self._spawn_capture_runtime:
            # Old paid operations have now drained; capture their final balances, not
            # a pre-fence snapshot. Startup settlement instead uses the saved records.
            await self._persist_active_companions()
            await self._persist_active_builders()
            self._spawn_capture_runtime = False
        from .purchase_ledger import settle_purchases
        await settle_purchases(self)
        # Resolve any interrupted Bram charge before dropping its hire metadata. Existing
        # ledger tokens distinguish started work from unused credit even after disconnect.
        self._builder_charges = dict(await self.memory.get_kv("bram_charges") or {})
        if not self.active_builders:  # after a restart only the saved contracts know of a refund still due
            await self._load_builders(True)
        with npc_maintenance():
            await self._settle_quest_takes()
            await self._settle_odette_credits()
            for entry in list(self._builder_charges.values()):
                await self._settle_builder_charge(entry)
            for owner_key, info in list(self.active_builders.items()):
                if "cancel" in info:
                    await self._settle_builder_cancel(owner_key, (await self._run_once(info["cancel"]))[0])
            for claim in list(await self.memory.get_kv("kestrel_claims") or []):
                await self._settle_kestrel_claim(claim)
            for claim in list(await self.memory.get_kv("cave_claims") or []):
                await self._settle_cave_claim(claim)
        if any(row["quest_id"] is not None for row in await self.memory.get_owed()):
            raise RconError("NPCs suppressed; interrupted quest payment settlement pending")
        if await self.memory.get_kv("kestrel_claims"):
            raise RconError("NPCs suppressed; interrupted Kestrel payment settlement pending")
        if await self.memory.get_kv("cave_claims"):
            raise RconError("NPCs suppressed; interrupted caving payment settlement pending")
        if self._builder_charges:
            raise RconError("NPCs suppressed; interrupted Bram payment settlement pending")
        if any("cancel" in info for info in self.active_builders.values()):
            raise RconError("NPCs suppressed; interrupted Bram refund settlement pending")
        await self.memory.cancel_spawn_contracts(epoch)
        self.active_roaming.clear()
        self.active_roles.clear()
        await self._park_trials()
        await self._park_brawls()
        self.active_world_event = None
        self._active_skirmish_pairs.clear()
        self._pending_hire_offers.clear()
        self._pending_worker_confirms.clear()
        self._builder_quotes.clear()
        self._letters.clear()
        self._residents.clear()
        self._quest_returns.clear()
        self._window_prices.clear()
        self.guardrails.pending_tethers.clear()
        await self.guardrails.cancel_pending_sky_vote()
        self.active_builders.clear()
        self.paused_companions.clear()
        self._active_workers.clear()
        self._worker_wake_queue.clear()
        self._odette_pending_offers.clear()
        self.priority_special_queue.clear()
        self._chat_sessions.clear()
        self._player_chat_buffer.clear()
        self.god_active = False
        self.god_summoner = None
        self.guards_despawn_at = 0.0
        if self._spawn_pending:
            self._accept_spawn_status(await self.rcon.command(f"humanai spawnack {epoch}"))
        with npc_maintenance():
            await self._deliver_owed_items()

    async def _tell_npcs_are_off(self, player: str) -> None:
        """Whoever calls an NPC in vain hears why, at most once a minute."""
        now = time.time()
        if now - self._spawn_told_at.get(player.lower(), 0.0) < 60.0:
            return
        self._spawn_told_at[player.lower()] = now
        switched_off = self._spawn_initialized and self._spawn_suppressed and self._spawn_known
        await self.rcon.system_notice(player, self._msg("npcs_switched_off" if switched_off else "npcs_not_ready"), "yellow")

    async def _handle_spawn_toggle(self, player: str, message: str):
        parts = message.lower().strip().split()
        if not parts or parts[0] != "!spawntoggle":
            return False
        mode = parts[1] if len(parts) == 2 else "toggle"
        if len(parts) > 2 or mode not in {"toggle", "on", "off", "status"}:
            await self.rcon.system_notice(player, "Usage: !spawntoggle [on|off|status] (ON = no NPCs)", "yellow")
            return True
        if mode != "status" and player.lower() not in {u.lower() for u in self.settings.ops_users}:
            await self.rcon.system_notice(player, "Only operators may change global NPC spawning.", "red")
            return True
        try:
            # Status is read-only: never acknowledge/cancel contracts merely to display it.
            if mode == "status":
                self._accept_spawn_status(await self.rcon.command("humanai spawntoggle status"))
            else:
                async with self._spawn_toggle_lock:
                    self._accept_spawn_status(await self.rcon.command("humanai spawntoggle status"))
                    if mode == "toggle":
                        mode = "off" if self._spawn_suppressed else "on"
                    if mode == "on":
                        if not self._spawn_suppressed:
                            self._spawn_capture_runtime = True
                        # Install durable Java suppression NOW, before draining LLM/paid
                        # operations. Their existing generation is fenced at the server.
                        self._spawn_suppressed = True
                        self.rcon.npc_suppressed = True
                        self._accept_spawn_status(await self.rcon.command("humanai spawntoggle on"))
                        await self._settle_removed_population()
                    else:
                        if self._spawn_suppressed:
                            await self._settle_removed_population()
                        self._accept_spawn_status(await self.rcon.command("humanai spawntoggle off"))
            note = ("ON — project NPCs removed; new NPC spawning blocked." if self._spawn_suppressed else
                    "OFF — normal future NPC spawning; removed NPCs are not restored.")
            if self._spawn_pending:
                note += " Settlement pending; OFF is blocked."
            await self.rcon.system_notice(player, note, "gold")
        except Exception as exc:
            # A lost response is unknown, not a reason to retry a toggle or claim success.
            self._spawn_suppressed = True
            self.rcon.npc_suppressed = True
            await self.rcon.system_notice(player, "Spawn toggle not confirmed; use !spawntoggle status. " + str(exc)[:180], "red")
        return True
