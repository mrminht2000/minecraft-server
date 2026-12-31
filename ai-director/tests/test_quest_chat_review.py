"""Ordinary merchant chat must not be mistaken for quest questions, and asking must never hand a quest in."""

from __future__ import annotations

import logging
import tempfile
import unittest
from pathlib import Path

from src.fallback_engine import FallbackContext, fallback_decide
from src.llm_brain import NpcDecision
from src.quest_ledger import detect_quest_chat_intent, find_quest_item
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director

_WHEAT = "Deliver 16 Wheat to Freya the Harvestkeeper"

# (npc, active quest, message, expected offline tool)
_OFFLINE_CASES: tuple[tuple[str, str, str, str], ...] = (
    # Business as usual
    ("freya", "", "có nhiệm vụ gì không?", "offer_quest"),
    ("freya", "", "any quest for me?", "offer_quest"),
    ("lyra", "", "có việc gì cho ta không", "offer_quest"),
    ("orin", "", "nhận phần thưởng hạ cướp", "claim_bounty"),
    ("orin", "", "what's the reward for these bandits?", "claim_bounty"),
    ("cedric", "", "how to get a bell", "execute_trade"),
    ("cedric", "", "buy a bell", "execute_trade"),
    ("barnaby", "", "mua yên ngựa", "execute_trade"),
    ("cedric", "", "where do i find bram, i want to hire him", "hire_builder"),
    ("cedric", "", "thuê thợ xây nhà", "hire_builder"),
    ("eldrin", "", "how do I get rid of a curse", "cleanse_curse"),
    ("thorne", "", "lấy cung ở đâu", "none"),  # a bow is no archer
    ("thorne", "", "thuê finn", "hire_companion"),
    ("cedric", _WHEAT, "bỏ than vào lò giúp ta", "none"),
    ("thorne", _WHEAT, "I will not abandon you", "none"),
    ("thorne", _WHEAT, "đừng bỏ việc nhé", "none"),
    ("freya", "", "ta đang ở đâu", "none"),
    # Explicit turn-in
    ("freya", _WHEAT, "xong nhiệm vụ rồi, phần thưởng đâu", "complete_quest"),
    ("freya", _WHEAT, "trả nhiệm vụ, cho ta xin phần thưởng", "complete_quest"),
    ("freya", _WHEAT, "Here is your wheat. what's the reward?", "complete_quest"),
    ("freya", _WHEAT, "I brought the wheat", "complete_quest"),
    ("freya", _WHEAT, "I finished the task", "complete_quest"),
    ("freya", _WHEAT, "mang tới rồi đây", "complete_quest"),
    # Questions never turn a quest in
    ("freya", _WHEAT, "what quests do I have", "quest_info"),
    ("freya", _WHEAT, "do I have any active tasks", "quest_info"),
    ("freya", _WHEAT, "mình đang làm nhiệm vụ gì", "quest_info"),
    ("freya", _WHEAT, "nhiệm vụ", "quest_info"),
    ("freya", _WHEAT, "how many left?", "quest_info"),
    ("freya", _WHEAT, "còn thiếu bao nhiêu", "quest_info"),
    ("freya", _WHEAT, "thưởng gì vậy", "quest_info"),
    ("freya", _WHEAT, "ta chưa xong nhiệm vụ", "quest_info"),
    ("freya", _WHEAT, "I haven't finished the quest yet", "quest_info"),
    ("freya", _WHEAT, "làm nhiệm vụ này thế nào", "quest_info"),
    ("freya", _WHEAT, "how do I do this quest", "quest_info"),
    ("freya", _WHEAT, "where can I find wheat", "quest_info"),
    ("freya", _WHEAT, "đừng bỏ nhiệm vụ của ta", "quest_info"),
    ("freya", _WHEAT, "I don't want to abandon my quest", "quest_info"),
    ("cedric", _WHEAT, "Freya ở đâu", "quest_info"),
    ("cedric", _WHEAT, "where's Freya", "quest_info"),
    # Dropping
    ("freya", _WHEAT, "I don't want this quest anymore", "abandon_quest"),
    ("freya", _WHEAT, "ta không muốn làm nhiệm vụ này nữa", "abandon_quest"),
    ("freya", _WHEAT, "give up on the task", "abandon_quest"),
    ("aldric", _WHEAT, "drop the freya task", "abandon_quest"),
)


