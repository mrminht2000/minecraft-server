"""RED->GREEN unit tests for Phase HO Odette Merchant Broker Python integration."""

from __future__ import annotations

import logging
import tempfile
import time
import unittest
from pathlib import Path

import yaml

from src.config import Settings
from src.log_watcher import parse_line_event
from src.memory_store import MemoryStore
from src.worker_chat import detect_worker_chat_intent
from src.worker_config import WorkerConfigCatalog
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies


async def _make_ho_director(
    tmp_dir: Path,
    *,
    worker_odette: bool = True,
    message_lang: str = "en",
    rcon: FakeRcon | None = None,
) -> tuple[WorldDirector, MemoryStore, FakeRcon]:
    settings = Settings(
        db_path=tmp_dir / "ho.db",
        personas_dir=PERSONAS_DIR,
        mc_data_dir=tmp_dir / "mc-data",
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
        worker_odette=worker_odette,
        message_lang=message_lang,
    )
    mem = MemoryStore(settings.db_path)
    await mem.init()
    rc = rcon or FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
    d = WorldDirector(settings, rc, mem, FakeBrain())  # type: ignore[arg-type]
    d.online_players = {"P01", "P02"}
    d.player_positions["P01"] = (10.0, 64.0, 10.0, "minecraft:overworld")
    d.player_positions["P02"] = (12.0, 64.0, 10.0, "minecraft:overworld")
    return d, mem, rc


