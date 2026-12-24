import pathlib
import tempfile
import time
import unittest
import yaml

from src.llm_brain import NpcDecision
from src.world_director import WorldDirector
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director


class TestC2CleanDialogue(unittest.IsolatedAsyncioTestCase):
    def test_no_persona_prompt_forces_english_only(self):
        base = pathlib.Path(__file__).resolve().parents[1] / "personas"
        for fn in ("god_aetherion.yaml", "special_roles.yaml", "roaming_npcs.yaml"):
            data = yaml.safe_load((base / fn).read_text(encoding="utf-8"))
            items = data.get("npcs") if "npcs" in data else [data]
            for npc in items:
                sp = str(npc.get("system_prompt", ""))
                self.assertNotIn("ALWAYS speak in", sp, f"{npc.get('id')} still forces English-only in {fn}")
                self.assertNotIn("ALWAYS speak and respond in", sp, f"{npc.get('id')} still forces English-only in {fn}")

    def test_humanize_system_note_strips_raw_codes(self):
        s1 = WorldDirector._humanize_system_note("-14E (-10%) • STARTED FlattenArea ops=120 speed=12t")
        self.assertNotIn("STARTED", s1)
        self.assertNotIn("ops=", s1)
        self.assertIn("120 blocks", s1)

        s2 = WorldDirector._humanize_system_note("ERR blocked_target 10 64 -5")
        self.assertNotIn("ERR", s2)
        self.assertIn("protected", s2.lower())

    async def test_bram_and_god_never_speak_raw_system_codes_or_mismatch_outcome(self):
        with tempfile.TemporaryDirectory() as td:
            inv = {"P01": {"minecraft:emerald": 100}}
            replies = default_rcon_replies(inventories=inv)
            replies["humanai builder start "] = "STARTED FlattenArea ops=100 speed=12t"
            rcon = FakeRcon(replies=replies)
            brain = FakeBrain(
                decision=NpcDecision(
                    speech="I will level that patch right away!",
                    emotion="warm",
                    tool="start_flatten",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )
            )
            director, mem, _rcon, _brain = await make_director(pathlib.Path(td), rcon=rcon, brain=brain)
            try:
                director.active_builders["p01"] = {"tier": "journeyman", "mc_name": "Bram", "expires_at": time.time() + 900}
                rcon.log.clear()
                await director._handle_builder_chat("P01", "@bram flatten")
                npc_tellraws = [c for c in rcon.log if "Bram" in c and "tellraw" in c and "→" in c]
                self.assertTrue(npc_tellraws)
                for cmd in npc_tellraws:
                    self.assertNotIn("STARTED", cmd)
                    self.assertNotIn("ops=", cmd)
                    self.assertNotIn("speed=", cmd)
            finally:
                await mem.close()

    async def test_cooldown_message_triggers_nod_emote(self):
        with tempfile.TemporaryDirectory() as td:
            rcon = FakeRcon(replies=default_rcon_replies())
            director, mem, _rcon, _brain = await make_director(pathlib.Path(td), rcon=rcon)
            try:
                object.__setattr__(director.settings, "chat_cooldown_sec", 4.0)
                director.god_active = True
                director.chat_rate_limit["p01"] = time.time()
                rcon.log.clear()
                await director._handle_chat("P01", "@god wait a second")
                await __import__("asyncio").sleep(0.05)
                self.assertTrue(
                    any("humanai emote Aetherion nod P01" in c for c in rcon.log),
                    f"Expected nod emote during cooldown, got: {rcon.log}",
                )
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
