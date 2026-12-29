from __future__ import annotations

import asyncio
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

from src.spawn_toggle import npc_generation, npc_operation
from src.rcon_client import RconError
from src.world_director import WorldDirector
from tests.fakes import FakeRcon, make_director


class SpawnServer(FakeRcon):
    """Protocol fake: independent Java-owned mode survives director replacement."""
    def __init__(self):
        super().__init__()
        self.on = False
        self.epoch = 0
        self.pending = False
        self.fail = ""
        self.installed = asyncio.Event()
        self.live_npcs = {"Riven"}

    def status(self):
        return f"SPAWNMODE {'on' if self.on else 'off'} epoch={self.epoch} pending={str(self.pending).lower()} healthy=true"

    def _reply(self, cmd):
        if cmd.startswith("humanai npccommand "):
            self.log.append(cmd)
            _, _, epoch, inner = cmd.split(" ", 3)
            if self.on or int(epoch) != self.epoch:
                return "ERR NPC_SUPPRESSED_OR_STALE"
            return super()._reply(inner)
        if cmd.startswith("humanai spawn"):
            self.log.append(cmd)
            if cmd == self.fail:
                raise RconError("simulated transport failure")
            if cmd.startswith("humanai spawnnames "):
                words = cmd.split(" ")[2:]
                if len(words) != 1 or not re.fullmatch(r"[0-9A-Za-z_.+-]+", words[0]):  # what a vanilla "word" may hold
                    return "Expected whitespace to end one argument, but found trailing data"
                return "NPC_NAMES_OK"
            if cmd.startswith("humanai spawnack "):
                if int(cmd.split()[-1]) != self.epoch:
                    return "ERR NPC_SETTLEMENT"
                self.pending = False
                return self.status()
            mode = cmd.split()[-1]
            if mode == "off" and self.pending:
                return "ERR SPAWNMODE pending"
            if mode in {"on", "off"} and self.on != (mode == "on"):
                self.on = mode == "on"
                self.pending = self.on
                self.epoch += 1
                if self.on:
                    self.live_npcs.clear()
                    self.installed.set()
            return self.status()
        return super()._reply(cmd)


class SpawnToggleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server = SpawnServer()
        self.d, self.mem, _, _ = await make_director(Path(self.tmp.name), rcon=self.server)
        self.addAsyncCleanup(self.mem.close)
        # Tests deliberately do not invoke unrelated whitelist or skin/network setup.
        await self.d._sync_spawn_mode()
        npc_generation.set(None)

    async def test_every_name_reaches_the_server_and_a_refused_one_stops_nobody_else(self):
        sent = [c.split(" ", 2)[2] for c in self.server.log if c.startswith("humanai spawnnames ")]
        self.assertEqual(set(sent), self.d._managed_bot_names)
        self.assertFalse(self.d._spawn_suppressed)
        self.d._spawn_initialized = False
        original = self.server._reply
        self.server._reply = lambda c: "ERR NPC_NAMES" if c == "humanai spawnnames riven" else original(c)
        await self.d._sync_spawn_mode()
        self.assertTrue(self.d._spawn_initialized)
        self.assertFalse(self.d._spawn_suppressed)

    async def test_a_call_in_vain_is_explained_once(self):
        for ready, known, key in ((True, True, "npcs_switched_off"), (False, True, "npcs_not_ready"), (True, False, "npcs_not_ready")):
            self.server.log.clear()
            self.d._spawn_told_at.clear()
            self.d._spawn_suppressed, self.d._spawn_initialized, self.d._spawn_known = True, ready, known
            for line in ("@god are you there?", "@god hello", "good morning all"):
                await self.d._handle_chat("P01", line)
            self.assertEqual(sum(self.d._msg(key) in c for c in self.server.log), 1, key)

    async def test_an_unreadable_answer_is_not_an_operators_order(self):
        await self.d._sync_spawn_mode()
        original = self.server._reply
        self.server._reply = lambda c: "" if c == "humanai spawntoggle status" else original(c)
        with self.assertRaises(Exception):
            await self.d._sync_spawn_mode()
        self.assertTrue(self.d._spawn_suppressed)
        await self.d._handle_chat("P01", "@god are you there?")
        self.assertFalse(any(self.d._msg("npcs_switched_off") in c for c in self.server.log))

    async def test_bundled_names_cover_every_configured_npc(self):
        bundled = Path(__file__).resolve().parents[2] / 'mods-src/mc1-human-ai/src/main/resources/mc1-npc-names.txt'
        self.assertEqual(set(bundled.read_text().strip().split(',')), self.d._managed_bot_names)

    async def test_on_off_toggle_and_no_restore(self):
        self.d.active_roles['merchant'] = object()
        self.d._worker_wake_queue.append(('mira', 'P01', 'mira'))
        await self.d._handle_chat('AdminOp', '!spawntoggle')
        self.assertTrue(self.server.on)
        self.assertFalse(self.server.pending)
        self.assertEqual(self.d.active_roles, {})
        self.assertEqual(self.d._worker_wake_queue, [])
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        self.assertFalse(self.server.on)
        self.assertEqual(self.server.epoch, 2)
        self.assertFalse(any(' spawn at ' in x or 'run summon ' in x for x in self.server.log))
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        self.assertEqual(self.server.epoch, 2)

    async def test_non_operator_cannot_mutate_status_is_readonly(self):
        await self.d._handle_chat('P01', '!spawntoggle on')
        self.assertFalse(self.server.on)
        await self.mem.set_kv('active_companions', {'sera': {'owner': 'P01', 'prepaid_emeralds': 9}})
        self.server.on, self.server.pending, self.server.epoch = True, True, 1
        await self.d._handle_chat('P01', '!spawntoggle status')
        self.assertTrue(self.server.pending)
        self.assertTrue(await self.mem.get_kv('active_companions'))
        self.assertFalse(await self.mem.get_owed())

    async def test_invalid_command_never_mutates(self):
        for cmd in ('!spawntoggle banana', '!spawntoggle on extra'):
            await self.d._handle_chat('AdminOp', cmd)
        self.assertFalse(self.server.on)
        self.assertEqual(self.server.epoch, 0)

    async def test_all_direct_spawn_entry_points_blocked_without_charges(self):
        await self.d._handle_chat('AdminOp', '!spawntoggle on')
        self.server.log.clear()
        self.assertFalse(await self.d._summon_god_near('P01'))
        self.assertFalse(await self.d.spawn_roaming_near_player('P01', forced_id='riven'))
        self.assertFalse(await self.d.spawn_single_role_npc_near('P01', 'barnaby'))
        await self.d.spawn_special_traders_at_player('P01')
        self.assertFalse(await self.d._spawn_worker('mira', 'P01', 'mira', (0, 70, 0, 'minecraft:overworld')))
        self.assertFalse((await self.d._hire_builder('P01', 'veteran'))[0])
        self.assertFalse((await self.d._hire_companion('P01', 'sera'))[0])
        await self.d._bring_bram('P01', 'p01')
        await self.d._resume_companion_for_player('P01')
        self.assertEqual(self.server.log, [])

    async def test_automatic_tick_skips_workers_merchants_and_roaming(self):
        await self.d._handle_chat('AdminOp', '!spawntoggle on')
        self.d._tick_workers = AsyncMock()
        self.d._maybe_spawn_natural_role_npc = AsyncMock()
        self.d._maybe_spawn_roaming_npc = AsyncMock()
        await self.d._director_tick(1)
        self.d._tick_workers.assert_not_awaited()
        self.d._maybe_spawn_natural_role_npc.assert_not_awaited()
        self.d._maybe_spawn_roaming_npc.assert_not_awaited()

    async def test_off_allows_new_spawn_not_old_population(self):
        await self.d._handle_chat('AdminOp', '!spawntoggle on')
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        self.assertTrue(await self.d._summon_god_near('P01'))
        self.assertTrue(any('player Aetherion spawn at' in x for x in self.server.log))

    async def test_restart_on_skips_destructive_startup_cleanup(self):
        await self.mem.set_kv('active_companions', {'sera': {'owner': 'P01', 'prepaid_emeralds': 18}})
        await self.mem.set_kv('active_builders', {'p01': {'tier': 'expert'}})
        await self.mem.set_kv('unrelated', {'keep': True})
        self.server.on, self.server.pending, self.server.epoch = True, True, 1
        new = WorldDirector(self.d.settings, self.server, self.mem, self.d.brain)
        new.sync_offline_whitelist_and_ops = AsyncMock()
        await new.startup_cleanup()
        new.sync_offline_whitelist_and_ops.assert_not_awaited()
        self.assertFalse(await self.mem.get_kv('active_builders'))
        self.assertEqual(await self.mem.get_kv('unrelated'), {'keep': True})
        self.assertEqual(sum(r['count'] * (9 if r['item'].endswith('_block') else 1) for r in await self.mem.get_owed()), 18)
        await new.startup_cleanup()
        self.assertEqual(len(await self.mem.get_owed()), 1)
        self.assertFalse(any('kill @e' in x for x in self.server.log))

    async def test_atomic_refund_rolls_back_malformed_contract(self):
        await self.mem.set_kv('active_companions', {'sera': {'owner': 'P01', 'prepaid_emeralds': 18}})
        await self.mem.set_kv('paused_companions', {'p02': {'owner': '@a', 'prepaid_emeralds': 9}})
        with self.assertRaises(ValueError):
            await self.mem.cancel_spawn_contracts(1)
        self.assertEqual(await self.mem.get_owed(), [])
        self.assertTrue(await self.mem.get_kv('active_companions'))
        self.assertIsNone(await self.mem.get_kv('spawn_settled_epoch'))

    async def test_ack_failure_keeps_off_blocked_and_refund_not_duplicated(self):
        self.server.on, self.server.pending, self.server.epoch = True, True, 1
        self.server.fail = 'humanai spawnack 1'
        await self.mem.set_kv('active_companions', {'sera': {'owner': 'P01', 'prepaid_emeralds': 9}})
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        self.assertTrue(self.server.on)
        self.assertEqual(len(await self.mem.get_owed()), 1)
        self.server.fail = ''
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        self.assertFalse(self.server.on)
        self.assertEqual(len(await self.mem.get_owed()), 1)

    async def test_unknown_rcon_result_never_retries_toggle(self):
        self.server.fail = 'humanai spawntoggle on'
        await self.d._handle_chat('AdminOp', '!spawntoggle')
        self.assertEqual(self.server.log.count('humanai spawntoggle on'), 1)
        self.assertTrue(self.d._spawn_suppressed)
        self.assertTrue(any('not confirmed' in x for x in self.server.log))

    async def test_stale_auxiliary_and_manual_commands_rejected_after_off(self):
        old = self.d.rcon.npc_epoch
        await self.d._handle_chat('AdminOp', '!spawntoggle on')
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        token = npc_generation.set(old)
        try:
            for cmd in ('player Riven spawn at 0 70 0', 'execute in minecraft:overworld run summon minecraft:villager 0 70 0 {Tags:["mc1_role"]}'):
                with self.assertRaises(RconError):
                    await self.d.rcon.command(cmd)
        finally:
            npc_generation.reset(token)

    async def test_on_fences_held_llm_before_draining_and_settling(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def held_llm(*args, **kwargs):
            started.set()
            await release.wait()
            return object()
        self.d.brain.decide = AsyncMock(side_effect=held_llm)
        @npc_operation
        async def operation(d):
            await d.brain.decide()
            with self.assertRaises(RconError):
                await d.rcon.command('player Riven spawn at 0 70 0')
            d.active_roles['merchant'] = object()
        work = asyncio.create_task(operation(self.d))
        await started.wait()
        toggle = asyncio.create_task(self.d._handle_chat('AdminOp', '!spawntoggle on'))
        try:
            await asyncio.wait_for(self.server.installed.wait(), 1)
            self.assertTrue(self.server.on)
            self.assertEqual(self.server.live_npcs, set())
            self.assertTrue(self.server.pending)
            self.assertFalse(toggle.done())  # settlement, not suppression, awaits old work
            await asyncio.wait_for(self.d._handle_chat('P01', '!spawntoggle status'), 1)
            self.assertTrue(self.server.pending)
        finally:
            release.set()
        await asyncio.gather(work, toggle)
        self.assertEqual(self.d.active_roles, {})
        self.assertFalse(self.server.pending)

    async def test_log_routed_toggle_installs_before_held_work_finishes(self):
        from src.log_watcher import LogEvent
        started, release = asyncio.Event(), asyncio.Event()
        @npc_operation
        async def operation(d):
            started.set()
            await release.wait()
            d.active_roles['old'] = object()
        work = asyncio.create_task(operation(self.d))
        await started.wait()
        routed = asyncio.create_task(self.d.handle_log_event(LogEvent('chat', 'AdminOp', '!spawntoggle on')))
        try:
            await asyncio.wait_for(self.server.installed.wait(), 1)
            self.assertTrue(self.server.on)
            self.assertFalse(work.done())
        finally:
            release.set()
        await asyncio.gather(work, routed)
        await asyncio.gather(*list(self.d._chat_tasks))
        self.assertTrue(self.server.on)
        self.assertEqual(self.d.active_roles, {})

    async def test_admitted_partial_payment_refunds_after_prompt_on(self):
        charged, release = asyncio.Event(), asyncio.Event()
        raw = self.server.command
        async def delayed(cmd):
            if cmd == 'clear P01 minecraft:emerald 8':
                charged.set()
                await release.wait()
                return 'Removed 3 items'
            return await raw(cmd)
        self.server.command = delayed
        @npc_operation
        async def payment(d):
            self.assertFalse(await d.guardrails.take_item('P01', 'minecraft:emerald', 8))
            with self.assertRaises(RconError):
                await d.guardrails.take_item('P01', 'minecraft:emerald', 8)
            await d.memory.set_kv('payment_finished', True)
        work = asyncio.create_task(payment(self.d))
        await charged.wait()
        toggle = asyncio.create_task(self.d._handle_chat('AdminOp', '!spawntoggle on'))
        try:
            await asyncio.wait_for(self.server.installed.wait(), 1)
            self.assertTrue(self.server.pending)
            self.assertFalse(work.done())
        finally:
            release.set()
        await asyncio.gather(work, toggle)
        self.assertIn('give P01 minecraft:emerald 3', self.server.log)
        self.assertTrue(await self.mem.get_kv('payment_finished'))
        self.assertFalse(self.server.pending)

    async def test_paid_operation_records_refund_before_ack(self):
        started, release = asyncio.Event(), asyncio.Event()
        @npc_operation
        async def paid(d):
            started.set()
            await release.wait()
            with self.assertRaises(RconError):
                await d.rcon.command('player Riven spawn at 0 70 0')
            await d._refund_loose_emeralds('OfflineOwner', 8)
        work = asyncio.create_task(paid(self.d))
        await started.wait()
        toggle = asyncio.create_task(self.d._handle_chat('AdminOp', '!spawntoggle on'))
        try:
            await asyncio.wait_for(self.server.installed.wait(), 1)
            self.assertTrue(self.server.pending)
        finally:
            release.set()
        await asyncio.gather(work, toggle)
        refunds = [i for i, cmd in enumerate(self.server.log) if 'run give OfflineOwner minecraft:emerald 8' in cmd]
        self.assertEqual(len(refunds), 1)
        self.assertLess(refunds[0], self.server.log.index('humanai spawnack 1'))
        self.assertEqual(await self.mem.get_owed(), [])
        self.assertFalse(self.server.pending)

    async def test_interrupted_kestrel_payment_blocks_off_until_settled(self):
        claim = {'player': 'P01', 'trip': 'trip_token', 'takes': []}
        await self.mem.set_kv('kestrel_claims', [claim])
        self.d._settle_kestrel_claim = AsyncMock(return_value=None)
        await self.d._handle_chat('AdminOp', '!spawntoggle on')
        self.assertTrue(self.server.on)
        self.assertTrue(self.server.pending)
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        self.assertTrue(self.server.on)
        self.assertTrue(self.server.pending)
        async def finish(saved):
            self.assertEqual(saved, claim)
            await self.mem.add_owed('P01', [('minecraft:emerald', 8)], kv={'kestrel_claims': []})
            return False
        self.d._settle_kestrel_claim = AsyncMock(side_effect=finish)
        await self.d._handle_chat('AdminOp', '!spawntoggle off')
        self.assertFalse(self.server.on)
        self.assertFalse(await self.mem.get_kv('kestrel_claims'))
        self.d._settle_kestrel_claim.assert_awaited_once()

    async def test_ordinary_operations_remain_parallel(self):
        both = asyncio.Event()
        entered = []
        @npc_operation
        async def operation(d):
            entered.append(1)
            if len(entered) == 2:
                both.set()
            await asyncio.wait_for(both.wait(), 1)
        await asyncio.gather(operation(self.d), operation(self.d))
        self.assertEqual(len(entered), 2)

    async def test_human_afk_and_sleep_controls_work_while_on(self):
        await self.d._handle_chat('AdminOp', '!spawntoggle on')
        self.server.log.clear()
        await self.d._handle_chat('P01', '!afk off')
        await self.d.rcon.command('gamerule players_sleeping_percentage 100')
        self.assertIn('humanai afk P01 off', self.server.log)
        self.assertIn('gamerule players_sleeping_percentage 100', self.server.log)
        self.assertFalse(any('npccommand' in cmd for cmd in self.server.log))

    async def test_unavailable_or_corrupt_mode_fails_closed(self):
        for text in ('Unknown command', 'SPAWNMODE on epoch=0 pending=true healthy=false'):
            with self.assertRaises(RconError):
                self.d._accept_spawn_status(text)
            self.assertTrue(self.d._spawn_suppressed)


if __name__ == '__main__':
    unittest.main()
