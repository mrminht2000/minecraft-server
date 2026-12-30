"""Bell spawn radius 64, worn-gear drops and experience for beating PvP NPCs."""

from __future__ import annotations

import logging
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from src.loot_and_combat import pvp_defeat_xp, roll_worn_gear
from src.trial_desk import ActiveAscensionTrial
from src.world_director import BELL_SPAWN_RADIUS, ActiveRoamingNpc
from tests.fakes import FakeRcon, default_rcon_replies, make_director

_LOCATE = "execute in minecraft:overworld positioned"
_SET = {
    "head": "minecraft:iron_helmet",
    "chest": 'minecraft:diamond_chestplate[minecraft:enchantments={"minecraft:protection":2}]',
    "legs": "minecraft:chainmail_leggings",
    "feet": "minecraft:iron_boots",
    "mainhand": "minecraft:iron_sword",
    "offhand": "minecraft:shield",
}


def _npc(npc_id: str, tier: int, *, bandit: bool = True, companion: bool = False) -> ActiveRoamingNpc:
    return ActiveRoamingNpc(
        npc_id=npc_id, mc_name=npc_id.capitalize(), display_name=npc_id, tag=f"mc1_npc_{npc_id}",
        dimension="minecraft:overworld", tier=tier, is_bandit=bandit, stance="hostile", spawned_at=1.0,
        last_interaction=1.0, x=10.0, y=70.0, z=10.0, is_companion=companion, equipment=dict(_SET),
    )


class TestWornGear(unittest.TestCase):
    def test_full_set_can_drop_and_keeps_enchantments(self) -> None:
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            drops = roll_worn_gear(_SET)
        self.assertEqual(len(drops), len(_SET))
        chest = next(spec for spec, _, _ in drops if "chestplate" in spec)
        self.assertRegex(chest, r'^minecraft:diamond_chestplate\[minecraft:damage=\d+,minecraft:enchantments=\{.*\}\]$')

    def test_hard_to_unlock_weapons_never_drop(self) -> None:
        gear = {
            "a": "minecraft:trident", "b": 'minecraft:mace[minecraft:enchantments={"minecraft:breach":2}]',
            "c": "minecraft:netherite_sword", "d": "minecraft:totem_of_undying",
        }
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            self.assertEqual(roll_worn_gear(gear), [])

    def test_odds_follow_material_and_anti_farm(self) -> None:
        def rate(item: str, mult: float = 1.0) -> float:
            return sum(bool(roll_worn_gear({"x": item}, mult)) for _ in range(20_000)) / 20_000

        self.assertAlmostEqual(rate("minecraft:leather_boots"), 0.30, delta=0.02)
        self.assertAlmostEqual(rate("minecraft:diamond_boots"), 0.08, delta=0.01)
        self.assertAlmostEqual(rate("minecraft:netherite_helmet"), 0.03, delta=0.01)
        self.assertAlmostEqual(rate("minecraft:iron_boots", 0.5), 0.09, delta=0.01)
        self.assertAlmostEqual(rate('minecraft:diamond_boots[minecraft:enchantments={"minecraft:protection":4}]'), 0.057, delta=0.01)

    def test_xp_grows_with_tier_and_nemesis_rank(self) -> None:
        by_tier = [pvp_defeat_xp(t) for t in range(1, 6)]
        self.assertEqual(by_tier, sorted(set(by_tier)))
        self.assertGreater(pvp_defeat_xp(3, nemesis_rank=2), pvp_defeat_xp(3))
        self.assertLess(pvp_defeat_xp(3, multiplier=0.5), pvp_defeat_xp(3))


