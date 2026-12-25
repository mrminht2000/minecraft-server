"""RED->GREEN unit tests for Phase HT.6 (Aldric's Quest Ledger, Crow Letters, Atomic Abandon, Quest Guides)."""

from __future__ import annotations

import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from src.fallback_engine import FallbackContext, fallback_decide
from src.llm_brain import NpcDecision
from src.memory_store import MemoryStore
from src.quest_ledger import QuestGuideBook, detect_quest_chat_intent
from src.world_director import (
    REDEMPTION_QUEST_POOLS,
    REGULAR_QUEST_POOLS,
    ActiveRoleNpc,
    ActiveRoamingNpc,
)
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


def _tellraw_lines(rcon: FakeRcon, player: str) -> list[str]:
    prefix = f"tellraw {player} "
    return [c for c in rcon.log if c.startswith(prefix)]


def _all_broadcast_lines(rcon: FakeRcon) -> list[str]:
    return [c for c in rcon.log if c.startswith("tellraw @a ") or c.startswith("say ")]


class TestPhaseHtQuests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_ht17_and_ht22_private_ledger_sorted_ready_first_offline_aldric_absent(self) -> None:
        """HT-17 & HT-22: !quests shows Freya, Cedric, and God quests privately, ready first, LLM offline & Aldric absent."""
        inv = {
            "P01": {"minecraft:wheat": 16, "minecraft:cobblestone": 20},
            "P02": {},
        }
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"], inventories=inv))
        brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        brain.is_ready = False
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            director.online_players = {"P01", "P02"}
            director.active_roles = {}  # Aldric absent!
            director.player_positions = {
                "P01": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "P02": (10.0, 64.0, 0.0, "minecraft:overworld"),
            }
            # 1 completed quest previously
            old_q = await mem.create_quest(
                "P01", "lyra", "Lyra Starweaver", "deliver_item", "minecraft:redstone", 16, 7, "Deliver 16 Redstone"
            )
            self.assertIsNotNone(old_q)
            self.assertTrue(await mem.complete_quest(int(old_q), player="P01"))

            # 3 active quests (Cedric not ready, Freya ready, God Decree active — allow >2 directly in DB for HT-17 check)
            assert mem._db is not None
            await mem._db.execute(
                """
                INSERT INTO active_quests(player, npc_id, npc_name, quest_type, target, required_count, progress, reward_emeralds, summary, status, created_at)
                VALUES
                    ('p01', 'cedric', 'Master Cedric', 'deliver_item', 'minecraft:cobblestone', 32, 0, 6, 'Deliver 32 Cobblestone', 'active', ?),
                    ('p01', 'freya', 'Freya the Harvestkeeper', 'deliver_item', 'minecraft:wheat', 16, 0, 6, 'Deliver 16 Wheat', 'active', ?),
                    ('p01', 'god_aetherion', 'Seraph Aetherion', 'slay_bandit', 'any', 1, 0, 8, 'Celestial Decree: Slay 1 Outlaw', 'active', ?)
                """,
                (time.time(), time.time(), time.time()),
            )
            await mem._db.commit()

            rcon.log.clear()
            await director._handle_chat("P01", "!quests")
            p1_lines = _tellraw_lines(rcon, "P01")
            p2_lines = _tellraw_lines(rcon, "P02")
            joined = "\n".join(p1_lines)

            self.assertEqual(p2_lines, [], "Other player must not see P01's ledger")
            self.assertEqual(_all_broadcast_lines(rcon), [], "!quests must never broadcast")
            self.assertIn("Aldric", joined)
            self.assertIn("Freya", joined)
            self.assertIn("16/16", joined)
            self.assertIn("Cedric", joined)
            self.assertIn("20/32", joined)
            self.assertIn("Seraph Aetherion", joined)
            self.assertIn("0/1", joined)
            self.assertIn("1", p1_lines[-1])  # completed count footer
            # Ready quest (Freya) must be sorted before non-ready quests (Cedric, God)
            idx_freya = next(i for i, ln in enumerate(p1_lines) if "Freya" in ln)
            idx_cedric = next(i for i, ln in enumerate(p1_lines) if "Cedric" in ln)
            self.assertLess(idx_freya, idx_cedric, "Ready quest must appear before unready quests")
        finally:
            await mem.close()

    async def test_ht18_crow_letters_dedup_spacing_defer_and_toggle_persist(self) -> None:
        """HT-18: ready & npc_near sent once each, persist across restart, deferred in AFK/combat, toggle persists."""
        inv = {"P01": {"minecraft:wheat": 16}}
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"], inventories=inv))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            director.online_players = {"P01"}
            director.player_positions = {"P01": (0.0, 64.0, 0.0, "minecraft:overworld")}
            director._snapshot_ts = time.time()
            director._snapshot_activity = {"p01": {"state": "AFK", "in_combat": False}}
            await mem.create_quest(
                "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
            )
            director.active_roles["freya"] = ActiveRoleNpc(
                npc_id="freya", mc_name="Freya", display_name="Freya the Harvestkeeper",
                tag="mc1_role_freya", dimension="minecraft:overworld",
                spawned_at=1.0, depart_at=999999.0, x=0.0, y=64.0, z=-40.0,
            )

            # 1) Deferred while AFK
            rcon.log.clear()
            await director._tick_quest_ravens(1000.0, force_item_check=True)
            self.assertEqual(_tellraw_lines(rcon, "P01"), [], "Raven must defer while player is AFK")

            # 2) Deferred while in combat
            director._snapshot_activity = {"p01": {"state": "ACTIVE", "in_combat": True}}
            await director._tick_quest_ravens(1065.0, force_item_check=True)
            self.assertEqual(_tellraw_lines(rcon, "P01"), [], "Raven must defer while player is in combat")

            # 3) Back ACTIVE: ready fires immediately; npc_near waits for 10m spacing (unless ready)
            director._snapshot_activity = {"p01": {"state": "ACTIVE", "in_combat": False}}
            await director._tick_quest_ravens(1130.0, force_item_check=True)
            lines = _tellraw_lines(rcon, "P01")
            self.assertEqual(len(lines), 1, f"Expected 1 ready raven only (npc_near spaced): {lines}")
            self.assertIn("Freya", lines[0])

            # 4) After 10m spacing, npc_near fires once (also test second quest ready bypasses 10m gap)
            rcon.log.clear()
            await director._tick_quest_ravens(1740.0, force_item_check=True)
            near_lines = _tellraw_lines(rcon, "P01")
            self.assertEqual(len(near_lines), 1, f"Expected 1 npc_near raven: {near_lines}")
            self.assertIn("40", near_lines[0])
            self.assertIn("north", near_lines[0].lower())

            # 5) Restart on SAME SQLite DB: neither ready nor npc_near repeats!
            await mem.close()
            director2, mem2, _, _ = await make_director(self.tmp_dir, rcon=rcon)
            try:
                director2.online_players = {"P01"}
                director2.player_positions = {"P01": (0.0, 64.0, 0.0, "minecraft:overworld")}
                director2._snapshot_ts = time.time()
                director2._snapshot_activity = {"p01": {"state": "ACTIVE", "in_combat": False}}
                director2.active_roles["freya"] = director.active_roles["freya"]
                rcon.log.clear()
                await director2._tick_quest_ravens(2500.0, force_item_check=True)
                self.assertEqual(_tellraw_lines(rcon, "P01"), [], "Dedup must survive restart")

                # 6) !quests off persists across restart and suppresses new ravens; !quests on re-enables
                await director2._handle_chat("P01", "!quests off")
                await mem2.create_quest(
                    "P01", "cedric", "Master Cedric", "deliver_item", "minecraft:cobblestone", 16, 6, "Deliver 16 Cobblestone"
                )
                await mem2.close()

                inv["P01"]["minecraft:cobblestone"] = 16
                director3, mem3, _, _ = await make_director(self.tmp_dir, rcon=rcon)
                try:
                    director3.online_players = {"P01"}
                    director3.player_positions = {"P01": (0.0, 64.0, 0.0, "minecraft:overworld")}
                    director3._snapshot_ts = time.time()
                    director3._snapshot_activity = {"p01": {"state": "ACTIVE", "in_combat": False}}
                    rcon.log.clear()
                    await director3._tick_quest_ravens(3200.0, force_item_check=True)
                    self.assertEqual(_tellraw_lines(rcon, "P01"), [], "!quests off must persist across restart")

                    await director3._handle_chat("P01", "!quests on")
                    rcon.log.clear()
                    await director3._tick_quest_ravens(3265.0, force_item_check=True)
                    self.assertEqual(len(_tellraw_lines(rcon, "P01")), 1, "!quests on must re-enable ravens")
                finally:
                    await mem3.close()
            finally:
                if mem2._db is not None:
                    await mem2.close()
        finally:
            if mem._db is not None:
                await mem.close()

    async def test_ht19_live_inventory_recount_drops_ready_status(self) -> None:
        """HT-19: Removing wheat from inventory drops Ready! status on next !quests check."""
        inv = {"P01": {"minecraft:wheat": 16}}
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"], inventories=inv))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            await mem.create_quest(
                "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
            )
            rcon.log.clear()
            await director._handle_chat("P01", "!quests")
            first = "\n".join(_tellraw_lines(rcon, "P01"))
            self.assertIn("16/16", first)
            self.assertIn("Ready", first)

            # Player puts 12 wheat into a chest -> only 4 remain!
            inv["P01"]["minecraft:wheat"] = 4
            rcon.log.clear()
            await director._handle_chat("P01", "!quests")
            second = "\n".join(_tellraw_lines(rcon, "P01"))
            self.assertIn("4/16", second)
            self.assertNotIn("Ready", second)
        finally:
            await mem.close()

    async def test_ht20_abandon_frees_slot_and_blocks_same_npc_30m(self) -> None:
        """HT-20: 2 quests -> abandon 1 w/ confirm -> accept from other NPC works -> same NPC blocked 30m -> allowed after 30m."""
        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            await mem.create_quest(
                "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
            )
            await mem.create_quest(
                "P01", "cedric", "Master Cedric", "deliver_item", "minecraft:cobblestone", 32, 6, "Deliver 32 Cobblestone"
            )
            # Abandon Freya via command + confirm
            await director._handle_chat("P01", "!quests drop freya")
            self.assertEqual(len(await mem.get_active_quests("P01")), 2, "Must wait for confirm")
            await director._handle_chat("P01", "yes")
            self.assertEqual(len(await mem.get_active_quests("P01")), 1)
            self.assertEqual((await mem.get_active_quests("P01"))[0]["npc_id"], "cedric")

            # Accept from another NPC (Lyra) immediately succeeds!
            ok_lyra, _note, _r, _m = await director._offer_dynamic_quest_detailed("P01", "lyra", "Lyra Starweaver")
            self.assertTrue(ok_lyra)

            # Drop Lyra to free a slot, then verify Freya is blocked for 30m!
            await director._handle_chat("P01", "!quests drop lyra")
            await director._handle_chat("P01", "yes")
            ok_freya_early, _n2, reason2, _m2 = await director._offer_dynamic_quest_detailed("P01", "freya", "Freya the Harvestkeeper")
            self.assertFalse(ok_freya_early)
            self.assertEqual(reason2, "abandon_cooldown")

            # Fast-forward Freya's cooldown past 30 minutes -> succeeds!
            assert mem._db is not None
            await mem._db.execute(
                "UPDATE cooldowns SET expires_at = ? WHERE key = ?",
                (time.time() - 1.0, "quest_abandon:freya:p01"),
            )
            await mem._db.commit()
            ok_freya_late, _n3, _r3, _m3 = await director._offer_dynamic_quest_detailed("P01", "freya", "Freya the Harvestkeeper")
            self.assertTrue(ok_freya_late)
        finally:
            await mem.close()

    async def test_ht21_100_concurrent_complete_vs_abandon_races(self) -> None:
        """HT-21: 100 concurrent complete vs abandon races at DB level and WorldDirector level: 0 double rewards, 0 lost items."""
        # A) Pure DB level (50 races)
        mem = MemoryStore(self.tmp_dir / "race.db")
        await mem.init()
        try:
            for i in range(50):
                qid = await mem.create_quest(
                    f"Racer{i}", "freya", "Freya", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
                )
                self.assertIsNotNone(qid)
                res_c, res_a = await asyncio.gather(
                    mem.complete_quest(int(qid), player=f"Racer{i}"),
                    mem.abandon_quest(f"Racer{i}", int(qid)),
                )
                self.assertNotEqual(bool(res_c), bool(res_a), f"DB race {i} broke mutual exclusion: c={res_c}, a={res_a}")
        finally:
            await mem.close()

        # B) WorldDirector level (50 races) with item count tracking
        inv = {"P01": {"minecraft:wheat": 16, "minecraft:emerald": 0}}
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"], inventories=inv))
        director, mem2, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            for i in range(50):
                inv["P01"]["minecraft:wheat"] = 16
                inv["P01"]["minecraft:emerald"] = 0
                rcon.log.clear()
                # Clear daily cap for clean 50-race loop
                assert mem2._db is not None
                await mem2._db.execute("DELETE FROM cooldowns")
                await mem2._db.commit()
                qid = await mem2.create_quest(
                    "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
                )
                self.assertIsNotNone(qid)
                q_row = (await mem2.get_active_quests("P01", npc_id="freya"))[0]
                comp_res, ab_res = await asyncio.gather(
                    director._try_complete_quest_detailed("P01", "freya", "Freya the Harvestkeeper"),
                    director._abandon_quest_with_lock("P01", q_row),
                )
                comp_ok = comp_res[0]
                self.assertNotEqual(comp_ok, ab_res, f"Director race {i}: comp={comp_ok}, ab={ab_res}")
                em_gives = [c for c in rcon.log if c.startswith("give P01 minecraft:emerald ")]
                if comp_ok:
                    self.assertEqual(len(em_gives), 1, f"Race {i}: must reward exactly once")
                    self.assertEqual(inv["P01"]["minecraft:wheat"], 0)
                else:
                    self.assertEqual(len(em_gives), 0, f"Race {i}: abandoned quest must not reward")
                    self.assertEqual(inv["P01"]["minecraft:wheat"], 16, f"Race {i}: items must not be lost")
        finally:
            await mem2.close()

    async def test_ht23_30_bilingual_queries_offline_and_llm_no_item_loss(self) -> None:
        """HT-23: 30 real EN / accented VI / unaccented VI quest queries -> >=28/30 correct intent & exact numbers, 0 items taken."""
        queries: list[tuple[str, str]] = [
            # quest_info_list (12)
            ("what are my quests", "quest_info_list"),
            ("show my active quests", "quest_info_list"),
            ("list my tasks please", "quest_info_list"),
            ("how many wheat left", "quest_info_list"),
            ("what is the reward for my task", "quest_info_list"),
            ("ta đang có nhiệm vụ gì", "quest_info_list"),
            ("nhiệm vụ của tôi còn thiếu bao nhiêu", "quest_info_list"),
            ("xem sổ nhiệm vụ", "quest_info_list"),
            ("thưởng gì vậy", "quest_info_list"),
            ("dang co nhiem vu gi", "quest_info_list"),
            ("con thieu bao nhieu", "quest_info_list"),
            ("xem so nhiem vu", "quest_info_list"),
            # quest_info_where (6)
            ("where is Freya", "quest_info_where"),
            ("where do I turn in my quest", "quest_info_where"),
            ("trả nhiệm vụ ở đâu", "quest_info_where"),
            ("Freya đang ở đâu", "quest_info_where"),
            ("tra nhiem vu o dau", "quest_info_where"),
            ("Freya dang o dau", "quest_info_where"),
            # quest_info_guide (6)
            ("where do I get pumpkins", "quest_info_guide"),
            ("how to get wheat fast", "quest_info_guide"),
            ("kiếm bí ngô ở đâu", "quest_info_guide"),
            ("làm sao kiếm lúa mì", "quest_info_guide"),
            ("kiem bi ngo o dau", "quest_info_guide"),
            ("lam sao kiem lua mi", "quest_info_guide"),
            # abandon_quest (6)
            ("abandon my quest", "abandon_quest"),
            ("drop Freya's task", "abandon_quest"),
            ("ta bỏ việc này nhé", "abandon_quest"),
            ("hủy nhiệm vụ Freya", "abandon_quest"),
            ("bo nhiem vu nay", "abandon_quest"),
            ("huy nhiem vu freya", "abandon_quest"),
        ]
        self.assertEqual(len(queries), 30)

        hits_offline = 0
        for msg, expected in queries:
            got, _hint = detect_quest_chat_intent(msg)
            if got == expected:
                hits_offline += 1
        self.assertGreaterEqual(hits_offline, 28, f"Offline intent accuracy {hits_offline}/30 < 28")

        # Also test via _talk_to_role_npc with offline fallback + wrong-LLM complete_quest guard!
        inv = {"P01": {"minecraft:wheat": 16}}
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"], inventories=inv))
        brain = FakeBrain(decision=NpcDecision("Checking!", "friendly", "complete_quest", {}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            await mem.create_quest(
                "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
            )
            # Asking info even when LLM erroneously returns complete_quest MUST NOT take wheat!
            await director._talk_to_role_npc("P01", "freya", "what are my quests")
            self.assertEqual(inv["P01"]["minecraft:wheat"], 16, "Info query must never consume items")
            self.assertEqual(len(await mem.get_active_quests("P01")), 1)
            out = "\n".join(_tellraw_lines(rcon, "P01"))
            self.assertIn("16/16", out)
            # LLM user_context must carry exact server ledger numbers and grounded quest guide
            uc = brain.calls[-1]["user_context"]
            self.assertIn("EXACT SERVER QUEST LEDGER", uc)
            self.assertIn("16/16", uc)
            self.assertIn("QUEST GUIDE", uc)
        finally:
            await mem.close()

    async def test_ht24_quest_guides_complete_rotation_no_coords_and_worker_hint(self) -> None:
        """HT-24: Every pool target + God decree has >=2 EN & >=2 VI tips, rotates, leaks no coords, respects self_only."""
        book = QuestGuideBook(Path(__file__).resolve().parent.parent / "personas" / "quest_guides.yaml")
        all_targets: set[tuple[str, str]] = {("slay_bandit", "any")}
        for pool in list(REGULAR_QUEST_POOLS.values()) + list(REDEMPTION_QUEST_POOLS.values()):
            for qtype, target, _cnt, _rew, _sum in pool:
                all_targets.add((qtype, target))

        for qtype, target in sorted(all_targets):
            entry = book.get_guide(qtype, target)
            self.assertIsNotNone(entry, f"Missing quest guide for {(qtype, target)}")
            assert entry is not None
            self.assertGreaterEqual(len(entry["tips_en"]), 2, f"<2 EN tips for {(qtype, target)}")
            self.assertGreaterEqual(len(entry["tips_vi"]), 2, f"<2 VI tips for {(qtype, target)}")

        # Rotation without repeating last tip
        t1 = book.next_tip("P01", "deliver_item", "minecraft:pumpkin", "en")
        t2 = book.next_tip("P01", "deliver_item", "minecraft:pumpkin", "en")
        self.assertNotEqual(t1, t2, "Sequential guide tips must rotate without repeating")

        # Worker hint ONLY when that worker is hired and NOT self_only
        no_hire = book.next_tip("P02", "deliver_item", "minecraft:wheat", "en", hired_workers=set(), self_only=False)
        with_hire = book.next_tip("P03", "deliver_item", "minecraft:wheat", "en", hired_workers={"tomas"}, self_only=False)
        self_only_tip = book.next_tip("P04", "deliver_item", "minecraft:wheat", "en", hired_workers={"tomas"}, self_only=True)
        self.assertNotIn("Tomas", no_hire)
        self.assertIn("Tomas", with_hire)
        self.assertNotIn("Tomas", self_only_tip)

        # slay_bandit guide must NEVER reveal hidden PvP coords
        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            director.active_roaming["garrett"] = ActiveRoamingNpc(
                npc_id="garrett", mc_name="Garrett", display_name="Garrett", tag="mc1_garrett",
                dimension="minecraft:overworld", tier=1, is_bandit=True, stance="hostile",
                spawned_at=1.0, last_interaction=1.0, x=1337.0, y=64.0, z=-2468.0,
            )
            await mem.create_quest("P01", "orin", "Orin Ironforge", "slay_bandit", "any", 1, 10, "Slay 1 brigand")
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "orin", "how do I complete this bandit task?")
            out = "\n".join(rcon.log)
            self.assertNotIn("1337", out)
            self.assertNotIn("2468", out)
        finally:
            await mem.close()

    async def test_ht25_ambiguous_phrases_and_llm_abandon_never_drop_without_confirm(self) -> None:
        """HT-25: 'thôi', 'khỏi', 'mệt quá' and LLM-returned abandon_quest never abandon without 30s confirmation."""
        for ambiguous in ("thôi", "khỏi", "mệt quá", "thoi", "khoi", "met qua"):
            intent, _ = detect_quest_chat_intent(ambiguous)
            self.assertNotEqual(intent, "abandon_quest", f"Ambiguous phrase {ambiguous!r} must not trigger abandon")
            dec = fallback_decide(FallbackContext(npc_id="freya", player="P01", message=ambiguous, active_quest_summary="Deliver 16 Wheat"), "")
            self.assertNotEqual(dec.tool, "abandon_quest")

        brain = FakeBrain(decision=NpcDecision("Dropping it.", "friendly", "abandon_quest", {}, 0, ""))
        brain.is_ready = True
        director, mem, _, _ = await make_director(self.tmp_dir, brain=brain)
        try:
            await mem.create_quest(
                "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
            )
            await director._talk_to_role_npc("P01", "freya", "ta bỏ việc này nhé")
            self.assertEqual(len(await mem.get_active_quests("P01")), 1, "Must NOT abandon before explicit confirmation")
        finally:
            await mem.close()

    async def test_ht26_and_ht27_scoping_and_wrong_player_confirm_ignored(self) -> None:
        """HT-26 & HT-27: Aldric drops any quest (asks if ambiguous), giver drops own + guides, other NPC refuses, Player B cannot confirm Player A."""
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        brain.is_ready = False
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        try:
            await mem.create_quest(
                "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
            )
            await mem.create_quest(
                "P01", "cedric", "Master Cedric", "deliver_item", "minecraft:cobblestone", 32, 6, "Deliver 32 Cobblestone"
            )

            # Unrelated NPC (Barnaby) refuses abandon and points to Aldric
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "barnaby", "abandon my quest")
            out_b = "\n".join(rcon.log)
            self.assertIn("Aldric", out_b)
            self.assertEqual(len(await mem.get_active_quests("P01")), 2)

            # Aldric asked vaguely with 2 quests -> asks which one, does not arm pending abandon
            rcon.log.clear()
            await director._talk_to_role_npc("P01", "aldric", "abandon my quest")
            out_a = "\n".join(rcon.log)
            self.assertIn("Freya", out_a)
            self.assertIn("Cedric", out_a)

            # Aldric asked specifically for Cedric -> arms pending abandon
            await director._talk_to_role_npc("P01", "aldric", "drop Cedric's quest")
            # Player B says "ừ" and "yes" -> MUST NOT affect P01!
            await director._handle_chat("P02", "ừ")
            await director._handle_chat("P02", "yes")
            self.assertEqual(len(await mem.get_active_quests("P01")), 2, "Player B must never confirm Player A's abandon")

            # Player A confirms -> Cedric dropped!
            await director._handle_chat("P01", "yes")
            remaining = await mem.get_active_quests("P01")
            self.assertEqual([q["npc_id"] for q in remaining], ["freya"])

            # Quest-giver (Freya) can abandon her own quest after confirmation;
            # an active chat session with another NPC must NOT confirm Freya's drop,
            # while explicit "@freya yes" MUST work!
            await director._talk_to_role_npc("P01", "freya", "ta bỏ việc này nhé")
            director._chat_sessions["p01"] = {"kind": "role", "npc_id": "barnaby", "expires_at": time.time() + 45.0}
            await director._handle_chat("P01", "yes")
            self.assertEqual(len(await mem.get_active_quests("P01")), 1, "Different NPC session must not confirm Freya drop")
            await director._handle_chat("P01", "@freya yes")
            self.assertEqual(await mem.get_active_quests("P01"), [])
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