class TestQuestChatReview(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_dir = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        logging.disable(logging.NOTSET)

    async def _director(self, brain: FakeBrain | None = None):
        self.inv = {"P01": {"minecraft:wheat": 16}}
        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"], inventories=self.inv))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon, brain=brain)
        director.online_players = {"P01"}
        self.addAsyncCleanup(mem.close)
        return director, mem, rcon

    @staticmethod
    async def _wheat_quest(mem) -> None:
        await mem.create_quest(
            "P01", "freya", "Freya the Harvestkeeper", "deliver_item", "minecraft:wheat", 16, 6, "Deliver 16 Wheat"
        )

    def test_offline_tool_for_everyday_phrases(self) -> None:
        for npc, quest, msg, want in _OFFLINE_CASES:
            with self.subTest(npc=npc, msg=msg):
                ctx = FallbackContext(
                    npc_id=npc, player="P01", message=msg, reputation=20,
                    unclaimed_bounties=2 if npc == "orin" else 0, active_quest_summary=quest,
                )
                self.assertEqual(fallback_decide(ctx, "x").tool, want)

    def test_the_one_spoken_to_is_not_the_one_asked_for(self) -> None:
        self.assertEqual(detect_quest_chat_intent("@barnaby bạn quê ở đâu"), (None, None))
        self.assertEqual(detect_quest_chat_intent("@barnaby where is Aldric?"), ("quest_info_where", "aldric"))

    def test_item_lookup_respects_accents(self) -> None:
        for msg, want in (
            ("tao kiếm da ở đâu", "minecraft:leather"),
            ("kiếm táo ở đâu", "minecraft:apple"),
            ("tao kiem sat o dau", "minecraft:iron_ingot"),
            ("kiếm giày da ở đâu", None),
            ("sát bờ biển", None),
            ("đóng cửa lại", None),
        ):
            with self.subTest(msg=msg):
                found = find_quest_item(msg)
                self.assertEqual(found[1] if found else None, want)

    async def test_llm_turn_in_is_kept_and_llm_mistake_on_drop_is_corrected(self) -> None:
        brain = FakeBrain(decision=lambda **_: NpcDecision("Ok.", "friendly", "complete_quest", {}, 0, ""))
        brain.is_ready = True
        director, mem, _ = await self._director(brain)
        await self._wheat_quest(mem)
        await director._talk_to_role_npc("P01", "freya", "ta không muốn làm nhiệm vụ này nữa")
        self.assertEqual(self.inv["P01"]["minecraft:wheat"], 16)
        self.assertEqual(len(await mem.get_active_quests("P01")), 1)
        await director._talk_to_role_npc("P01", "freya", "trả nhiệm vụ, cho ta xin phần thưởng")
        self.assertEqual(self.inv["P01"]["minecraft:wheat"], 0)
        self.assertEqual(await mem.get_active_quests("P01"), [])

    async def test_drop_confirmation_ends_when_topic_changes(self) -> None:
        director, mem, _ = await self._director()
        await self._wheat_quest(mem)
        await director._handle_chat("P01", "!quests drop freya")
        self.assertIn("p01", director._pending_quest_abandon)
        await director._handle_chat("P01", "anyone seen my horse?")
        await director._handle_chat("P01", "ok")
        self.assertEqual(len(await mem.get_active_quests("P01")), 1)
        await director._handle_chat("P01", "!quests drop freya")
        await director._handle_chat("P01", "vâng")
        self.assertEqual(await mem.get_active_quests("P01"), [])

    async def test_god_decree_can_be_asked_dropped_and_has_cooldown(self) -> None:
        director, mem, _ = await self._director()

        async def decree() -> bool:
            res = await director.guardrails.execute_god_tool("P01", "celestial_decree", {}, live_world={}, message="")
            return res.executed

        self.assertTrue(await decree())
        self.assertIsNone(await director._god_quest_reply("P01", "clear the rain please"))
        self.assertIsNotNone(await director._god_quest_reply("P01", "@god ta đang có nhiệm vụ gì"))
        self.assertIsNotNone(await director._god_quest_reply("P01", "@god bỏ sắc lệnh này"))
        self.assertEqual(len(await mem.get_active_quests("P01")), 1)
        await director._handle_chat("P01", "@god yes")
        self.assertEqual(await mem.get_active_quests("P01"), [])
        self.assertFalse(await decree(), "dropping a decree must start the 30-minute wait")

    async def test_god_alias_works_in_drop_command(self) -> None:
        director, mem, _ = await self._director()
        await director.guardrails.execute_god_tool("P01", "celestial_decree", {}, live_world={}, message="")
        await director._handle_chat("P01", "!quests drop god")
        self.assertIn("p01", director._pending_quest_abandon)

    async def test_npc_near_letter_waits_until_items_are_ready(self) -> None:
        director, mem, _ = await self._director()
        self.inv["P01"]["minecraft:wheat"] = 0
        await self._wheat_quest(mem)
        qid = (await mem.get_active_quests("P01"))[0]["id"]
        director.player_positions["P01"] = (0.0, 70.0, 0.0, "minecraft:overworld")
        director.active_roles["freya"] = type(
            "Role", (), {"dimension": "minecraft:overworld", "x": 3.0, "y": 70.0, "z": 0.0}
        )()
        await director._tick_quest_ravens(10_000.0, force_item_check=True)
        self.assertFalse(await mem.get_kv(f"raven_sent:{qid}:npc_near", False))


class TestTraitorQuestChat(unittest.TestCase):
    def test_traitor_question_does_not_turn_in(self) -> None:
        def tool(msg: str) -> str:
            ctx = FallbackContext(npc_id="freya", player="P01", message=msg, reputation=-40, active_quest_summary=_WHEAT)
            return fallback_decide(ctx, "x").tool

        self.assertEqual(tool("ta phải làm việc gì"), "quest_info")
        self.assertEqual(tool("done"), "complete_quest")
        self.assertEqual(tool("xong rồi"), "complete_quest")
        self.assertEqual(detect_quest_chat_intent("never mind"), (None, None))


if __name__ == "__main__":
    unittest.main()
