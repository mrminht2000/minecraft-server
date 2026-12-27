"""HT.1, HT.2, HT.5 tests: concise Fantasy messages catalog, language config, and notice hygiene."""

from __future__ import annotations

import json
import logging
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.fakes import FakeRcon, PERSONAS_DIR, default_rcon_replies, make_director


FORBIDDEN_STAT_PATTERNS = (
    re.compile(r"%"),
    re.compile(r"\bHP\b"),
    re.compile(r"\bArmor\b"),
    re.compile(r"Lv\."),
    re.compile(r"\bRank\s*\d", re.IGNORECASE),
    re.compile(r"\bTier\s*\d", re.IGNORECASE),
    re.compile(r"[+-]\d+\s*(?:Rep|Trust|Favor|Reputation)\b", re.IGNORECASE),
    re.compile(r"pvp-free", re.IGNORECASE),
)

ALL_CAPS_PHRASE_RE = re.compile(r"\b[A-Z]{2,}(?:\s+[A-Z]{2,}){1,}\b")

WORST_CASE_KWARGS = {
    "npc": "",
    "player": "",
    "dir": "Northeast",
    "dist": "999",
    "weakness": "những đòn bổ từ trên cao",
    "time": "23h 59m",
    "price": "64 Emeralds",
    "item": "64 Cobblestone",
    "items": "Iron Sword, 3 Emeralds",
    "count": "3",
    "needed": "2",
    "ritual": "clear skies",
    "era": "The Diamond Age",
    "tier": "5",
    "target": "",
    "owner": "",
    "reason": "out of bounds",
    "names": "",
    "n": "3",
    "blocks": "6000",
    "hours": "3",
    "have": "16",
    "req": "32",
    "mats": "61725 polished blackstone bricks, 1544 torch",
    "start": "-12345 319 -12345",
    # Hired workers
    "rate": "128",
    "skill": "scouting",
    "where": "Cách 999 khối hướng đông bắc.",
    "animals": "16",
    "map_rate": "10",
    "cost": "128",
    "quote": "",
    "next": "",
    "merchant": "Barnaby",
    "limit": "128x64x128",
    "units": "12345",
    "what": "crops harvested",
    "funds": "640",
    "pos": "3",
    "eta": "60",
    "why": "",
    "earned": "256",
    "cap": "",
    "fee": "30",
    "left": "128",
    "at": "",
    "x": "-1234",
    "y": "64",
    "z": "-1234",
    "emeralds": "128",
    "remaining": "9",
    "wages": "128",
    "labels": "redstone, ores",
    "plan": "",
    "size": "128x64x128",
    "extra": "Isolde",
    "extra_rate": "36",
    "reserve": "128",
    "summary": "",
    "ores": "",
    "common": "16",
    "mid": "8",
    "rare": "1",
    "length": "1024",
    "profile": "2x3",
    "minutes": "20",
    "scout_hint": "4",
    "explorer_map": "10",
    "treasure_map": "12",
    "map_fill": "8",
    "guide": "500",
    "stacks": "54",
    "crops": "128",
    "ore": "diamond",
    "step": "1024",
}


