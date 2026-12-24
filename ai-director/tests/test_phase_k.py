"""Phase K balance tests: K1 (D7 Mythic advancements), K2 (D8 sky vote), K3 (D9 diminishing Favor)."""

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

                # Trigger vote via _talk_to_god (English request -> English immediate reply!), lock NOT held!
                await director._talk_to_god("Req", "@god make day")
                self.assertIsNotNone(director.guardrails.active_sky_vote)
                self.assertTrue(
                    any("I am asking the other travelers" in cmd for cmd in rcon.log if "tellraw" in cmd),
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


class TestK3DiminishingFavor(unittest.IsolatedAsyncioTestCase):
    async def test_tribute_4x_per_day_reaches_60_in_exactly_4_days_and_resets_next_day(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:gold_ingot": 128}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                base_ts = 1_800_000_000.0  # Fixed UTC day start
                cur_ts = {"v": base_ts}
                with patch("src.memory_store.time.time", side_effect=lambda: cur_ts["v"]):
                    expected_daily_totals = [15, 30, 45, 60]
                    for day_idx, exp_total in enumerate(expected_daily_totals):
                        cur_ts["v"] = base_ts + day_idx * 86400.0
                        expected_gains = [8, 4, 2, 1]
                        for run_i, exp_gain in enumerate(expected_gains):
                            # Expire the 15m offering cooldown to test 4 tributes on the same day
                            assert mem._db is not None
                            await mem._db.execute("DELETE FROM cooldowns WHERE key = 'god:offer_trib:p01'")
                            await mem._db.commit()
                            res = await director.guardrails.execute_god_tool("P01", "divine_offering", {"kind": "tribute"})
                            self.assertTrue(res.executed)
                            self.assertIn(f"+{exp_gain} Divine Favor", res.speech_override)
                            if run_i > 0:
                                self.assertIn("Celestial Decree", res.speech_override)
                            else:
                                self.assertNotIn("Repeated offerings", res.speech_override)
                        self.assertEqual(await mem.get_divine_favor("P01"), exp_total)
            finally:
                await mem.close()

    async def test_interleaved_offerings_share_daily_counter(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:gold_ingot": 64, "minecraft:amethyst_shard": 32, "minecraft:lapis_lazuli": 64}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                seq = [("tribute", 8), ("mend", 2), ("tribute", 2), ("haste", 1)]
                total = 0
                for kind, exp_gain in seq:
                    assert mem._db is not None
                    await mem._db.execute("DELETE FROM cooldowns WHERE key = 'god:offer_trib:p01'")
                    await mem._db.commit()
                    res = await director.guardrails.execute_god_tool("P01", "divine_offering", {"kind": kind})
                    self.assertTrue(res.executed, res.note)
                    total += exp_gain
                    self.assertIn(f"+{exp_gain} Divine Favor", res.speech_override)
                    self.assertEqual(await mem.get_divine_favor("P01"), total)
                self.assertEqual(total, 13)
            finally:
                await mem.close()

    async def test_absolution_caps_favor_at_15_and_does_not_add_above_15(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 120, "minecraft:golden_apple": 10}}
            rcon = FakeRcon(replies=default_rcon_replies(inventories=inv))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                assert mem._db is not None
                # 5 consecutive Absolutions starting from Favor 0 must never exceed 15
                for _ in range(5):
                    await mem._db.execute("DELETE FROM cooldowns WHERE key = 'god:offer_abs:p01'")
                    await mem._db.commit()
                    res = await director.guardrails.execute_god_tool("P01", "divine_offering", {"kind": "absolution"})
                    self.assertTrue(res.executed)
                self.assertEqual(await mem.get_divine_favor("P01"), 15)

                # From Favor -30, Absolution gives min(max(20, 30), 45) = +30 (to 0), then +15 (capped at 15)
                await mem.adjust_divine_favor("P01", -45)  # 15 -> -30
                await mem._db.execute("DELETE FROM cooldowns WHERE key = 'god:offer_abs:p01'")
                await mem._db.commit()
                await director.guardrails.execute_god_tool("P01", "divine_offering", {"kind": "absolution"})
                self.assertEqual(await mem.get_divine_favor("P01"), 0)
                await mem._db.execute("DELETE FROM cooldowns WHERE key = 'god:offer_abs:p01'")
                await mem._db.commit()
                await director.guardrails.execute_god_tool("P01", "divine_offering", {"kind": "absolution"})
                self.assertEqual(await mem.get_divine_favor("P01"), 15)

                # Starting from Favor 25: +0 Favor while Guild Rep still increases
                await mem.adjust_divine_favor("P01", 10)  # 15 -> 25
                await mem.adjust_reputation("P01", -60, faction="valoria_guild")  # leave headroom below the 100 rep cap
                rep_before = await mem.get_reputation("P01", "valoria_guild")
                await mem._db.execute("DELETE FROM cooldowns WHERE key = 'god:offer_abs:p01'")
                await mem._db.commit()
                res_high = await director.guardrails.execute_god_tool("P01", "divine_offering", {"kind": "absolution"})
                self.assertTrue(res_high.executed)
                self.assertEqual(await mem.get_divine_favor("P01"), 25)
                self.assertEqual(await mem.get_reputation("P01", "valoria_guild"), rep_before + 20)
                self.assertIn("+0 Divine Favor", res_high.speech_override)
            finally:
                await mem.close()


class TestPr3ReviewFixes(unittest.IsolatedAsyncioTestCase):
    async def test_god_speech_matches_en_vi_and_saves_actual_spoken_speech(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:gold_ingot": 16}}
            rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "V1"], inventories=inv))
            brain = FakeBrain(decision=NpcDecision("Draft ignored.", "solemn", "divine_offering", {"kind": "tribute"}, 0, ""))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon, brain=brain)
            try:
                director.online_players = {"P01", "V1"}
                director.player_positions = {p: (0.5, 70.0, 0.5, "minecraft:overworld") for p in director.online_players}

                # 1. Vietnamese tribute -> Vietnamese speech + actual spoken text stored in memory
                await director._talk_to_god("P01", "tôi muốn cống nạp vàng")
                tellraws_vi = [c for c in rcon.log if "tellraw" in c and "Đức Tin" in c]
                self.assertTrue(tellraws_vi, f"Expected Vietnamese tribute reply, got: {rcon.log}")
                self.assertFalse(any("Thy tribute is weighed" in c for c in rcon.log if "tellraw" in c))
                turns = await mem.get_recent_turns("god_aetherion", "P01", limit=4)
                assistant_turns = [t["content"] for t in turns if t["role"] == "assistant"]
                self.assertTrue(assistant_turns and "Đức Tin" in assistant_turns[-1])
                self.assertNotIn("Draft ignored.", assistant_turns[-1])

                # 2. English dawn plea with voter -> English vote reply + actual spoken text stored in memory
                rcon.log.clear()
                director.brain = FakeBrain(decision=NpcDecision("Dawn is already here!", "solemn", "set_time_day", {}, 0, ""))
                director.guardrails.sky_vote_duration_sec = 0.2
                await director._talk_to_god("P01", "please make it day")
                self.assertTrue(
                    any("I am asking the other travelers" in c for c in rcon.log if "tellraw" in c),
                    f"Expected English vote reply, got: {rcon.log}",
                )
                self.assertFalse(any("Ta đang hỏi ý" in c for c in rcon.log if "tellraw" in c))
                turns2 = await mem.get_recent_turns("god_aetherion", "P01", limit=6)
                assistant_turns2 = [t["content"] for t in turns2 if t["role"] == "assistant"]
                self.assertTrue(assistant_turns2 and "I am asking the other travelers" in assistant_turns2[-1])
                self.assertNotIn("Dawn is already here!", assistant_turns2[-1])
            finally:
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()

    async def test_sky_vote_lock_blocks_race_during_ritual_apply(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            entered_apply = asyncio.Event()
            release_apply = asyncio.Event()
            orig_replies = default_rcon_replies(players=["Req", "Other", "V1"])
            rcon = FakeRcon(replies=orig_replies)
            orig_cmd = rcon.command

            async def _slow_time_cmd(cmd: str) -> str:
                if cmd == "time set day":
                    entered_apply.set()
                    await release_apply.wait()
                return await orig_cmd(cmd)

            rcon.command = _slow_time_cmd  # type: ignore[method-assign]
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                director.guardrails.sky_vote_duration_sec = 0.05
                res = await director.guardrails.execute_god_tool(
                    "Req", "set_time_day", {}, live_world={"overworld_active_voters": ["V1"]}
                )
                self.assertTrue(res.executed)
                vote = director.guardrails.active_sky_vote
                assert vote is not None and vote.task is not None

                # Wait until _resolve_sky_vote is actively inside _apply_sky_ritual("time set day")
                await asyncio.wait_for(entered_apply.wait(), timeout=2.0)

                # Launch concurrent requests from same player (weather) and another player (dawn)
                req_weather_task = asyncio.create_task(
                    director.guardrails.execute_god_tool("Req", "set_weather_clear", {}, live_world={"overworld_active_voters": []})
                )
                other_day_task = asyncio.create_task(
                    director.guardrails.execute_god_tool("Other", "set_time_day", {}, live_world={"overworld_active_voters": []})
                )
                await asyncio.sleep(0.05)
                release_apply.set()

                res_req_weather, res_other_day = await asyncio.gather(req_weather_task, other_day_task)
                await vote.task
                self.assertFalse(res_req_weather.executed, f"Same player bypassed 1/day limit: {res_req_weather}")
                self.assertFalse(res_other_day.executed, f"Other player bypassed 30m global CD: {res_other_day}")
            finally:
                release_apply.set()
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()

    async def test_global_daily_cap_of_4_and_single_active_vote_enforced(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            players = ["P1", "P2", "P3", "P4", "P5"]
            rcon = FakeRcon(replies=default_rcon_replies(players=players))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                assert mem._db is not None
                for p in players[:4]:
                    await mem._db.execute("UPDATE cooldowns SET expires_at = 0 WHERE key = 'god:time'")
                    await mem._db.commit()
                    res = await director.guardrails.execute_god_tool(p, "set_time_day", {}, live_world={"overworld_active_voters": []})
                    self.assertTrue(res.executed, f"Expected {p} within 4/day global cap, got {res}")
                await mem._db.execute("UPDATE cooldowns SET expires_at = 0 WHERE key = 'god:time'")
                await mem._db.commit()
                res5 = await director.guardrails.execute_god_tool("P5", "set_time_day", {}, live_world={"overworld_active_voters": []})
                self.assertFalse(res5.executed)
                self.assertIn("daily limit of 4", res5.note)

                # Single active vote at a time (use fresh players P6/P7 who still have their 1/day quota)
                director.guardrails.sky_vote_duration_sec = 0.5
                r_first = await director.guardrails.execute_god_tool("P6", "set_weather_clear", {}, live_world={"overworld_active_voters": ["P7"]})
                self.assertTrue(r_first.executed, r_first.note)
                r_second = await director.guardrails.execute_god_tool("P7", "set_weather_clear", {}, live_world={"overworld_active_voters": ["P6"]})
                self.assertFalse(r_second.executed)
                self.assertIn("already awaiting", r_second.note)
            finally:
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()

    async def test_sky_vote_rcon_failure_notifies_and_preserves_daily_quota(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies(players=["Req", "V1"])

            def _boom(_cmd: str) -> str:
                raise RconError("lost")

            replies["time set day"] = _boom
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                director.guardrails.sky_vote_duration_sec = 0.05
                res = await director.guardrails.execute_god_tool(
                    "Req", "set_time_day", {}, live_world={"overworld_active_voters": ["V1"]}
                )
                self.assertTrue(res.executed)
                vote = director.guardrails.active_sky_vote
                assert vote is not None and vote.task is not None
                await vote.task
                self.assertIsNone(director.guardrails.active_sky_vote)
                ok_p, _ = await mem.check_cooldown("god:sky_player:req", daily_limit=1)
                self.assertTrue(ok_p)
                self.assertTrue(
                    any("try again" in c.lower() for c in rcon.log if "tellraw" in c),
                    f"Expected failure notice asking player to try again, got: {rcon.log}",
                )
            finally:
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()

    async def test_rcon_error_on_activity_never_bypasses_pvp_spawn_protection(self) -> None:
        import time

        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies(players=["P01"])

            def _err(_cmd: str) -> str:
                raise RconError("timeout")

            replies["humanai activity "] = _err
            rcon = FakeRcon(replies=replies)
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                director._snapshot_ts = 0.0  # force live RCON query
                with self.assertRaises(RconError):
                    await director._is_player_protected_from_pvp_spawn("P01", time.time())
            finally:
                await mem.close()

    async def test_rcon_error_on_voter_activity_defaults_to_active(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            replies = default_rcon_replies(players=["Req", "V1"])

            def _err(_cmd: str) -> str:
                raise RconError("timeout")

            replies["humanai activity "] = _err
            rcon = FakeRcon(replies=replies)
            brain = FakeBrain(decision=NpcDecision("Checking skies.", "solemn", "set_time_day", {}, 0, ""))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon, brain=brain)
            try:
                director.online_players = {"Req", "V1"}
                director.player_positions = {p: (0.5, 70.0, 0.5, "minecraft:overworld") for p in director.online_players}
                voters = await director._get_overworld_active_voters("Req")
                self.assertEqual(voters, ["V1"])
                voters_g = await director.guardrails._collect_overworld_active_voters(
                    "Req", {"other_players": [{"name": "V1", "dim": "minecraft:overworld"}]}
                )
                self.assertEqual(voters_g, ["V1"])
                director.guardrails.sky_vote_duration_sec = 0.2
                await director._talk_to_god("Req", "please make it day")
                self.assertIsNotNone(director.guardrails.active_sky_vote)
            finally:
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()

    async def test_nfd_vietnamese_objection_cancels_vote(self) -> None:
        import unicodedata

        with tempfile.TemporaryDirectory() as td:
            rcon = FakeRcon(replies=default_rcon_replies(players=["Req", "V1"]))
            director, mem, _, _ = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                director.guardrails.sky_vote_duration_sec = 0.5
                await director.guardrails.execute_god_tool(
                    "Req", "set_time_day", {}, live_world={"overworld_active_voters": ["V1"]}
                )
                vote = director.guardrails.active_sky_vote
                assert vote is not None and vote.task is not None
                nfd_khong = unicodedata.normalize("NFD", "không")
                self.assertNotEqual(nfd_khong, "không")
                await director.handle_log_event(LogEvent("chat", "V1", nfd_khong))
                await vote.task
                self.assertIsNone(director.guardrails.active_sky_vote)
                self.assertNotIn("time set day", rcon.log)
            finally:
                await director.guardrails.cancel_pending_sky_vote()
                await mem.close()


if __name__ == "__main__":
    unittest.main()
