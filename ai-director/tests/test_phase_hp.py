"""Unit tests for Phase HP (HP.2 anti-run / harness / backup bow)."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from unittest.mock import patch

from src.combat_harness import (
    PlayerGearProfile,
    build_adaptive_loadout,
    default_policy_for_style,
    process_match_report,
)
from src.config import Settings
from src.log_watcher import LogEvent
from src.loot_and_combat import run_tactical_combat_tick
from src.memory_store import MemoryStore
from src.world_director import ActiveRoamingNpc
from tests.fakes import FakeRcon, make_director


class TestHp2HarnessAndBackupBow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_kiting_and_ranged_are_fair_duel_not_cheese(self) -> None:
        mem = MemoryStore(self.tmp_dir / "mem.db")
        await mem.init()
        try:
            report = {
                "bot": "Riven",
                "player": "Minh",
                "won": False,
                "duration": 95.0,
                "dmgDealt": 12.0,
                "meleeDmg": 2.0,
                "rangedDmg": 24.0,
                "otherDmg": 0.0,
                "blocks": 1,
                "avgDist": 11.5,
                "heightDiff": 0.2,
                "unusedGapples": 0,
                "usedFire": False,
                "sprintedAway": True,
                "burstDps": 7.5,
                "dmgByType": {"arrow": 24.0, "drown": 10.0, "fall": 8.0},
                "vehicleTraps": 0,
                "noLosHits": 30,
                "disengaged": True,
                "lavaPushedDmg": 0.0,
                "combatBoxBreaks": 0,
            }
            res = await process_match_report(mem, "riven", "Riven Nightstalker", "swordsman", report)
            pol = res["policy"]
            self.assertFalse(pol.get("bait_and_retreat", False), "kiting/ranged/drown/fall must NOT enable bait_and_retreat")
            self.assertTrue(pol.get("use_ender_pearl", False) or pol.get("use_spear_charge", False))
            rel = await mem.get_relationship("riven", "Minh")
            self.assertLess(int(rel.get("grudge_score", 0)), 20)
        finally:
            await mem.close()

    async def test_real_cheese_boat_box_or_lava_push_increases_grudge(self) -> None:
        mem = MemoryStore(self.tmp_dir / "mem.db")
        await mem.init()
        try:
            report = {
                "bot": "Riven",
                "player": "Cheeser",
                "won": False,
                "duration": 30.0,
                "dmgDealt": 0.0,
                "meleeDmg": 0.0,
                "rangedDmg": 0.0,
                "otherDmg": 12.0,
                "dmgByType": {"lava": 12.0},
                "vehicleTraps": 0,
                "lavaPushedDmg": 10.0,
                "combatBoxBreaks": 2,
            }
            await process_match_report(mem, "riven", "Riven Nightstalker", "swordsman", report)
            rel = await mem.get_relationship("riven", "Cheeser")
            self.assertGreaterEqual(int(rel.get("grudge_score", 0)), 25)
        finally:
            await mem.close()

    async def test_tier2_plus_melee_gets_unenchanted_backup_bow_and_16_arrows(self) -> None:
        gear = PlayerGearProfile(
            gear_tier=2,
            has_netherite=False,
            has_diamond=False,
            has_elytra=False,
            has_shield=True,
            has_bow=False,
            has_totem=False,
            max_prot=0,
            max_weapon_ench=0,
        )
        riven_cfg = {
            "id": "riven",
            "tier": 2,
            "is_bandit": True,
            "combat_style": "swordsman",
            "max_health": 28,
            "equipment": {"mainhand": "minecraft:iron_sword"},
            "hotbar": {"hotbar.2": "minecraft:golden_apple 1"},
        }
        pol = default_policy_for_style("swordsman")
        pol["anti_pillar_bow"] = False
        _, hotbar, _ = build_adaptive_loadout(riven_cfg, gear, pol)
        self.assertEqual(hotbar.get("hotbar.1"), "minecraft:bow")
        self.assertEqual(hotbar.get("inventory.0"), "minecraft:arrow 16")

        # Tier 4 boss carrying a mace in hotbar.5 (like Ignis/Malrec) still receives a backup bow + 16 arrows!
        boss_cfg = {
            "id": "ignis",
            "tier": 4,
            "is_bandit": True,
            "combat_style": "knight",
            "max_health": 56,
            "equipment": {"mainhand": "minecraft:diamond_sword"},
            "hotbar": {
                "hotbar.2": "minecraft:golden_apple 2",
                "hotbar.5": "minecraft:mace",
                "hotbar.7": "minecraft:fire_charge 4",
                "hotbar.8": "minecraft:wind_charge 6",
            },
        }
        _, b_hotbar, _ = build_adaptive_loadout(boss_cfg, gear, pol)
        self.assertEqual(b_hotbar.get("hotbar.1"), "minecraft:bow")
        self.assertEqual(b_hotbar.get("inventory.0"), "minecraft:arrow 16")

        garrett_cfg = {**riven_cfg, "id": "garrett", "tier": 1, "combat_style": "rogue"}
        _, g_hotbar, _ = build_adaptive_loadout(garrett_cfg, gear, pol)
        self.assertNotIn("hotbar.1", g_hotbar)

    async def test_neutral_disengage_has_no_coward_and_zero_grudge(self) -> None:
        d, mem, fr, _ = await make_director(self.tmp_dir)
        try:
            active = ActiveRoamingNpc(
                npc_id="riven",
                mc_name="Riven",
                display_name="Riven Nightstalker",
                tag="mc1_npc_riven",
                dimension="minecraft:overworld",
                tier=2,
                is_bandit=True,
                stance="hostile",
                spawned_at=time.time() - 2000,
                last_interaction=time.time() - 2000,
                x=0, y=64, z=0,
                is_fake_player=True,
            )
            d.active_roaming["riven"] = active
            await d.handle_log_event(LogEvent("npc_disengage_neutral", "Minh", "Riven|no_player_60s"))
            self.assertNotIn("riven", d.active_roaming)
            rel = await mem.get_relationship("riven", "Minh")
            self.assertEqual(int(rel.get("grudge_score", 0)), 0)
            joined = " ".join(fr.log).lower()
            self.assertNotIn("coward", joined)
            self.assertNotIn("hèn", joined)
        finally:
            await mem.close()

    async def test_active_hostile_npc_not_despawned_by_idle_timer(self) -> None:
        d, mem, _, _ = await make_director(self.tmp_dir)
        try:
            old_ts = time.time() - 1600.0
            active = ActiveRoamingNpc(
                npc_id="riven",
                mc_name="Riven",
                display_name="Riven Nightstalker",
                tag="mc1_npc_riven",
                dimension="minecraft:overworld",
                tier=2,
                is_bandit=True,
                stance="hostile",
                spawned_at=old_ts,
                last_interaction=old_ts,
                x=5.0, y=64.0, z=0.0,
                is_fake_player=True,
            )
            self.assertTrue(d._should_skip_roaming_idle_despawn(active))
            idle = ActiveRoamingNpc(
                npc_id="garrett",
                mc_name="Garrett",
                display_name="Garrett",
                tag="mc1_npc_garrett",
                dimension="minecraft:overworld",
                tier=1,
                is_bandit=True,
                stance="warning",
                spawned_at=old_ts,
                last_interaction=old_ts,
                x=5.0, y=64.0, z=0.0,
                is_fake_player=True,
            )
            self.assertFalse(d._should_skip_roaming_idle_despawn(idle))
        finally:
            await mem.close()


class TestHp3VexiaAndConfig(unittest.IsolatedAsyncioTestCase):
    async def test_vexia_shadowblink_replaces_spreadplayers_and_scales_cooldown(self) -> None:
        fr = FakeRcon(replies={"data get entity Vexia Health": "Vexia has the following entity data: 20.0f"})
        state = {"max_health": 32.0, "last_ability_at": 0.0}
        cfg = {
            "display_name": "Vexia Duskbow",
            "title": "Shadow Marksman",
            "chat_color": "dark_purple",
            "icon": "🏹",
            "dimension": "minecraft:overworld",
        }
        await run_tactical_combat_tick(
            fr, "vexia", "Vexia", cfg, (10.0, 20.0, 10.0), "Minh", 3.5, state,
            pvp_blink_cooldown_percent=150,
        )
        self.assertFalse(any("spreadplayers" in c for c in fr.log), "Vexia must NOT call spreadplayers")
        self.assertTrue(any("humanai shadowblink Vexia Minh" in c for c in fr.log))
        fr.log.clear()
        with patch("src.loot_and_combat.time.time", return_value=state["last_ability_at"] + 25.0):
            await run_tactical_combat_tick(
                fr, "vexia", "Vexia", cfg, (10.0, 20.0, 10.0), "Minh", 3.5, state,
                pvp_blink_cooldown_percent=150,
            )
        self.assertFalse(any("shadowblink" in c for c in fr.log))

    async def test_vexia_shadowblink_tolerates_old_jar_unknown_command(self) -> None:
        fr = FakeRcon(replies={
            "data get entity Vexia Health": "Vexia has the following entity data: 20.0f",
            "humanai shadowblink ": "Unknown or incomplete command",
        })
        state = {"max_health": 32.0, "last_ability_at": 0.0}
        cfg = {
            "display_name": "Vexia Duskbow",
            "title": "Shadow Marksman",
            "chat_color": "dark_purple",
            "icon": "🏹",
            "dimension": "minecraft:overworld",
        }
        await run_tactical_combat_tick(
            fr, "vexia", "Vexia", cfg, (10.0, 20.0, 10.0), "Minh", 3.5, state,
            pvp_blink_cooldown_percent=100,
        )
        self.assertTrue(any("humanai shadowblink Vexia Minh" in c for c in fr.log))

    async def test_config_hp_env_defaults(self) -> None:
        s = Settings()
        self.assertEqual(s.pvp_blink_cooldown_percent, 100)
        self.assertEqual(s.nav_blink_cooldown_seconds, 5)


if __name__ == "__main__":
    unittest.main()