class TestPhaseHtMessages(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._td.name)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_ht1_messages_catalog_audit_and_fallbacks(self) -> None:
        from src.messages import MessageCatalog

        cat = MessageCatalog.load(PERSONAS_DIR / "messages.yaml", default_lang="en")
        self.assertGreaterEqual(len(cat.messages), 25)

        for key, entry in cat.messages.items():
            self.assertIn("en", entry, f"Missing 'en' in messages.{key}")
            self.assertIn("vi", entry, f"Missing 'vi' in messages.{key}")
            for lang in ("en", "vi"):
                variants = entry[lang]
                if isinstance(variants, str):
                    variants = [variants]
                self.assertTrue(variants, f"Empty {lang} variant list in messages.{key}")
                for idx, raw in enumerate(variants):
                    rendered = raw.format(**WORST_CASE_KWARGS)
                    for ln in rendered.splitlines():
                        self.assertLessEqual(
                            len(ln),
                            90,
                            f"messages.{key}.{lang}[{idx}] too long ({len(ln)} chars): {ln!r}",
                        )
                        for pat in FORBIDDEN_STAT_PATTERNS:
                            self.assertIsNone(
                                pat.search(ln),
                                f"messages.{key}.{lang}[{idx}] matched forbidden {pat.pattern!r}: {ln!r}",
                            )
                        self.assertIsNone(
                            ALL_CAPS_PHRASE_RE.search(ln),
                            f"messages.{key}.{lang}[{idx}] contains ALL-CAPS phrase: {ln!r}",
                        )

        # Weakness short phrases (EN + VI, zero '%')
        expected_en = {
            "fire": "fire",
            "ranged": "arrows",
            "water": "water and rain",
            "crit": "falling blows",
            "daylight": "open daylight",
        }
        expected_vi = {
            "fire": "lửa",
            "ranged": "cung tên",
            "water": "nước và mưa",
            "crit": "những đòn bổ từ trên cao",
            "daylight": "ánh mặt trời",
        }
        for code, phrase in expected_en.items():
            self.assertEqual(cat.weakness_phrase(code, "en"), phrase)
            self.assertNotIn("%", cat.weakness_phrase(code, "en"))
        for code, phrase in expected_vi.items():
            self.assertEqual(cat.weakness_phrase(code, "vi"), phrase)
            self.assertNotIn("%", cat.weakness_phrase(code, "vi"))

        # Missing key & missing placeholder fallback to EN + WARNING without crashing
        with self.assertLogs("mc1.messages", level=logging.WARNING):
            res_missing = cat.format("nonexistent_key_xyz", lang="vi")
        self.assertIsInstance(res_missing, str)

        with self.assertLogs("mc1.messages", level=logging.WARNING):
            res_ph = cat.format("nemesis_promoted", lang="vi")  # missing {npc}, {weakness}
        self.assertTrue(res_ph)

        # Banned bark words exist in both languages
        self.assertIn("en", cat.banned_bark_words)
        self.assertIn("vi", cat.banned_bark_words)
        self.assertGreaterEqual(len(cat.banned_bark_words["en"]), 4)
        self.assertGreaterEqual(len(cat.banned_bark_words["vi"]), 4)

    async def test_ht2_nemesis_rank_up_only_notifies_when_rank_increases(self) -> None:
        from src.log_watcher import LogEvent

        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            director.online_players = {"P01"}
            n1 = await mem.promote_nemesis("riven", "P01")
            self.assertTrue(n1["rank_up"])
            self.assertEqual(n1["rank"], 1)

            n2 = await mem.promote_nemesis("riven", "P01")
            self.assertFalse(n2["rank_up"])
            self.assertEqual(n2["rank"], 1)

            # Now test end-to-end via npc_victory event on a fresh bandit
            rcon.log.clear()
            await director.handle_log_event(LogEvent("npc_victory", "P01", "Garrett"))
            notices_1 = [c for c in rcon.log if c.startswith("tellraw P01 ") and "[Valoria]" in c]
            self.assertEqual(len(notices_1), 1, f"Expected 1 rank-up notice, got: {notices_1}")
            self.assertIn("grows stronger", notices_1[0])
            self.assertNotIn("%", notices_1[0])
            self.assertNotIn("HP", notices_1[0])
            self.assertNotIn("Armor", notices_1[0])
            self.assertNotIn("Rank", notices_1[0])

            rcon.log.clear()
            await director.handle_log_event(LogEvent("npc_victory", "P01", "Garrett"))
            notices_2 = [c for c in rcon.log if c.startswith("tellraw P01 ") and "[Valoria]" in c]
            self.assertEqual(notices_2, [], f"2nd death in 24h must send NO system notice, got: {notices_2}")
            npc_lines = [c for c in rcon.log if "execute at " in c and "tellraw " in c]
            self.assertTrue(npc_lines, "Expected NPC spoken victory line even without rank-up")
        finally:
            await mem.close()

    async def test_ht3_kill_nemesis_with_active_quest_at_most_two_chat_lines(self) -> None:
        from src.log_watcher import LogEvent
        from src.world_director import ActiveRoamingNpc

        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            director.online_players = {"P01"}
            await mem.promote_nemesis("riven", "P01")
            await mem.create_quest("P01", "orin", "Orin Ironforge", "slay_bandit", "any", 1, 10, "Slay 1 brigand")

            director.active_roaming["riven"] = ActiveRoamingNpc(
                npc_id="riven",
                mc_name="Riven",
                display_name="Riven Nightstalker",
                tag="mc1_roam_riven",
                dimension="minecraft:overworld",
                tier=2,
                is_bandit=True,
                stance="hostile",
                spawned_at=1.0,
                last_interaction=1.0,
                x=0.0,
                y=70.0,
                z=0.0,
                nemesis_rank=1,
            )

            report = json.dumps({
                "bot": "Riven",
                "player": "P01",
                "won": False,
                "duration": 30.0,
                "dmgDealt": 12.0,
                "hits": 4,
                "meleeDmg": 28.0,
                "rangedDmg": 0.0,
                "otherDmg": 0.0,
                "blocks": 0,
                "avgDist": 3.0,
                "heightDiff": 0.0,
                "unusedGapples": 0,
                "usedFire": False,
                "sprintedAway": False,
                "burstDps": 1.0,
                "adapt": 0,
            })
            rcon.log.clear()
            with patch("src.world_director.roll_loot_drops", return_value=[("minecraft:iron_ingot", 2, "2x Iron Ingot")]):
                await director.handle_log_event(LogEvent("match_report", "system", report))
                await director.handle_log_event(LogEvent("npc_killed", "P01", "Riven|FULL|0.0|70.0|0.0|minecraft:overworld"))

            chat_notices = [c for c in rcon.log if "[Valoria]" in c and "tellraw " in c]
            self.assertLessEqual(len(chat_notices), 2, f"Expected <=2 Valoria chat lines, got {len(chat_notices)}: {chat_notices}")
            joined_chat = " ".join(chat_notices)
            self.assertIn("broken", joined_chat.lower())
            self.assertNotIn("quest ready to turn in", joined_chat.lower())
            self.assertNotIn("adaptation", joined_chat.lower())

            actionbars = [c for c in rcon.log if c.startswith("title P01 actionbar ")]
            self.assertTrue(
                any("remember how you fight" in c.lower() for c in actionbars),
                f"Expected adapted actionbar, got: {actionbars}",
            )

            # At max adaptation (Lv.10), adapted_up must be False -> NO actionbar!
            tactics = await mem.get_npc_tactics("riven", "P01")
            assert tactics is not None
            await mem.upsert_npc_tactics(
                "riven",
                "P01",
                adaptation_level=10,
                wins=tactics["wins"],
                losses=tactics["losses"],
                best_fitness=tactics["best_fitness"],
                last_fitness=tactics["last_fitness"],
                policy=tactics["policy"],
                prev_policy=tactics["prev_policy"],
                lesson_note=tactics["lesson_note"],
                custom_taunt=tactics["custom_taunt"],
            )
            rcon.log.clear()
            await director.handle_log_event(LogEvent("match_report", "system", report))
            self.assertFalse(
                any("remember how you fight" in c.lower() for c in rcon.log),
                f"Lv.10 cap must NOT emit adapted actionbar: {rcon.log}",
            )
        finally:
            await mem.close()

    async def test_ht4_welcome_new_vs_returning_and_guide_command(self) -> None:
        rcon = FakeRcon(replies=default_rcon_replies(players=["Newbie"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            director.online_players = {"Newbie"}
            rcon.log.clear()
            await director._send_welcome_greeting("Newbie")
            first_lines = [c for c in rcon.log if c.startswith("tellraw Newbie ")]
            self.assertEqual(len(first_lines), 5, f"New player must get 5 lines, got {len(first_lines)}: {first_lines}")
            self.assertTrue(await mem.get_kv("welcomed:newbie"))

            # Returning player without nemesis / ready quest -> 1 line
            rcon.log.clear()
            await director._send_welcome_greeting("Newbie")
            ret_lines = [c for c in rcon.log if c.startswith("tellraw Newbie ")]
            self.assertEqual(len(ret_lines), 1, f"Returning player must get 1 line, got {ret_lines}")
            self.assertIn("Welcome back to Valoria, Newbie.", ret_lines[0])

            # Returning player WITH active Nemesis -> <= 2 lines
            await mem.promote_nemesis("riven", "Newbie")
            rcon.log.clear()
            await director._send_welcome_greeting("Newbie")
            ret_nem = [c for c in rcon.log if c.startswith("tellraw Newbie ")]
            self.assertEqual(len(ret_nem), 2, f"Returning player w/ Nemesis must get 2 lines, got {ret_nem}")

            # !guide command -> <= 8 lines
            rcon.log.clear()
            await director._handle_chat("Newbie", "!guide")
            guide_lines = [c for c in rcon.log if c.startswith("tellraw Newbie ")]
            self.assertGreaterEqual(len(guide_lines), 3)
            self.assertLessEqual(len(guide_lines), 8, f"!guide must be <=8 lines, got {len(guide_lines)}: {guide_lines}")
        finally:
            await mem.close()

    async def test_ht5_info_commands_keep_full_details(self) -> None:
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            await mem.adjust_reputation("P01", 12, faction="valoria_guild")
            await mem.adjust_reputation("P01", 5, faction="wild_rangers")
            await mem.promote_nemesis("riven", "P01")
            await mem.touch_relationship("cedric", "P01", trust_delta=15)

            rcon.log.clear()
            await director._handle_chat("P01", "!rep")
            rep_msg = " ".join(c for c in rcon.log if c.startswith("tellraw P01 "))
            self.assertIn("12", rep_msg)
            self.assertIn("Wild Rangers: 5", rep_msg)

            rcon.log.clear()
            await director._handle_chat("P01", "!nemesis")
            nem_msg = " ".join(c for c in rcon.log if c.startswith("tellraw P01 "))
            self.assertIn("Rank 1", nem_msg)
            self.assertIn("%", nem_msg)

            rcon.log.clear()
            await director._handle_chat("P01", "!bond cedric")
            bond_msg = " ".join(c for c in rcon.log if c.startswith("tellraw P01 "))
            self.assertIn("+15", bond_msg)

            rcon.log.clear()
            await director._handle_chat("P01", "!era")
            era_msg = " ".join(c for c in rcon.log if c.startswith("tellraw P01 "))
            self.assertIn("Gear Tier", era_msg)

            rcon.log.clear()
            await director._handle_chat("P01", "!safe")
            safe_msg = " ".join(c for c in rcon.log if c.startswith("tellraw P01 "))
            self.assertIn("Sanctuary & Protection", safe_msg)
        finally:
            await mem.close()

    async def test_faction_hint_stripped_and_actionbar_routing(self) -> None:
        from src.combat_harness import PlayerGearProfile
        from src.log_watcher import LogEvent
        from src.world_director import ActiveRoamingNpc

        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            await mem.upsert_faction_intel(
                "shadow_syndicate",
                "P01",
                shared_policy={"axe_shield_break": True},
                lesson="P01 turtle blocks heavily",
                source_npc="garrett",
                increment_defeat=True,
            )
            act = await director._spawn_adaptive_fake_player(
                player="P01",
                cfg=director.roaming_cfgs["riven"],
                dim="minecraft:overworld",
                anchor=(0.0, 70.0, 0.0),
                min_d=5,
                max_d=10,
                gear=PlayerGearProfile(
                    gear_tier=2,
                    has_netherite=False,
                    has_diamond=False,
                    has_elytra=False,
                    has_shield=True,
                    has_bow=False,
                    has_totem=False,
                    max_prot=2,
                    max_weapon_ench=1,
                ),
            )
            self.assertIsNotNone(act)
            assert act is not None
            self.assertNotIn("(", act.custom_taunt)
            self.assertNotIn(")", act.custom_taunt)

            # Second Wind -> actionbar without Divine Favor number
            rcon.log.clear()
            await director.handle_log_event(LogEvent("god_second_wind", "P01", ""))
            sw_ab = [c for c in rcon.log if c.startswith("title P01 actionbar ")]
            self.assertEqual(len(sw_ab), 1)
            self.assertNotIn("Divine Favor ->", sw_ab[0])
            self.assertFalse(any(c.startswith("tellraw P01 ") for c in rcon.log))

            # Companion orders -> actionbar, NOT chat tellraw
            director.brain.decision = lambda **kw: kw["fallback_fn"]()  # type: ignore[assignment]
            director.active_roaming["sera"] = ActiveRoamingNpc(
                npc_id="sera",
                mc_name="Sera",
                display_name="Sera the Shieldmaiden",
                tag="mc1_roam_sera",
                dimension="minecraft:overworld",
                tier=3,
                is_bandit=False,
                stance="follow",
                spawned_at=1.0,
                last_interaction=1.0,
                x=0.0,
                y=70.0,
                z=0.0,
                is_companion=True,
                owner_player="P01",
            )
            rcon.log.clear()
            await director._talk_to_roaming_npc("P01", director.active_roaming["sera"], "guard this post")
            comp_ab = [c for c in rcon.log if c.startswith("title P01 actionbar ")]
            self.assertTrue(comp_ab, f"Expected companion guard actionbar, got: {rcon.log}")
            self.assertFalse(
                any(c.startswith("tellraw P01 ") and "[Valoria]" in c for c in rcon.log),
                f"Companion guard must not spam chat tellraw: {rcon.log}",
            )
        finally:
            await mem.close()

    def test_ht5_config_fields_and_clamp(self) -> None:
        from src.config import Settings, load_settings

        s = Settings()
        self.assertIn(s.message_lang, {"en", "vi"})
        self.assertIsInstance(s.combat_barks, bool)
        self.assertIsInstance(s.combat_bark_llm, bool)
        self.assertGreaterEqual(s.combat_bark_seconds, 10)
        self.assertLessEqual(s.combat_bark_seconds, 120)

        with patch.dict("os.environ", {"MC1_MESSAGE_LANG": "VI", "MC1_COMBAT_BARK_SECONDS": "5"}):
            s_low = load_settings()
            self.assertEqual(s_low.message_lang, "vi")
            self.assertEqual(s_low.combat_bark_seconds, 10)
        with patch.dict("os.environ", {"MC1_MESSAGE_LANG": "jp", "MC1_COMBAT_BARK_SECONDS": "999"}):
            s_hi = load_settings()
            self.assertEqual(s_hi.message_lang, "en")
            self.assertEqual(s_hi.combat_bark_seconds, 120)
