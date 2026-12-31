"""What was said before counts: turns are remembered, follow-ups understood, no line comes twice, a slow answer is no outage."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from src.config import Settings
from src.fallback_engine import FallbackContext, asks_missing, fallback_decide, has_it_all, is_follow_up
from src.llm_brain import LLMBrain, NpcDecision, _ProviderSlot
from tests.fakes import make_director


def scripted(**kw: Any) -> NpcDecision:
    fn = kw.get("fallback_fn")
    return fn() if fn else NpcDecision(kw["fallback_speech"], "friendly", "none", {}, 0, "")


class _Slot(_ProviderSlot):
    def __init__(self, *replies: str | Exception) -> None:
        super().__init__(name="local", api_style="openai", base_url="http://x", raw_keys="k", model="m", timeout_sec=5, fail_threshold=1, open_sec=90)
        self.replies, self.asked = list(replies), []

    async def complete_raw(self, system_prompt: str, history: Any, user_context: str, **kw: Any) -> str:
        self.asked.append((history, user_context))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def brain(*replies: str | Exception) -> tuple[LLMBrain, _Slot]:
    b, slot = LLMBrain(Settings()), _Slot(*replies)
    b.chat_combo = [slot]
    return b, slot


class ModelTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_vietnamese_answer_is_asked_again_in_english(self) -> None:
        b, slot = brain('{"speech": "Tôi bán giáp sắt."}', '{"speech": "I sell iron armour."}')
        self.assertEqual((await b.decide("s", [], "u", "Stock.")).speech, "I sell iron armour.")
        self.assertIn("English", slot.asked[1][1])
        b, _ = brain('{"speech": "Tôi bán giáp sắt."}', '{"speech": "Giáp sắt đây."}')
        self.assertEqual((await b.decide("s", [], "u", "Stock.")).speech, "Stock.")
        self.assertIn("0% by the model", b.get_router_status())

    async def test_a_talk_the_npc_began_starts_with_the_player(self) -> None:
        b, slot = brain('{"speech": "Aye."}')
        await b.decide("s", [{"role": "assistant", "content": "The chest is full."}], "why?", "Stock.")
        self.assertEqual([t["role"] for t in slot.asked[0][0]], ["user", "assistant"])

    async def test_a_refused_connection_rests_at_once_a_slow_answer_does_not(self) -> None:
        _, slot = brain()
        slot.record_failure("timeout", slow=True)
        self.assertTrue(slot.is_available())
        slot.record_failure("connection refused")
        self.assertGreater(slot.circuit_open_until - time.time(), 60)


class MemoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.d, self.mem, self.server, self.b = await make_director(Path(self.tmp.name))
        self.b.decision = scripted
        self.d.active_builders["p01"] = {"owner": "P01", "tier": "journeyman", "mc_name": "Bram", "v2": True, "contract_id": "bram-p01"}
        self.server.replies["humanai builder supply"] = "SUPPLY pos=10,64,5"

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self.tmp.cleanup()

    async def turns(self, npc: str) -> list[dict[str, str]]:
        return await self.mem.get_recent_turns(npc, "P01")

    async def test_bram_remembers_the_chest_he_was_shown(self) -> None:
        await self.d._handle_builder_chat("P01", "@bram this is the material chest")
        said = await self.turns("bram")
        self.assertEqual([t["role"] for t in said], ["user", "assistant"])
        self.assertIn("10, 64, 5", said[1]["content"])
        await self.d._handle_builder_chat("P01", "@bram do you like the sea?")
        self.assertEqual(self.b.calls[-1]["history"], said)

    async def test_bram_says_when_he_would_build_far_away(self) -> None:
        at = {"start": "-41,63,0"}
        for key in [k for k in self.server.replies if k.startswith(("humanai builder estimate", "humanai builder marker"))]:
            del self.server.replies[key]
        self.server.replies["humanai builder estimate"] = lambda _c: f"ESTIMATE ops=169 walk=10 start={at['start']} outline=1 missing=none mats=glass:3"
        self.server.replies["humanai builder marker"] = lambda _c: at.update(start="1,69,1") or "MARKED"
        self.d.player_positions["P01"] = (0.0, 70.0, 0.0, "minecraft:overworld")

        async def told(text: str) -> tuple[str, list[str]]:
            before = len(self.server.log)
            await self.d._handle_builder_chat("P01", text)
            new = self.server.log[before:]
            return " ".join(new), [c for c in new if "marker" in c]

        shown, marks = await told("@bram build cottage")
        self.assertIn("-41 63 0, 42 blocks west", shown)
        self.assertEqual(marks, [])
        self.assertEqual((await told("@bram is anything missing here?"))[1], [], "a question moves no building")
        shown, marks = await told("@bram xây cottage ở đây")
        self.assertEqual(marks, ["humanai builder marker P01 site"])
        self.assertNotIn("marked corner", shown)

    async def test_what_a_worker_reports_unasked_is_remembered(self) -> None:
        await self.d._worker_say("P01", "mira", "The chest is full.\nI stopped.")
        await self.d._worker_say("P01", "mira", "Nice weather.", ambient=True)
        self.assertEqual(await self.turns("mira"), [{"role": "assistant", "content": "The chest is full. I stopped."}])

    async def test_an_open_question_outlives_a_restart(self) -> None:
        plan = [("horizontal", "north", 20, "2x3")]
        self.d._arm_worker_confirm("P01", "dorin", "tunnel", plan=plan, start=(1, 64, 2))
        self.d._ask_builder("P01", {"tool": "start_flatten", "args": {}, "fee": 8, "start": "1,63,2", "expires_at": time.time() + 600})
        self.d._pending_worker_confirms["p02"] = {"wtype": "mira", "kind": "hire", "at": 0.0, "expires_at": time.time() - 1}
        await self.d._save_open_questions()
        for asked in self.d._open_questions().values():
            asked.clear()
        await self.d._load_open_questions()
        self.assertEqual(self.d._builder_quotes["p01"]["fee"], 8)
        self.assertNotIn("p02", self.d._pending_worker_confirms, "too late is too late")
        # a newer question had replaced the tunnel; asked last, it comes back as it was
        self.d._arm_worker_confirm("P01", "dorin", "tunnel", plan=plan, start=(1, 64, 2))
        await self.d._save_open_questions()
        self.d._pending_worker_confirms.clear()
        await self.d._load_open_questions()
        self.assertEqual(self.d._pending_worker_confirms["p01"]["plan"], tuple(plan))
        self.assertEqual(self.d._pending_worker_confirms["p01"]["start"], (1, 64, 2))
        # answered: nothing to bring back
        self.d._pending_worker_confirms.clear()
        self.d._builder_quotes.clear()
        await self.d._save_open_questions()
        await self.d._load_open_questions()
        self.assertEqual((self.d._pending_worker_confirms, self.d._builder_quotes), ({}, {}))

    async def test_a_line_said_twice_is_handed_on_once_and_old_talk_is_marked(self) -> None:
        for q in ("one", "two"):
            await self.mem.add_turn("orin", "P01", "user", q)
            await self.mem.add_turn("orin", "P01", "assistant", "Need an anvil?")
        self.assertEqual(await self.turns("orin"), [{"role": "user", "content": "one\ntwo"}, {"role": "assistant", "content": "Need an anvil?"}])
        await self.mem._db.execute("UPDATE conversations SET created_at = created_at - 10800")
        self.assertTrue((await self.turns("orin"))[0]["content"].startswith("(3 hours ago) one"))

    async def test_how_much_is_about_what_was_asked_before(self) -> None:
        await self.d._talk_to_role_npc("P01", "lyra", "who sells saddles?")
        self.assertEqual((await self.d._known_line("lyra", "P01", "I like it here"))[1], "")
        self.assertIn("Barnaby sells: Saddle", (await self.d._known_line("lyra", "P01", "how much?"))[1])
        await self.mem.add_turn("barnaby", "P01", "user", "I need a saddle")
        spent = len(self.server.log)
        await self.d._talk_to_role_npc("P01", "barnaby", "how much?")
        self.assertIn("Emerald", (await self.turns("barnaby"))[-1]["content"])
        self.assertFalse([x for x in self.server.log[spent:] if x.startswith(("clear ", "give "))], "a question buys nothing")


class ScriptedTests(unittest.TestCase):
    def test_no_sales_pitch_instead_of_an_answer(self) -> None:
        for npc in ("orin", "barnaby", "aldric", "cedric", "freya", "eldrin", "thorne", "bram", "vesper", "god_aetherion"):
            history: list[dict[str, str]] = [{"role": "assistant", "content": "Well met."}]
            heard = []
            for text in ("tôi đang nghĩ", "blue seventeen", "you keep repeating yourself"):
                line = fallback_decide(FallbackContext(npc_id=npc, player="P01", message=text, history=history, heard=["I see.", "Very well."], unclear=["What was that?"]), "Stock.").speech
                heard.append(line)
                history += [{"role": "user", "content": text}, {"role": "assistant", "content": line}]
            self.assertEqual(len(set(heard)), 3, (npc, heard))
            self.assertIn("Forgive me", heard[2], npc)

    def test_asking_for_wares_still_gets_them(self) -> None:
        said = [{"role": "assistant", "content": "Well met."}]
        self.assertIn("Saddles", "".join(
            fallback_decide(FallbackContext(npc_id="barnaby", player="P01", message="bạn bán gì?", history=said), "").speech for _ in range(12)))

    def test_the_same_question_gets_the_same_answer(self) -> None:
        ctx = FallbackContext(npc_id="orin", player="P01", message="what does a Bell do?", lore_line="A Bell keeps outlaws away.",
                              history=[{"role": "assistant", "content": "A Bell keeps outlaws away."}])
        self.assertEqual(fallback_decide(ctx, "").speech, "A Bell keeps outlaws away.")

    def test_follow_ups(self) -> None:
        for text in ("why?", "how much?", "giá bao nhiêu?", "ở đâu?", "còn cái đó?", "tell me more"):
            self.assertTrue(is_follow_up(text), text)
        for text in ("hello", "không", "I would like to know where the nearest village is"):
            self.assertFalse(is_follow_up(text), text)

    def test_bram_counts_again(self) -> None:
        for text in ("how much is still missing?", "tại sao vẫn thiếu?", "sao cứ báo thiếu vậy", "where did you look?", "bạn đã tìm ở đâu?", "còn thiếu gì?"):
            self.assertTrue(asks_missing(text), text)
        for text in ("I already gave you everything", "trong rương đủ rồi mà", "I put enough in the chest"):
            self.assertTrue(has_it_all(text), text)
        for text in ("build a cottage", "yes", "san phẳng khu này", "how much does it cost?", "where are you?"):
            self.assertFalse(asks_missing(text) or has_it_all(text), text)


if __name__ == "__main__":
    unittest.main()
