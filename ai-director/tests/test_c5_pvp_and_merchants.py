import pathlib
import unittest
import yaml

from src.combat_harness import PlayerGearProfile, build_adaptive_loadout
from src.loot_and_combat import trigger_merchant_retaliation
from tests.fakes import FakeRcon


class TestC5PvpHumanizationAndMerchants(unittest.IsolatedAsyncioTestCase):
    def test_golden_apple_does_not_overwrite_morrigan_or_sylas_potions(self):
        base = pathlib.Path(__file__).resolve().parents[1] / "personas"
        roaming = yaml.safe_load((base / "roaming_npcs.yaml").read_text(encoding="utf-8"))["npcs"]
        by_id = {n["id"]: n for n in roaming}
        gear = PlayerGearProfile(3, False, True, False, True, True, False, 2, 2)

        for nid in ("morrigan", "sylas"):
            cfg = by_id[nid]
            orig_hotbar = cfg.get("hotbar") or {}
            _eq, hotbar, _stats = build_adaptive_loadout(
                cfg,
                gear,
                {"use_water_mlg": True, "use_milk_cleanse": True, "use_wind_charge": True},
                adaptation_level=1,
            )
            # Every original potion slot must remain intact!
            for slot, item in orig_hotbar.items():
                if "potion" in str(item):
                    self.assertEqual(
                        hotbar.get(slot),
                        item,
                        f"{nid} potion in {slot} was overwritten: {hotbar}",
                    )
            # Bucket and golden apple must coexist without overwriting each other!
            self.assertTrue(
                any("bucket" in str(v) for v in hotbar.values()),
                f"{nid} missing milk/water bucket in hotbar: {hotbar}",
            )
            self.assertTrue(
                any("golden_apple" in str(v) for v in hotbar.values()),
                f"{nid} missing golden_apple in hotbar: {hotbar}",
            )

    async def test_xylar_summons_guards_in_the_end_and_all_merchants_have_unique_retaliation_lines(self):
        base = pathlib.Path(__file__).resolve().parents[1] / "personas"
        roles = yaml.safe_load((base / "special_roles.yaml").read_text(encoding="utf-8"))["npcs"]
        seen_lines: set[str] = set()

        for cfg in roles:
            rcon = FakeRcon()
            nid = cfg["id"]
            await trigger_merchant_retaliation(rcon, nid, cfg, (10.0, 64.0, 20.0), "P01")
            say_cmds = [c for c in rcon.log if "tellraw" in c]
            self.assertTrue(say_cmds, f"{nid} did not speak on retaliation")
            seen_lines.add(say_cmds[0])

            if nid == "xylar":
                summons = [c for c in rcon.log if "summon " in c and "mc1_guard" in c]
                self.assertTrue(summons)
                self.assertTrue(
                    all("execute in minecraft:the_end run summon" in c for c in summons),
                    f"Xylar guards must summon in minecraft:the_end, got: {summons}",
                )

        self.assertEqual(len(seen_lines), len(roles), "Every merchant should have a distinct retaliation line")


if __name__ == "__main__":
    unittest.main()
