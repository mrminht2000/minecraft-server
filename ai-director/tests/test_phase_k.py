"""Phase K balance tests: K1 (D7 Mythic advancements) & K2 (D8 sky ritual objection vote)."""

from __future__ import annotations

import asyncio
import pathlib
import tempfile
import unittest

import yaml

from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from src.rcon_client import RconError
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestK1MythicAdvancements(unittest.IsolatedAsyncioTestCase):
    def test_yaml_sets_exact_advancements_on_only_three_mythic_trades(self) -> None:
        roles_path = pathlib.Path(__file__).resolve().parents[1] / "personas" / "special_roles.yaml"
        data = yaml.safe_load(roles_path.read_text(encoding="utf-8"))
        found: dict[str, str] = {}
        total_mythics = 0
        for role in data["npcs"]:
            for m in role.get("mythic_trades") or []:
                total_mythics += 1
                if "requires_advancement" in m:
                    found[m["id"]] = m["requires_advancement"]
        self.assertEqual(total_mythics, 10)
        self.assertEqual(
            found,
            {
                "mythic_nether_star": "minecraft:nether/summon_wither",
                "mythic_elytra": "minecraft:end/elytra",
                "mythic_heavy_core": "minecraft:adventure/minecraft_trials_edition",
            },
        )

    async def test_unqualified_player_blocked_on_normal_and_special_deal_stock_preserved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {
                "P01": {"minecraft:emerald": 64},
                "P02": {"minecraft:emerald": 64},
            }
            replies = default_rcon_replies(inventories=inv)

            def _adv(cmd: str) -> str:
                if "name=P02," in cmd and "minecraft:nether/summon_wither=true" in cmd:
                    return "Test passed"
                return "Test failed"

            replies["execute if entity "] = _adv
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                await mem.adjust_reputation("P01", 45)
                await mem.adjust_reputation("P02", 45)
                today = director._today_key()
                await mem.set_kv(
                    f"daily_mythic:cedric:{today}",
                    {"trade_id": "mythic_nether_star", "available": True, "sold": False, "sold_to": ""},
                )
                # Pre-seed an active Special Deal on mythic_nether_star for P01
                deal_key = f"special_deal:cedric:p01:{today}"
                await mem.set_kv(
                    deal_key,
                    {
                        "active": True,
                        "used": False,
                        "trade_id": "mythic_nether_star",
                        "discount_pct": 15,
                        "orig_cost": 64,
                        "deal_cost": 54,
                        "buy_item": "minecraft:emerald",
                        "sell_item": "minecraft:nether_star",
                        "sell_count": 1,
                        "label": "[SPECIAL DEAL -15%] Nether Star (54 Emeralds)",
                    },
                )

                # Prompt/offer check for P01 must withhold offer and give in-character hint without leaking IDs
                offer_p1, note_p1 = await director._get_daily_mythic_offer("cedric", "P01", 45, 0)
                self.assertIsNone(offer_p1)
                self.assertIn("Wither", note_p1)
                self.assertNotIn("advancement", note_p1.lower())
                self.assertNotIn("minecraft:", note_p1.lower())

                # Purchase attempt by P01 (even with Special Deal active!) refused, 0 Emeralds lost, deal unused
                ok_p1, msg_p1 = await director._execute_natural_trade("P01", "cedric", "mythic_nether_star")
                self.assertFalse(ok_p1)
                self.assertIn("Wither", msg_p1)
                self.assertNotIn("advancement", msg_p1.lower())
                self.assertNotIn("minecraft:", msg_p1.lower())
                self.assertEqual(inv["P01"]["minecraft:emerald"], 64)
                deal_after = await mem.get_kv(deal_key)
                self.assertFalse(deal_after["used"])
                stock_after_p1 = await mem.get_kv(f"daily_mythic:cedric:{today}")
                self.assertFalse(stock_after_p1["sold"])

                # P02 WITH the advancement can still claim today's stock!
                ok_p2, msg_p2 = await director._execute_natural_trade("P02", "cedric", "mythic_nether_star")
                self.assertTrue(ok_p2, msg_p2)
                self.assertEqual(inv["P02"]["minecraft:emerald"], 0)
                self.assertEqual(inv["P02"]["minecraft:nether_star"], 1)
                stock_after_p2 = await mem.get_kv(f"daily_mythic:cedric:{today}")
                self.assertTrue(stock_after_p2["sold"])
                self.assertEqual(stock_after_p2["sold_to"], "P02")
            finally:
                await mem.close()

    async def test_weird_or_error_rcon_reply_denies_mythic_purchase(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 64}}
            replies = default_rcon_replies(inventories=inv)
            mode = {"val": "weird"}

            def _adv(_cmd: str) -> str:
                if mode["val"] == "weird":
                    return "Unknown or incomplete command"
                if mode["val"] == "empty":
                    return ""
                raise RconError("timeout")

            replies["execute if entity "] = _adv
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                await mem.adjust_reputation("P01", 50)
                today = director._today_key()
                await mem.set_kv(
                    f"daily_mythic:xylar:{today}",
                    {"trade_id": "mythic_elytra", "available": True, "sold": False, "sold_to": ""},
                )
                for m in ("weird", "empty", "error"):
                    mode["val"] = m
                    ok, _ = await director._execute_natural_trade("P01", "xylar", "mythic_elytra")
                    self.assertFalse(ok, f"Expected denial for RCON mode={m}")
                    self.assertEqual(inv["P01"]["minecraft:emerald"], 64)
            finally:
                await mem.close()


