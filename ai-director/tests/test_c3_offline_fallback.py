import pathlib
import unittest
import yaml

from src.fallback_engine import FallbackContext, fallback_decide


class TestC3OfflineFallback(unittest.TestCase):
    def _load_all_36_npcs(self) -> list[tuple[str, str, str]]:
        base = pathlib.Path(__file__).resolve().parents[1] / "personas"
        out: list[tuple[str, str, str]] = []
        god = yaml.safe_load((base / "god_aetherion.yaml").read_text(encoding="utf-8"))
        out.append((god["id"], god["display_name"], god["fallback_speech"]))
        for fn in ("special_roles.yaml", "roaming_npcs.yaml"):
            data = yaml.safe_load((base / fn).read_text(encoding="utf-8"))
            for npc in data["npcs"]:
                out.append((npc["id"], npc["display_name"], npc["fallback_speech"]))
        return out

    def test_all_36_npcs_with_5_en_vi_greetings_never_misidentify_or_attack_or_charge(self):
        npcs = self._load_all_36_npcs()
        self.assertEqual(len(npcs), 36, f"Expected 36 NPCs in YAML, found {len(npcs)}")

        greetings = [
            "hello",
            "hi there, how are you?",
            "xin chào",
            "chào bạn, có gì không?",
            "here is my camp, nice weather!",
        ]
        forbidden_tools = {"escalate_combat", "pay_toll", "execute_trade", "hire_companion", "hire_builder", "cleanse_curse"}
        bleed_names = {"rowan": "Rowan", "aldric": "Aldric", "finn": "Finn"}

        for npc_id, display_name, default_speech in npcs:
            for msg in greetings:
                ctx = FallbackContext(npc_id=npc_id, player="P01", message=msg)
                dec = fallback_decide(ctx, default_speech)
                self.assertNotIn(
                    dec.tool,
                    forbidden_tools,
                    f"NPC {npc_id} triggered tool {dec.tool!r} on innocent greeting {msg!r}: {dec.speech}",
                )
                # Ensure no NPC bleeds into Rowan/Aldric/Finn identity!
                for other_id, other_name in bleed_names.items():
                    if npc_id == other_id:
                        continue
                    # Captain Thorne legitimately mentions Finn in his companion roster; skip Thorne->Finn roster mention
                    if npc_id == "thorne" and other_id == "finn":
                        continue
                    self.assertNotIn(
                        other_name,
                        dec.speech,
                        f"NPC {npc_id} ({display_name}) bled identity of {other_name} on {msg!r}: {dec.speech}",
                    )

    def test_cedric_bell_and_thorne_all_4_companions(self):
        # Cedric sells Sanctuary Bell
        dec_bell = fallback_decide(FallbackContext(npc_id="cedric", player="P01", message="buy a sanctuary bell"), "")
        self.assertEqual(dec_bell.tool, "execute_trade")
        self.assertEqual(dec_bell.args.get("trade_id"), "sanctuary_bell")

        # Thorne hires all 4 companions
        for cid, phrase in [
            ("sera", "hire sera"),
            ("finn", "hire finn"),
            ("elara", "hire elara healer"),
            ("garrick", "hire garrick lancer"),
        ]:
            dec = fallback_decide(FallbackContext(npc_id="thorne", player="P01", message=phrase), "")
            self.assertEqual(dec.tool, "hire_companion")
            self.assertEqual(dec.args.get("companion_id"), cid)

        # Elara & Garrick use their own names (never Finn!)
        dec_elara = fallback_decide(FallbackContext(npc_id="elara", player="P01", message="guard here"), "")
        self.assertIn("Elara", dec_elara.speech)
        self.assertNotIn("Finn", dec_elara.speech)

        dec_garrick = fallback_decide(FallbackContext(npc_id="garrick", player="P01", message="guard here"), "")
        self.assertIn("Garrick", dec_garrick.speech)
        self.assertNotIn("Finn", dec_garrick.speech)


if __name__ == "__main__":
    unittest.main()
