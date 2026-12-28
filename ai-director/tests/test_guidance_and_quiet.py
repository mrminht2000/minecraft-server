"""Bram's missing materials and outline, "what should I do next?", and `!quiet`."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path
from typing import Any

from src.fallback_engine import FallbackContext, asks_missing, fallback_decide, wants_outline
from src.llm_brain import NpcDecision
from src.next_steps import asks_for_advice
from src.quest_ledger import is_quest_turn_in
from src.rcon_client import listeners
from src.world_director import ActiveRoamingNpc, ActiveRoleNpc
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director

JOB = {
    "humanai builder status ": "WORKING Blueprint:tower 100/500 (20%)",
    "humanai builder audit ": "AUDIT bot=Bram mode=BLUEPRINT remaining=400 paused=false owner=P01",
}
UNKNOWN = "Unknown or incomplete command, see below for error"


class Case(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.brain = FakeBrain(decision=lambda **kw: kw["fallback_fn"]())
        self.rcon = FakeRcon(replies=default_rcon_replies(players=["P01", "P02"]))
        self.d, self.mem, _, _ = await make_director(Path(self._tmp.name), rcon=self.rcon, brain=self.brain)
        self.d.online_players = {"P01"}
        self.d.player_positions["P01"] = (0.5, 70.0, 0.5, "minecraft:overworld")

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    async def say(self, text: str) -> tuple[str, list[str]]:
        self.rcon.log.clear()
        await self.d._handle_chat("P01", text)
        return "\n".join(c for c in self.rcon.log if "tellraw" in c), self.rcon.log


class TestBramPreview(Case):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.d.active_builders["p01"] = {"owner": "P01", "tier": "journeyman", "mc_name": "Bram", "v2": True, "contract_id": "bram-p01"}

    def test_words(self) -> None:
        for text in ("what is missing?", "@bram what's still missing", "Are you missing anything?", "what do you still need",
                     "còn thiếu gì", "con thieu gi", "còn thiếu những gì nữa?", "cần thêm gì", "thiếu bao nhiêu"):
            self.assertTrue(asks_missing(text), text)
        for text in ("what was missing is in the chest, go on", "nothing is missing", "không thiếu gì nữa", "resume",
                     "còn thiếu gì đâu, làm tiếp đi", "build a tower", "yes"):
            self.assertFalse(asks_missing(text), text)
        for text in ("show me", "@bram show me again", "can you show me the outline?", "cho xem khung", "cho tôi xem lại", "hiện khung"):
            self.assertTrue(wants_outline(text), text)
        for text in ("show me your blueprints", "cho xem mẫu nhà", "yes", "cho nghỉ"):
            self.assertFalse(wants_outline(text), text)

    async def test_quote_lists_only_what_is_missing(self) -> None:
        est = "ESTIMATE ops=80000 walk=9 start=1,2,3 outline=25 missing=oak_log:900,torch:4 missing_kinds=14 mats=oak_log:999,torch:9,dirt:7"
        self.rcon.replies["humanai builder estimate "] = est
        said, _ = await self.say("@bram build a cottage")
        self.assertIn("Still missing: 900 oak log, 4 torch. And 12 more kinds.", said)
        self.assertNotIn("dirt", said)
        self.assertIn("show me", said)
        # Asked again before the yes: counted afresh, and the offer still stands
        self.rcon.replies["humanai builder estimate "] = est.replace("missing=oak_log:900,torch:4 missing_kinds=14", "missing=none")
        said, log = await self.say("@bram còn thiếu gì?")
        self.assertIn("Every material I need is here", said)
        self.assertNotIn("Put the materials", said)
        self.assertFalse([c for c in log if "builder start" in c])
        said, log = await self.say("@bram show me")
        self.assertIn("humanai builder outline P01", log)
        self.assertIn("p01", self.d._builder_quotes)

    async def test_older_mod_gives_the_full_list_and_no_outline(self) -> None:
        self.rcon.replies["humanai builder estimate "] = "ESTIMATE ops=80 walk=9 start=1,2,3 mats=oak_log:999,torch:9"
        said, _ = await self.say("@bram build a cottage")
        self.assertIn("Materials: 999 oak log, 9 torch", said)
        self.assertNotIn("show me", said)
        self.rcon.replies["humanai builder outline "] = UNKNOWN
        said, _ = await self.say("@bram show me")
        self.assertIn("nothing here that I could show", said)
        self.assertNotIn("Unknown", said)
        self.rcon.replies.update({**JOB, "humanai builder missing ": UNKNOWN})
        self.d._builder_quotes.clear()
        said, _ = await self.say("@bram what is missing?")
        self.assertIn("100 of 500 blocks", said)
        self.assertNotIn("Unknown", said)

    async def test_missing_during_a_job_changes_nothing(self) -> None:
        self.rcon.replies.update({**JOB, "humanai builder missing ": "MISSING missing=glass:12 missing_kinds=1"})
        said, log = await self.say("@bram what is missing?")
        self.assertIn("Still missing: 12 glass.", said)
        self.assertFalse([c for c in log if any(w in c for w in ("builder pause", "builder resume", "builder cancel", "builder start"))])
        self.assertIn("Still missing: 12 glass.", (await self.say("@bram status"))[0])


class TestNextSteps(Case):
    def merchant(self, npc: str, x: float = 10.5) -> None:
        self.d.active_roles[npc] = ActiveRoleNpc(npc, npc, f"mc1_role_{npc}", "minecraft:overworld", 0, time.time() + 9e3, x, 70, 0.5)

    def gear(self, *items: str) -> None:
        old = self.rcon.replies["data get entity "]
        self.rcon.replies["data get entity "] = lambda c: " ".join(items) if c.endswith(" equipment") else old(c)

    def test_words(self) -> None:
        for text in ("what should I do next?", "What should I do?", "@aldric any advice?", "what now?", "giờ nên làm gì", "gio nen lam gi",
                     "tôi nên làm gì tiếp", "làm gì bây giờ nhỉ", "có lời khuyên nào không", "cho xin gợi ý"):
            self.assertTrue(asks_for_advice(text), text)
        for text in ("what should I do with this sword?", "any advice on enchanting?", "bạn làm gì ở đây", "sell me a map", "nên làm gì với cái này"):
            self.assertFalse(asks_for_advice(text), text)

    async def test_beginner_and_the_words_he_is_told(self) -> None:
        for npc, x in (("cedric", 30.5), ("freya", 5.5)):
            self.merchant(npc, x)
        steps = await self.d._next_steps("P01")
        self.assertEqual(len(steps), 3)
        self.assertIn("@cedric how much is a bell", steps[0])
        self.assertIn("30 blocks east", steps[0])
        self.assertIn("@freya do you have a task", steps[1])
        self.assertIn("@cedric can I hire Bram", steps[2])
        self.assertTrue(is_quest_turn_in("my task is done"))
        dec = fallback_decide(FallbackContext("orin", "P01", "I claim my bounty", unclaimed_bounties=1), "")
        self.assertEqual(dec.tool, "claim_bounty")
        dec = fallback_decide(FallbackContext("thorne", "P01", "can I hire Sera?"), "")
        self.assertEqual(dec.tool, "hire_companion")  # only an offer: `_gate_hire` asks for a yes
        dec = fallback_decide(FallbackContext("god_aetherion", "P01", "where is the nearest village?"), "")
        self.assertEqual(dec.tool, "locate_hint")

    async def test_nobody_around_still_gives_two(self) -> None:
        steps = await self.d._next_steps("P01")
        self.assertEqual(len(steps), 2)
        self.assertFalse([s for s in steps if any(f"@{npc}" in s for npc in self.d.role_cfgs)], "nobody is here to talk to")

    async def test_most_urgent_first_and_nothing_done_or_impossible(self) -> None:
        self.rcon.replies["execute in minecraft:overworld positioned"] = "The nearest point is at [1, ~, 1] (12 blocks away)"
        self.rcon.replies.update({**JOB, "humanai builder status ": "WORKING Blueprint:tower 100/500 (20%) PAUSED:glass@1,2,3"})
        self.d.active_builders["p01"] = {"owner": "P01", "tier": "journeyman", "mc_name": "Bram"}
        self.merchant("orin")
        await self.mem.record_bandit_kill("P01", "garrett", "Garrett", 1)
        await self.mem.create_quest("P01", "orin", "Orin Ironforge", "deliver_item", "minecraft:emerald", 5, 4, "5 emeralds")
        await self.mem.create_quest("P01", "lyra", "Lyra", "deliver_item", "minecraft:lapis_lazuli", 5, 4, "ready, but she is away")
        steps = await self.d._next_steps("P01")
        self.assertEqual([next(w for w in ("my task is done", "@bram status", "bounty") if w in s) for s in steps],
                         ["my task is done", "@bram status", "bounty"])
        self.assertNotIn("Lyra", " ".join(steps))
        self.assertNotIn("Bell", " ".join(steps))

    async def test_trial_only_when_strong_and_not_beaten_today(self) -> None:
        self.assertNotIn("!trial", " ".join(await self.d._next_steps("P01")))
        self.gear(*(f"minecraft:diamond_{x}" for x in ("helmet", "chestplate", "leggings", "boots", "sword")))
        self.assertNotIn("!trial", " ".join(await self.d._next_steps("P01")), "Kaelen would only make him a Nemesis")
        self.gear(*(f"minecraft:netherite_{x}" for x in ("helmet", "chestplate", "leggings", "boots", "sword")))
        self.assertIn("Trial I is a hard fight", " ".join(await self.d._next_steps("P01")))
        await self.mem.record_ascension_clear("P01", 3)
        self.assertIn("Trial IV is next, and few survive it alone", " ".join(await self.d._next_steps("P01")))
        await self.mem.set_cooldown("trial:p01:4", 3600)
        self.assertNotIn("!trial", " ".join(await self.d._next_steps("P01")))

    async def test_traitor_is_told_how_to_make_amends(self) -> None:
        await self.mem.adjust_reputation("P01", -60)
        for npc in ("orin", "cedric", "thorne"):
            self.merchant(npc)
        text = " ".join(await self.d._next_steps("P01"))
        self.assertIn("distrusts", text)
        self.assertNotIn("hire", text)
        self.assertNotIn("@cedric how much", text)

    async def test_next_command_and_aldric(self) -> None:
        said, _ = await self.say("!next")
        self.assertIn("Aldric's counsel", said)
        self.assertIn("!safe", said)
        self.assertFalse(self.brain.calls)

        self.merchant("aldric", 2.5)
        async def here(_npc: str) -> tuple[float, float, float]:
            return (2.5, 70.0, 0.5)
        self.d.get_role_pos = here  # type: ignore[method-assign]
        said, _ = await self.say("@aldric what should I do next?")
        self.assertIn("read your page", said)
        self.assertIn("!safe", said)
        # The model hears the same list, and cannot turn the question into an order
        self.brain.decision = NpcDecision("Behold!", "friendly", "offer_quest", {}, 0, "")
        said, _ = await self.say("@aldric giờ nên làm gì?")
        self.assertIn("Behold!", said)
        self.assertIn("!safe", said)
        self.assertIn("'!safe'", self.brain.calls[-1]["user_context"])
        self.assertFalse(await self.mem.get_active_quests("P01"))


class TestQuiet(Case):
    async def test_toggle(self) -> None:
        tags: set[str] = set()

        def tag(cmd: str) -> str:
            _, _, verb, name = cmd.split()
            if (name in tags) == (verb == "add"):
                return "Target either already has the tag or has too many tags"
            tags.symmetric_difference_update({name})
            return f"Added tag '{name}' to P01" if verb == "add" else f"Removed tag '{name}' from P01"

        self.rcon.replies["tag P01 "] = tag
        for text, quiet in (("!quiet", True), ("!quiet", False), ("!im lặng", True), ("!quiet on", True), ("!im lang", False),
                            ("!quiet off", False), ("!Quiet", True), ("!quiet off", False)):
            said, _ = await self.say(text)
            self.assertEqual(bool(tags), quiet, text)
            self.assertIn("fall silent" if quiet else "speaks freely", said)
        await self.say("quiet please")
        self.assertFalse(tags)

    async def test_only_idle_lines_skip_quiet_players(self) -> None:
        self.assertEqual(listeners("@a", True), "@a[tag=!mc1_quiet]")
        self.assertEqual(listeners("P01", True), "@a[name=P01,tag=!mc1_quiet]")
        self.assertEqual(listeners("P01", False), "P01")
        for npc in ("barnaby", "freya"):
            self.d.active_roles[npc] = ActiveRoleNpc(npc, npc, f"mc1_role_{npc}", "minecraft:overworld", 0, time.time() + 9e3, 3.5, 70, 0.5, mc_name=npc)
        self.rcon.log.clear()
        await self.d._maybe_ambient_npc_banter(time.time())
        lines = [c for c in self.rcon.log if "tellraw" in c]
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("@a[distance=..24,tag=!mc1_quiet]" in c for c in lines))
        self.assertTrue(all("if entity @a[distance=..24,tag=!mc1_quiet] run summon" in c for c in self.rcon.log if "summon" in c))

    async def test_a_challenge_is_never_muted(self) -> None:
        def npc(**kw: Any) -> ActiveRoamingNpc:
            return ActiveRoamingNpc(npc_id="garrett", display_name="Garrett", tag="mc1_x", tier=1, dimension="minecraft:overworld",
                                    spawned_at=time.time(), last_interaction=time.time(), x=1, y=70, z=1, is_bandit=True, mc_name="Garrett", **kw)
        self.rcon.log.clear()
        await self.d._escalate_roaming_to_combat(npc(stance="warning"), "P01")
        self.assertTrue([c for c in self.rcon.log if "drew steel" in c and "mc1_quiet" not in c])


if __name__ == "__main__":
    unittest.main()