class TestK2SkyRitualVote(unittest.IsolatedAsyncioTestCase):
    async def test_objection_thresholds_for_1_2_4_10_voters(self) -> None:
        expected = {1: 1, 2: 1, 4: 2, 10: 4}
        for n_voters, need in expected.items():
            with self.subTest(voters=n_voters), tempfile.TemporaryDirectory() as td:
                voters = [f"V{i}" for i in range(1, n_voters + 1)]
                rcon = FakeRcon(replies=default_rcon_replies(players=["Req"] + voters))
                director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
                try:
                    director.guardrails.sky_vote_duration_sec = 0.08
                    res = await director.guardrails.execute_god_tool(
                        "Req", "set_time_day", {}, live_world={"overworld_active_voters": voters}
                    )
                    self.assertTrue(res.executed)
                    assert director.guardrails.active_sky_vote is not None
                    self.assertEqual(director.guardrails.active_sky_vote.needed, need)
                    # Duplicate objection from V1 counts only once
                    director.guardrails.register_sky_objection("V1")
                    director.guardrails.register_sky_objection("V1")
                    if need > 1:
                        # Still short of threshold — should NOT cancel early
                        self.assertFalse(director.guardrails.active_sky_vote.cancel_event.is_set())
                        for idx in range(2, need + 1):
                            director.guardrails.register_sky_objection(f"V{idx}")
                    assert director.guardrails.active_sky_vote.task is not None
                    await director.guardrails.active_sky_vote.task
                    self.assertNotIn("time set day", rcon.log)
                    # Requester did NOT lose daily quota, DOES have 10m retry cooldown
                    ok_p, _ = await mem.check_cooldown("god:sky_player:req", daily_limit=1)
                    self.assertTrue(ok_p)
                    ok_retry, wait_retry = await mem.check_cooldown("god:sky_retry:req")
                    self.assertFalse(ok_retry)
                    self.assertGreater(wait_retry, 500)
                finally:
                    await director.guardrails.cancel_pending_sky_vote()
                    await mem.close()

    async def test_afk_and_nether_excluded_and_zero_voters_executes_with_shared_daily_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            players = ["Req", "ActiveOW", "AfkOW", "NetherP"]
            dims = {
                "Req": "minecraft:overworld",
                "ActiveOW": "minecraft:overworld",
                "AfkOW": "minecraft:overworld",
                "NetherP": "minecraft:the_nether",
            }
            acts = {
                "ActiveOW": "ACTIVITY state=ACTIVE idle_sec=0 stationary_sec=0 in_combat=false hostile_near=false sanctuary=false bell=none responded=false",
                "AfkOW": "ACTIVITY state=AFK idle_sec=200 stationary_sec=200 in_combat=false hostile_near=false sanctuary=false bell=none responded=false",
            }
            rcon = FakeRcon(replies=default_rcon_replies(players=players, dimensions=dims, activities=acts))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                director.online_players = set(players)
                director.player_positions = {p: (0.5, 70.0, 0.5, dims[p]) for p in players}
                voters = await director._get_overworld_active_voters("Req")
                self.assertEqual(voters, ["ActiveOW"])

                # When ActiveOW objects with "không", AfkOW/NetherP cannot interfere
                director.guardrails.sky_vote_duration_sec = 0.08
                await director.guardrails.execute_god_tool(
                    "Req", "set_weather_clear", {}, live_world={"overworld_active_voters": voters}
                )
                self.assertFalse(director.guardrails.register_sky_objection("AfkOW"))
                self.assertFalse(director.guardrails.register_sky_objection("NetherP"))
                await director.guardrails.cancel_pending_sky_vote()
                self.assertNotIn("weather clear 1200s", rcon.log)

                # Restart / cancel mid-vote did NOT consume player's daily charge
                ok_p_after_cancel, _ = await mem.check_cooldown("god:sky_player:req", daily_limit=1)
                self.assertTrue(ok_p_after_cancel)

                # 0 eligible voters -> executes immediately and blocks the OTHER spell for Req today
                res_imm = await director.guardrails.execute_god_tool(
                    "Req", "set_time_day", {}, live_world={"overworld_active_voters": []}
                )
                self.assertTrue(res_imm.executed)
                self.assertIn("time set day", rcon.log)
                res_other = await director.guardrails.execute_god_tool(
                    "Req", "set_weather_clear", {}, live_world={"overworld_active_voters": []}
                )
                self.assertFalse(res_other.executed)

                # Snapshot reflects updated limits (PLAYER_DAILY_CAP(1/1) for Req, READY(vote) for ActiveOW)
                snap_req, _ = await director._build_live_world_snapshot("Req", include_god_cds=True)
                self.assertIn("Dawn=30m_cd", snap_req)
                self.assertIn("Weather=PLAYER_DAILY_CAP(1/1)", snap_req)
            finally:
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()

    async def test_requester_chats_freely_and_objection_bypasses_full_queue(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rcon = FakeRcon(replies=default_rcon_replies(players=["Req", "V1", "V2"]))
            brain = FakeBrain(decision=NpcDecision("Let the sky decide.", "solemn", "set_time_day", {}, 0, ""))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon, brain=brain)
            try:
                director.online_players = {"Req", "V1", "V2"}
                director.player_positions = {p: (0.5, 70.0, 0.5, "minecraft:overworld") for p in director.online_players}
                director.guardrails.sky_vote_duration_sec = 0.5

                # Outside a vote, "không" is treated as normal chat (queued into _chat_tasks)
                await director.handle_log_event(LogEvent("chat", "V1", "không"))
                self.assertEqual(len(director._chat_tasks), 1)
                await asyncio.gather(*list(director._chat_tasks))

                # Trigger vote via _talk_to_god -> immediate reply ("đang hỏi ý mọi người"), lock NOT held!
                await director._talk_to_god("Req", "@god make day")
                self.assertIsNotNone(director.guardrails.active_sky_vote)
                self.assertTrue(
                    any("đang hỏi ý mọi người" in cmd for cmd in rcon.log if "tellraw" in cmd),
                    f"Expected immediate vote announcement speech, got {rcon.log}",
                )
                lock = director._player_chat_locks.get("req")
                self.assertTrue(lock is None or not lock.locked())

                # Even when V1's chat queue is FULL (pending=2), "phản đối" is processed immediately and cancels the vote!
                director._player_chat_pending["v1"] = 2
                await director.handle_log_event(LogEvent("chat", "V1", "phản đối"))
                assert director.guardrails.active_sky_vote is not None
                assert director.guardrails.active_sky_vote.task is not None
                await director.guardrails.active_sky_vote.task
                self.assertIsNone(director.guardrails.active_sky_vote)
                self.assertNotIn("time set day", rcon.log)
            finally:
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()


if __name__ == "__main__":
    unittest.main()