class TestHoOdetteConfigAndIntents(unittest.TestCase):
    def test_log_watcher_parses_odette_events(self) -> None:
        e1 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_ENCOUNTER P01 fee=30 cap=32 tier=1 x=10 y=64 z=20")
        self.assertIsNotNone(e1)
        self.assertEqual(e1.kind, "odette_encounter")
        self.assertEqual(e1.player, "P01")
        e2 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_TIER_UP P01 tier=3 fee=20 cap=128")
        self.assertIsNotNone(e2)
        self.assertEqual(e2.kind, "odette_tier_up")
        e3 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_PAYBOX_FULL odette P01")
        self.assertIsNotNone(e3)
        self.assertEqual(e3.kind, "odette_paybox_full")
        e4 = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] ODETTE_QUEST_PROGRESS P01 odq1 5/5")
        self.assertIsNotNone(e4)
        self.assertEqual(e4.kind, "odette_quest_progress")

    def test_bilingual_broker_intents(self) -> None:
        self.assertEqual(detect_worker_chat_intent("bán lúa mì, chừa 2 stack"), "allow_sell")
        self.assertEqual(detect_worker_chat_intent("sell wheat keep 1 stack"), "allow_sell")
        self.assertEqual(detect_worker_chat_intent("hôm nay có việc gì không"), "daily_quest")
        self.assertEqual(detect_worker_chat_intent("any task today?"), "daily_quest")
        self.assertEqual(detect_worker_chat_intent("đổi việc khác đi"), "reroll_quest")
        self.assertEqual(detect_worker_chat_intent("reroll task"), "reroll_quest")
        self.assertEqual(detect_worker_chat_intent("hôm nay bán bao nhiêu"), "broker_status")
        self.assertEqual(detect_worker_chat_intent("how much sold today"), "broker_status")

    def test_ho5_bad_odette_yaml_warns_and_falls_back(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "workers.yaml"
            data = yaml.safe_load((PERSONAS_DIR / "workers.yaml").read_text(encoding="utf-8"))
            data["worker_types"]["odette"]["tiers"] = [
                {"min_points": 0, "fee_pct": 95, "daily_cap": 32},
                {"min_points": 0, "fee_pct": 20, "daily_cap": 64},
            ]
            p.write_text(yaml.safe_dump(data), encoding="utf-8")
            with self.assertLogs("mc1.workers", level=logging.WARNING) as cm:
                cat = WorkerConfigCatalog(p)
            joined = "\n".join(cm.output)
            self.assertIn("odette", joined.lower())
            tiers = cat.get_odette_tiers()
            self.assertEqual(len(tiers), 5)
            self.assertEqual(tiers[0]["fee_pct"], 30)
            self.assertEqual(tiers[4]["daily_cap"], 0)


class TestHoOdetteDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_ho14_flag_off_syncs_false_ignores_encounter_and_blocks_chat(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=False, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai odette flag false" in c for c in rc.log))

            rc.log.clear()
            await d._handle_odette_encounter("P01", fee=30, cap=32, tier=1, x=10, y=64, z=20)
            self.assertFalse(any("player Odette spawn" in c for c in rc.log))

            await d._handle_odette_chat("P01", "@odette xin chào")
            self.assertFalse(any("humanai worker create odette" in c for c in rc.log))
        finally:
            await mem.close()

    async def test_ho1_encounter_pitch_accept_decline_and_timeout(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai worker create odette"):
                return "CREATED id=odette-p01 extra=false mult=1.00"
            if cmd.startswith("humanai odette "):
                return "OK"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=True, message_lang="vi", rcon=rc)
        try:
            await d._handle_odette_encounter("P01", fee=30, cap=32, tier=1, x=10, y=64, z=20)
            self.assertTrue(any("player Odette spawn" in c for c in rc.log))
            self.assertTrue(any("Ta bán hàng của ngươi cho dân làng. Ta lấy 30%, tối đa 32 Emerald mỗi ngày. Hợp tác chứ?" in c for c in rc.log))

            # Decline triggers 3-day cooldown
            rc.log.clear()
            await d._handle_odette_chat("P01", "@odette thôi hủy")
            self.assertTrue(any("humanai odette cooldown P01 decline" in c for c in rc.log))

            # New encounter -> 3m timeout triggers 1-day ignore cooldown
            await d._handle_odette_encounter("P01", fee=30, cap=32, tier=1, x=10, y=64, z=20)
            d._odette_pending_offers["p01"]["expires_at"] = time.time() - 1.0
            rc.log.clear()
            await d._tick_odette_offers(time.time())
            self.assertTrue(any("humanai odette cooldown P01 ignore" in c for c in rc.log))

            # New encounter -> accept creates contract & unlocks @odette
            await d._handle_odette_encounter("P01", fee=30, cap=32, tier=1, x=10, y=64, z=20)
            rc.log.clear()
            await d._handle_odette_chat("P01", "@odette đồng ý")
            self.assertTrue(any("humanai worker create odette Odette P01" in c for c in rc.log))
            self.assertTrue(await mem.get_kv("worker_unlocked:odette:p01"))
        finally:
            await mem.close()

    async def test_ho17_ho18_ho15_daily_quest_independent_reroll_ledger_and_idempotency(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai odette villagers "):
                return "VILLAGERS minecraft:farmer,minecraft:librarian"
            if cmd.startswith("humanai odette setquest "):
                return "ODETTE_QUEST_SET"
            if cmd.startswith("humanai odette queststatus "):
                return "ODETTE_QUEST player=P01 qid=q1 type=villager_trade target=farmer prog=5 req=5"
            if cmd.startswith("humanai odette completequest "):
                return "QUEST_CREDITED qid=q1 affinity=150 tier=1 fee=30 cap=32 feeFree=0"
            if cmd.startswith("humanai odette status "):
                return "ODETTE id=odette-p01 flag=true affinity=0 tier=1 fee=30 cap=32 earnedToday=10 debt=0 feeFree=0 escrow=0 stocks=1 allows=1 paused=false reason=none"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=True, message_lang="vi", rcon=rc)
        try:
            # Fill BOTH merchant quest slots (2/2) -> HO-17: Odette daily quest MUST still be issued!
            await mem.create_quest("P01", "cedric", "Cedric", "deliver_item", "minecraft:oak_log", 16, 4, "Wood")
            await mem.create_quest("P01", "freya", "Freya", "deliver_item", "minecraft:wheat", 16, 4, "Wheat")
            self.assertEqual(len(await mem.get_active_quests("P01")), 2)

            d._active_workers["odette"] = {
                "mc_name": "Odette", "owner": "P01", "worker_type": "odette", "contract_id": "odette-p01"
            }
            # Allow sell parse: "bán lúa mì, chừa 2 stack" -> 128 (quoted item ID for MC 26.4.1 StringArgument.string())
            await d._handle_odette_chat("P01", "@odette bán lúa mì, chừa 2 stack")
            self.assertTrue(any('humanai odette allow odette-p01 "minecraft:wheat" 128' in c for c in rc.log), rc.log)

            # Offer daily quest (independent of 2 merchant quests, 0 Emeralds!)
            q1 = await d._issue_odette_daily_quest("P01", day_key="2026-12-25")
            self.assertIsNotNone(q1)
            self.assertEqual(q1["reward_emeralds"], 0)
            # Appears in Aldric's !quests ledger!
            entries = await d._resolve_quest_ledger_entries("P01", "vi")
            self.assertTrue(any(e["npc_id"] == "odette" for e in entries), entries)

            # Max 1 reroll per day, no repeating same type
            q2 = await d._reroll_odette_daily_quest("P01", day_key="2026-12-25")
            self.assertIsNotNone(q2)
            self.assertNotEqual(q2["quest_type"], q1["quest_type"])
            q3 = await d._reroll_odette_daily_quest("P01", day_key="2026-12-25")
            self.assertIsNone(q3)

            # Next day (after 00:00 UTC / 07:00 VN): new quest does not repeat yesterday's final type
            q_next = await d._issue_odette_daily_quest("P01", day_key="2026-12-26")
            self.assertIsNotNone(q_next)
            self.assertNotEqual(q_next["quest_type"], q2["quest_type"])

            # HO-15: duplicate completion only calls Java completequest once
            rc.log.clear()
            ok1, _ = await d._complete_odette_daily_quest("P01", q_next["qid"])
            self.assertTrue(ok1)
            ok2, _ = await d._complete_odette_daily_quest("P01", q_next["qid"])
            self.assertFalse(ok2)
            self.assertEqual(len([c for c in rc.log if "humanai odette completequest " in c]), 1)
        finally:
            await mem.close()

    async def test_old_jar_unknown_odette_cmd_swallowed(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith(("humanai odette ", "humanai worker ", "humanai mira ", "humanai tomas ")):
                return "Unknown or incomplete command, see below for error"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=True, rcon=rc)
        try:
            await d._sync_worker_config_to_java()
            self.assertTrue(any("humanai odette flag true" in c for c in rc.log))
            self.assertTrue(any("humanai odette synccfg " in c for c in rc.log))
        finally:
            await mem.close()

    async def test_ho1_single_offer_lock_prunes_expired_and_despawns_on_decline_or_timeout(self) -> None:
        rc = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai odette "):
                return "OK"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=True, message_lang="en", rcon=rc)
        try:
            await d._handle_odette_encounter("P01", fee=30, cap=32, tier=1, x=10, y=64, z=20)
            rc.log.clear()
            # Unexpired offer for P01 blocks pitching P02
            await d._handle_odette_encounter("P02", fee=30, cap=32, tier=1, x=30, y=64, z=20)
            self.assertFalse(any("player Odette spawn" in c for c in rc.log))
            self.assertNotIn("p02", d._odette_pending_offers)

            # Expire P01 -> P02 can now be pitched (stale P01 pruned)
            d._odette_pending_offers["p01"]["expires_at"] = time.time() - 5.0
            await d._handle_odette_encounter("P02", fee=30, cap=32, tier=1, x=30, y=64, z=20)
            self.assertNotIn("p01", d._odette_pending_offers)
            self.assertIn("p02", d._odette_pending_offers)

            # Decline despawns uncontracted greeting Odette
            rc.log.clear()
            await d._handle_odette_chat("P02", "@odette cancel")
            self.assertTrue(any("player Odette kill" in c for c in rc.log), rc.log)
            self.assertTrue(any("humanai odette cooldown P02 decline" in c for c in rc.log))

            # Timeout despawns uncontracted greeting Odette
            await d._handle_odette_encounter("P01", fee=30, cap=32, tier=1, x=10, y=64, z=20)
            d._odette_pending_offers["p01"]["expires_at"] = time.time() - 1.0
            rc.log.clear()
            await d._tick_odette_offers(time.time())
            self.assertTrue(any("player Odette kill" in c for c in rc.log), rc.log)
            self.assertTrue(any("humanai odette cooldown P01 ignore" in c for c in rc.log))
        finally:
            await mem.close()

    async def test_ho3_deliver_item_zone_match_turnin_and_slay_bandit_tier_gate(self) -> None:
        from unittest.mock import AsyncMock, patch
        from src.combat_harness import PlayerGearProfile

        rc = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        orig_cmd = rc.command

        async def fake_cmd(cmd: str) -> str:
            rc.log.append(cmd)
            if cmd.startswith("humanai odette villagers "):
                return "VILLAGERS minecraft:librarian"
            if cmd.startswith("humanai odette setquest "):
                return "ODETTE_QUEST_SET"
            if cmd.startswith("humanai odette completequest "):
                return "QUEST_CREDITED qid=q1 affinity=150 tier=1 fee=30 cap=32 feeFree=0"
            return await orig_cmd(cmd)

        rc.command = fake_cmd  # type: ignore[method-assign]
        d, mem, _ = await _make_ho_director(self.tmp_dir, worker_odette=True, message_lang="en", rcon=rc)
        try:
            d._active_workers["odette"] = {
                "mc_name": "Odette", "owner": "P01", "worker_type": "odette", "contract_id": "odette-p01"
            }
            # Librarian zone -> deliver_item selects minecraft:paper (not bread!)
            tier1 = PlayerGearProfile(
                gear_tier=1, has_netherite=False, has_diamond=False, has_elytra=False,
                has_shield=False, has_bow=False, has_totem=False, max_prot=0, max_weapon_ench=0,
            )
            with patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=tier1)):
                q_lib = await d._issue_odette_daily_quest("P01", day_key="2026-12-27")
                self.assertEqual(q_lib["quest_type"], "deliver_item")
                self.assertEqual(q_lib["target"], "minecraft:paper")
                # Tier 1 must NOT get slay_bandit even when avoiding deliver_item & market_guard
                q_no_bandit = await d._issue_odette_daily_quest("P01", day_key="2026-12-28", avoid_type="deliver_item")
                self.assertNotEqual(q_no_bandit["quest_type"], "slay_bandit")

            # Turn in deliver_item via take_item -> completes quest with 0 Emeralds given
            d._odette_daily_state["p01"] = {**q_lib, "status": "active", "day_key": "2026-12-27"}
            await mem.set_kv("odette_daily:p01", d._odette_daily_state["p01"])
            with patch.object(d.guardrails, "take_item", new=AsyncMock(return_value=True)) as mock_take:
                rc.log.clear()
                await d._handle_odette_chat("P01", "@odette turn in quest")
                mock_take.assert_awaited_once_with("P01", "minecraft:paper", int(q_lib["required_count"]))
                self.assertTrue(any("humanai odette completequest P01" in c for c in rc.log), rc.log)
                self.assertFalse(any("give P01 minecraft:emerald" in c for c in rc.log))

            # Tier 2 CAN receive slay_bandit; bandit kill completes it via _complete_odette_daily_quest
            tier2 = PlayerGearProfile(
                gear_tier=2, has_netherite=False, has_diamond=False, has_elytra=False,
                has_shield=True, has_bow=False, has_totem=False, max_prot=1, max_weapon_ench=1,
            )
            with patch("src.world_director.inspect_player_gear", new=AsyncMock(return_value=tier2)):
                q_b = await d._issue_odette_daily_quest("P01", day_key="2026-12-29", avoid_type="deliver_item")
                # Force slay_bandit candidate availability by checking helper directly
                cands = d._odette_daily_candidates("VILLAGERS minecraft:farmer", gear_tier=2)
                self.assertTrue(any(c[0] == "slay_bandit" for c in cands), cands)
                self.assertFalse(any(c[0] == "slay_bandit" for c in d._odette_daily_candidates("VILLAGERS minecraft:farmer", gear_tier=1)))
                self.assertIsNotNone(q_b)

            sb_q = {
                "qid": "odq-bandit-1", "day_key": "2026-12-29", "quest_type": "slay_bandit",
                "target": "any", "required_count": 1, "progress": 0, "status": "active",
            }
            d._odette_daily_state["p01"] = sb_q
            await mem.set_kv("odette_daily:p01", sb_q)
            rc.log.clear()
            await d._advance_odette_bandit_quest("P01")
            self.assertTrue(any("humanai odette completequest P01 odq-bandit-1" in c for c in rc.log), rc.log)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