class TestDirectorBellAndLoot(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        logging.disable(logging.NOTSET)

    async def _director(self, bell: str = ""):
        replies = default_rcon_replies(players=["P01"])
        replies[_LOCATE] = bell
        director, mem, rcon, _ = await make_director(Path(self._tmp.name), rcon=FakeRcon(replies=replies))
        director.online_players = {"P01"}
        director.player_positions["P01"] = (0.0, 70.0, 0.0, "minecraft:overworld")
        self.addAsyncCleanup(mem.close)
        return director, rcon

    @staticmethod
    def _found(blocks: int) -> str:
        return f"The nearest minecraft:meeting is at [5, ~, 5] ({blocks} blocks away)"

    async def test_player_is_protected_up_to_64_blocks(self) -> None:
        for blocks, protected in ((10, True), (BELL_SPAWN_RADIUS, True), (BELL_SPAWN_RADIUS + 1, False)):
            with self.subTest(blocks=blocks):
                director, _ = await self._director(self._found(blocks))
                self.assertEqual(await director._is_player_near_bell("P01", time.time()), protected)

    async def test_no_bell_or_unknown_reply_does_not_protect(self) -> None:
        for reply in ('Could not find a point of interest of type "minecraft:meeting" within reasonable distance', "", "???"):
            with self.subTest(reply=reply):
                director, _ = await self._director(reply)
                self.assertFalse(await director._is_player_near_bell("P01", time.time()))

    async def test_server_is_asked_again_only_when_movement_matters(self) -> None:
        director, rcon = await self._director(self._found(200))
        now = time.time()

        def asked() -> int:
            return Counter(c.startswith(_LOCATE) for c in rcon.log)[True]

        for step in range(20):
            director.player_positions["P01"] = (step * 5.0, 70.0, 0.0, "minecraft:overworld")
            self.assertFalse(await director._is_player_near_bell("P01", now + step))
        self.assertEqual(asked(), 1)
        director.player_positions["P01"] = (150.0, 70.0, 0.0, "minecraft:overworld")
        await director._is_player_near_bell("P01", now + 40)
        self.assertEqual(asked(), 2)

    async def test_spawn_loop_offers_only_friendly_npcs_near_a_bell(self) -> None:
        for blocks, mod_flag, friendly in ((60, False, True), (200, False, False), (200, True, True)):
            with self.subTest(blocks=blocks, mod_flag=mod_flag):
                director, _ = await self._director(self._found(blocks))
                calls: list[tuple[str, bool]] = []

                async def fake_spawn(player: str, *, now: float, friendly_only: bool) -> bool:
                    calls.append((player, friendly_only))
                    return True

                director.spawn_roaming_near_player = fake_spawn
                director._list_due_roaming_groups = lambda *_: _value([(["P01"], "P01", 1.0)])
                director._is_player_protected_from_pvp_spawn = lambda *_, f=mod_flag: _value(
                    (True, "sanctuary_bell(near)") if f else (False, ""))
                await director._maybe_spawn_roaming_npc(time.time())
                self.assertEqual(calls, [("P01", friendly)])

    async def test_other_protections_still_stop_every_roaming_npc(self) -> None:
        director, _ = await self._director(self._found(10))
        director.spawn_roaming_near_player = AsyncMock(return_value=True)
        director._list_due_roaming_groups = lambda *_: _value([(["P01"], "P01", 1.0)])
        for reason in ("join_grace", "afk", "auto_farm", "post_death_grace(9s)"):
            director._is_player_protected_from_pvp_spawn = lambda *_, r=reason: _value((True, r))
            await director._maybe_spawn_roaming_npc(time.time())
        director.spawn_roaming_near_player.assert_not_called()

    async def test_friendly_only_picks_rowan_on_his_own_timer(self) -> None:
        director, _ = await self._director(self._found(10))
        picked: list[str] = []

        async def fake_body(**kw):
            picked.append(kw["cfg"]["id"])
            return _npc(kw["cfg"]["id"], 2, bandit=False)

        director._spawn_adaptive_fake_player = fake_body
        now = time.time()
        self.assertTrue(await director.spawn_roaming_near_player("P01", now=now, friendly_only=True))
        self.assertFalse(await director.spawn_roaming_near_player("P01", now=now + 1200, friendly_only=True))
        self.assertTrue(await director.spawn_roaming_near_player("P01", now=now + 2400, friendly_only=True))
        self.assertEqual(picked, ["rowan", "rowan"])

    async def test_only_the_caravan_comes_to_a_bell(self) -> None:
        for daytime, visits, bodies in ((6000, 2, ["rowan"]), (15000, 0, [])):
            for mod_flag in (True, False):
                with self.subTest(daytime=daytime, mod_flag=mod_flag):
                    director, _ = await self._director(self._found(10))
                    director.first_player_seen_at = director.last_world_event_at = 0.0
                    picked: list[str] = []
                    merchants: list[str] = []

                    async def fake_role(player: str, npc_id: str, **_: object) -> bool:
                        merchants.append(npc_id)
                        director.active_roles[npc_id] = SimpleNamespace(x=30.0, y=70.0, z=0.0)
                        return True

                    async def fake_body(**kw):
                        picked.append(kw["cfg"]["id"])
                        return _npc(kw["cfg"]["id"], 2)

                    director.spawn_single_role_npc_near = fake_role
                    director._spawn_adaptive_fake_player = fake_body
                    director._query_daytime = lambda d=daytime: _value(d)
                    director._is_player_protected_from_pvp_spawn = lambda *_, f=mod_flag: _value(
                        (True, "sanctuary_bell(near)") if f else (False, ""))
                    with patch("src.world_director.random.random", return_value=0.99):
                        await director._maybe_trigger_world_event(5000.0)
                    self.assertEqual((len(merchants), picked), (visits, bodies))

    async def test_npc_does_not_appear_inside_the_zone(self) -> None:
        async def spawn(**kw):
            director, rcon = await self._director(self._found(40))
            director._place_on_safe_ground = lambda *a, **k: _value((30.0, 70.0, 0.0))
            cfg = director.roaming_cfgs["riven"]
            gear = type("G", (), {"gear_tier": 2})()
            await director._spawn_adaptive_fake_player(
                player="P01", cfg=cfg, dim="minecraft:overworld", anchor=(0.0, 70.0, 0.0),
                min_d=24, max_d=38, gear=gear, **kw,
            )
            return any(c.startswith("player Riven spawn") for c in rcon.log)

        self.assertFalse(await spawn())
        self.assertTrue(await spawn(ascension_tier=1, trial_id="t1"), "a trial the player asked for still starts")
        self.assertFalse(await spawn(ascension_tier=3), "a raiding squad is an ordinary ambush")
        self.assertTrue(await spawn(ignore_bell=True), "an operator can still spawn by hand")

    async def test_nemesis_and_trial_rewards_are_named(self) -> None:
        director, rcon = await self._director()
        await director.memory.promote_nemesis("vexia", "P01")
        await director._drop_roaming_loot(_npc("vexia", 3), "P01")
        spoils = next(c for c in rcon.log if c.startswith("tellraw P01") and "Spoils from" in c)
        for reward in ("Golden Apple", "4x Emerald", "Reclaimed Bane of P01"):
            self.assertIn(reward, spoils)
        foe = _npc("kaelen", 4)
        foe.trial_id = "t"
        director.active_trials["t"] = ActiveAscensionTrial("t", "P01", 1, "minecraft:overworld", {"kaelen"}, 0.0, total=1)
        line, _, _ = await director._settle_encounter_member(foe, "P01", beaten=True)
        self.assertIn("won Spire Armor Trim, Golden Apple, 6x Emerald.", line)

    async def test_defeat_drops_orb_and_worn_gear_for_pvp_npcs_only(self) -> None:
        director, rcon = await self._director()

        async def log_for(act: ActiveRoamingNpc, *, basic: bool = False) -> list[str]:
            rcon.log.clear()
            await director._drop_roaming_loot(act, "P01", basic_only=basic)
            return [c for c in rcon.log if " run summon minecraft:" in c]

        director.player_power, director._armor_look = AsyncMock(return_value=281.0), lambda _p: 3
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            full = await log_for(_npc("riven", 2))
            self.assertEqual(sum("experience_orb" in c for c in full), 1)
            for piece in ("iron_helmet", "diamond_chestplate", "chainmail_leggings", "iron_boots", "shield"):
                self.assertTrue(any(piece in c for c in full), piece)
            basic = await log_for(_npc("riven", 2), basic=True)
            self.assertTrue(any("experience_orb" in c for c in basic))
            self.assertFalse(any("chestplate" in c for c in basic))
            for act in (_npc("rowan", 2, bandit=False), _npc("sera", 3, bandit=False, companion=True)):
                self.assertFalse(any("experience_orb" in c or "chestplate" in c for c in await log_for(act)))
            fallen = _npc("valkyr", 4)
            fallen.dimension, fallen.y = "minecraft:the_end", -80.0
            self.assertEqual(await log_for(fallen, basic=True), [], "nothing may be dropped into the void")
            self.assertTrue(any(c.startswith("give P01 ") for c in rcon.log), "the scraps go to the player instead")


class TestSkirmishSides(unittest.IsolatedAsyncioTestCase):
    async def test_pvp_npcs_never_duel_each_other_but_rowan_still_fights_them(self) -> None:
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            director, mem, rcon, _ = await make_director(Path(tmp), rcon=FakeRcon(replies=default_rcon_replies(players=["P01"])))
            director.player_positions["P01"] = (0.0, 70.0, 0.0, "minecraft:overworld")
            pvp = [nid for nid, c in director.roaming_cfgs.items() if c.get("is_bandit", True)]
            self.assertIn("vanguard", pvp)

            async def duels(ids: list[str], stance: str = "warning") -> list[str]:
                rcon.log.clear()
                director._active_skirmish_pairs.clear()
                director.active_roaming = {i: _npc(i, 3, bandit=i in pvp) for i in ids}
                for act in director.active_roaming.values():
                    act.is_fake_player, act.x, act.y, act.z, act.stance = True, 5.0, 70.0, 0.0, stance
                with patch("src.world_director.asyncio.sleep", new=AsyncMock()):
                    await director._maybe_faction_skirmish(time.time())
                return [c for c in rcon.log if c.startswith("humanai duel")]

            try:
                self.assertEqual(await duels(pvp), [])
                self.assertEqual(await duels(["rowan", "riven"]), ["humanai duel Rowan Riven"])
                self.assertEqual(await duels(["rowan", "riven"], "hostile"), [], "a running fight with a player goes on")
                director._update_chat_session("P01", "roaming", "riven", "let me pass", time.time())
                self.assertEqual(await duels(["rowan", "riven"]), [], "nor is a bargain cut short")
            finally:
                await mem.close()


async def _value(v):
    return v


if __name__ == "__main__":
    unittest.main()
