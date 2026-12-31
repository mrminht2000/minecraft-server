"""Brawls: signing up, an even and mixed team of foes, the prize once a day, defeat, walking off, and a restart."""

from __future__ import annotations

import random
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import AsyncMock, patch

from src.brawl_desk import _GO, _JOIN, _ORDER, BRAWL_SEC, BRAWL_SHARE, MAX_FOES, ROLES, SIGN_UP_SEC, brawl_prize, pick_team, weapon_of
from src.log_watcher import LogEvent
from src.trial_desk import _plain
from src.world_director import ActiveRoamingNpc, ActiveRoleNpc
from tests.fakes import FakeRcon, default_rcon_replies, make_director

OVER = "minecraft:overworld"
GOOD = "ARENA columns=441 open=430 drop=0 lava=0 water=0 built=0 beds=0"
FAR = (500.0, 70.0, 0.0, OVER)


class TestBrawl(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        await self.boot()

    async def boot(self) -> None:
        replies = default_rcon_replies()
        replies["execute in minecraft:overworld run humanai arena"] = GOOD
        self.d, self.mem, self.rcon, _ = await make_director(Path(self.td.name), rcon=FakeRcon(replies=replies))
        self.addAsyncCleanup(self.mem.close)
        d = self.d
        d.player_positions = {"P01": (0.5, 70.0, 0.5, OVER), "P02": (4.5, 70.0, 0.5, OVER), "P03": FAR}
        d.online_players = {"P01", "P02", "P03"}
        d.get_player_pos = AsyncMock(side_effect=lambda p: d.player_positions.get(p))
        d.player_power = AsyncMock(return_value=300.0)
        d._armor_look = lambda _p: 3
        d._latest_mspt = 10.0
        self.spawned: list[tuple[str, str, dict]] = []

        async def spawn(*, player, cfg, trial_id="", squad_id="", forced_stance="", **more):
            act = self.npc(cfg["id"], stance=forced_stance, squad_id=squad_id, trial_id=trial_id, fight_target=player)
            self.spawned.append((cfg["id"], player, {"trial_id": trial_id, "squad_id": squad_id, **more}))
            return act

        d._spawn_adaptive_fake_player = spawn
        self.valen()

    def npc(self, nid: str, stance: str = "warning", **more) -> ActiveRoamingNpc:
        cfg = self.d.roaming_cfgs[nid]
        act = ActiveRoamingNpc(nid, str(cfg["mc_name"]), cfg["display_name"], "", OVER, 3, True, stance, time.time(), time.time(), 2, 70, 0,
                               combat_state={"max_health": 40.0}, **more)
        self.d.active_roaming[nid] = act
        return act

    def valen(self, x: float = 3.0) -> None:
        self.d.active_roles["valen"] = ActiveRoleNpc("valen", "Archon Valen", "", OVER, time.time(), time.time() + 999, x, 70, 0, mc_name="Valen")

    async def say(self, player: str, text: str) -> bool:
        return await self.d._brawl_talk(player, text)

    async def kill(self, nid: str, by: str = "P01") -> None:
        name = self.d.roaming_cfgs[nid]["mc_name"]
        await self.d.handle_log_event(LogEvent("npc_killed", by, f"{name}|FULL"))

    async def win(self) -> None:
        for nid in list(self.foes()):
            await self.kill(nid)

    def foes(self) -> list[str]:
        return [n for n, a in self.d.active_roaming.items() if a.trial_id.startswith("brawl_")]

    def said(self, text: str) -> bool:
        return any(text in c for c in self.rcon.log)

    async def owed(self, player: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in await self.mem.get_owed():
            if row["player"].lower() == player.lower():
                out[row["item"]] = out.get(row["item"], 0) + row["count"]
        return out

    async def two(self) -> None:
        self.assertTrue(await self.say("P01", "@valen start a brawl"))
        self.assertTrue(await self.say("P02", "join"))
        self.assertTrue(await self.say("P01", "go"))

    # ------------------------------------------------------------------ words

    def test_words(self) -> None:
        for text in ("start a brawl", "@valen I want to start a team fight", "Valen, brawl!", "mở loạn chiến", "đăng ký loạn chiến đi", "loạn chiến", "god open a brawl here"):
            self.assertTrue(_ORDER.search(_plain(text)), text)
        for text in ("we won the brawl yesterday", "that brawl was hard"):
            self.assertFalse(_ORDER.search(_plain(text)), text)
        for text in ("join", "I'm in", "count me in", "join the brawl", "tham gia", "cho tôi vào với"):
            self.assertTrue(_JOIN.match(_plain(text)), text)
        for text in ("join my minecraft server later", "I will join the guild"):
            self.assertFalse(_JOIN.match(_plain(text)), text)
        for text in ("go", "ready", "start the brawl", "bắt đầu đi"):
            self.assertTrue(_GO.match(_plain(text)), text)
        self.assertFalse(_GO.match("go home"))

    def test_teams_are_mixed(self) -> None:
        cfgs = self.d.roaming_cfgs
        role = {n: r for r, ids in ROLES.items() for n in ids}
        self.assertFalse([n for n in role if n not in cfgs or cfgs[n].get("offers_duel")])
        for seed in range(200):
            for size in range(1, MAX_FOES + 1):
                team = pick_team(size, set(role), cfgs, random.Random(seed))
                self.assertEqual((len(team), len(set(team))), (size, size))
                roles = [role[n] for n in team]
                if size >= 2:
                    self.assertGreaterEqual(len({weapon_of(cfgs[n]) for n in team}), min(size, 4), team)
                    self.assertTrue({"front", "boss"} & set(roles) and {"ranged", "caster"} & set(roles))
                if size >= 3:
                    self.assertIn("boss", roles)
                    self.assertIn("healer", roles)
                if size >= 5:
                    self.assertEqual(set(roles), set(ROLES))
        self.assertEqual(sorted(pick_team(3, {"riven", "bjorn"}, cfgs)), ["bjorn", "riven"], "no more than are free")

    def test_the_prize_has_nothing_of_the_trials(self) -> None:
        for n in range(1, 9):
            self.assertFalse([i for i, _, _ in brawl_prize(n) if "netherite" in i or "heavy" in i or "enchanted" in i])

    # ------------------------------------------------------------------ signing up

    async def test_as_many_foes_as_people_and_fighters(self) -> None:
        self.npc("sera", "follow", is_companion=True, owner_player="P02")
        await self.two()
        self.assertEqual(len(self.foes()), 3)
        self.assertEqual({p for _, p, _ in self.spawned}, {"P01", "P02"}, "the foes are dealt round")
        for _, _, how in self.spawned:
            self.assertEqual((how["share"], how["squad_id"]), (BRAWL_SHARE, how["trial_id"]))
            self.assertTrue(how["squad_id"].startswith("brawl_"))
        self.assertTrue(self.said("The brawl begins: 3 of you against 3!"))
        self.assertTrue(self.said("Each of you wins 10x Emerald"))

    async def test_time_runs_out_and_it_begins(self) -> None:
        await self.say("P01", "!brawl")
        await self.d._tick_brawls(time.time())
        self.assertFalse(self.foes())
        self.assertTrue(self.d._trial_status("P01"), "a question about the time left has an answer")
        await self.d._tick_brawls(time.time() + SIGN_UP_SEC + 1)
        self.assertEqual(len(self.foes()), 1)
        self.assertIn("Brawl: 0 of 1", self.d._trial_status("P01"))

    async def test_who_may_not(self) -> None:
        self.assertFalse(await self.say("P02", "join"), "nothing to join: ordinary talk")
        await self.say("P01", "!brawl")
        self.assertFalse(await self.say("P03", "join"), "too far away")
        self.assertFalse(await self.say("P02", "go"), "only who called it begins it")
        await self.say("P02", "!brawl")
        self.assertTrue(self.said("P01 is calling a brawl right here"))
        self.assertTrue(await self.say("P01", "cancel"))
        self.assertFalse(self.d.brawl_signups)
        self.d._spar_of = lambda p: object() if p == "P02" else None
        await self.say("P02", "!brawl")
        self.assertTrue(self.said("Finish your trial or practice duel first"))

    async def test_hosts(self) -> None:
        self.assertTrue(await self.say("P01", "@valen what is a brawl?"))
        self.assertTrue(self.said("as many foes") and not self.d.brawl_signups)
        self.assertFalse(await self.say("P01", "@barnaby start a brawl"))
        self.assertTrue(await self.say("P01", "@orin start a brawl"))
        self.assertTrue(self.said("Orin is not here"))
        await self.mem.adjust_reputation("P01", -200)
        self.assertFalse(await self.say("P01", "@valen start a brawl"), "Valen has other words for a traitor")
        self.assertTrue(await self.say("P01", "@god start a brawl") and self.d.brawl_signups)

    async def test_chat_reaches_it(self) -> None:
        await self.d._handle_chat("P01", "@valen start a brawl")
        self.assertIn("p01", self.d.brawl_signups)
        await self.d._handle_chat("P02", "join")
        self.assertEqual(self.d.brawl_signups["p01"].players, ["P01", "P02"])

    async def test_no_trial_or_duel_beside_it(self) -> None:
        await self.two()
        await self.d.start_ascension_trial("P02", 1)
        self.assertFalse(self.d.active_trials)
        self.assertIn("brawl", await self.d._start_spar_locked("P02", "garrett", 1))

    async def test_busy_outlaws_and_a_slow_server(self) -> None:
        for n in ("riven", "bjorn"):
            self.npc(n, "hostile")
        idle = [n for n in ("vexia", "kiana", "sylas")]
        for n in idle:
            self.npc(n)
        self.d.settings = replace(self.d.settings, roaming_hard_cap=6)
        self.assertFalse({"riven", "bjorn"} & self.d._free_for_brawl())
        self.assertEqual(self.d._brawl_room(), 6)
        self.d._latest_mspt = 42.0
        self.assertEqual(self.d._brawl_room(), 4, "no more than usual when the server is busy")
        await self.two()
        self.assertEqual(len(self.foes()), 2)
        self.assertLessEqual(len(self.d.active_roaming), 6)

    # ------------------------------------------------------------------ the end

    async def test_prize_once_a_day_for_everybody(self) -> None:
        await self.two()
        await self.win()
        self.assertFalse(self.d.active_brawls)
        for p in ("P01", "P02"):
            self.assertFalse((await self.mem.check_cooldown(f"trial:{p.lower()}:brawl"))[0])
        gives = [c for c in self.rcon.log if c.startswith("give ") and "emerald" in c]
        paid = {p: (await self.owed(p)).get("minecraft:emerald", 0) or sum(f"give {p}" in c for c in gives) for p in ("P01", "P02")}
        self.assertTrue(all(paid.values()), paid)
        self.assertTrue(self.said("P01 and 1 more won a brawl against 2 foes"))
        self.rcon.log.clear()
        await self.two()
        self.assertTrue(self.said("Your brawl prize rests for 24h 0m"))
        self.assertEqual(len(self.foes()), 2, "it can be fought again at once")
        await self.win()
        self.assertTrue(self.said("You won the brawl again"))
        self.assertFalse([c for c in self.rcon.log if "Your share of the brawl" in c])

    async def test_no_spoils_while_the_prize_rests(self) -> None:
        await self.mem.set_cooldown("trial:p01:brawl", 5000)
        act = self.npc("riven", "hostile", trial_id="brawl_x", squad_id="brawl_x")
        self.assertEqual(await self.d._trial_spoils(act, [("P01", "full", 1.0)]), [("P01", "none", 0.0)])
        got = await self.d._trial_spoils(act, [("P01", "full", 0.6), ("P02", "half", 0.4)])
        self.assertEqual(got, [("P02", "half", 0.4)])

    async def test_a_hired_fighter_may_strike_the_last_blow(self) -> None:
        await self.two()
        for nid in self.foes():
            act = self.d.active_roaming.pop(nid)
            await self.d._settle_encounter_without_kill(act)
        self.assertTrue(self.said("won a brawl"))

    async def test_all_fall(self) -> None:
        await self.two()
        await self.d._trial_player_fell("P01")
        self.assertEqual(len(self.d.active_brawls), 1)
        self.assertIsNone(self.d._brawl_of("P01"))
        await self.d._trial_player_fell("P01")
        self.assertEqual(len(self.d.active_brawls), 1, "one death told twice counts once")
        await self.d._trial_player_fell("P02")
        self.assertFalse(self.d.active_brawls or self.foes())
        self.assertTrue(self.said("The brawl is lost"))
        self.assertTrue((await self.mem.check_cooldown("trial:p01:brawl"))[0], "a lost brawl costs nothing")

    async def test_the_fallen_share_the_win_who_left_does_not(self) -> None:
        self.d.player_positions["P03"] = (0.5, 70.0, 4.5, OVER)
        await self.say("P01", "!brawl")
        await self.say("P02", "join")
        await self.say("P03", "join")
        await self.say("P01", "!brawl go")
        self.assertEqual(len(self.foes()), 3)
        await self.d._trial_player_fell("P02")
        now = time.time()
        self.d.player_positions["P03"] = FAR
        await self.d._tick_brawls(now)
        await self.d._tick_brawls(now + 11)
        self.assertTrue(self.said("P03 left the brawl"))
        await self.win()
        rests = {p: not (await self.mem.check_cooldown(f"trial:{p}:brawl"))[0] for p in ("p01", "p02", "p03")}
        self.assertEqual(rests, {"p01": True, "p02": True, "p03": False})

    async def test_time_limit_and_foes_that_walk_off(self) -> None:
        await self.two()
        await self.d._tick_brawls(time.time() + BRAWL_SEC + 1)
        self.assertTrue(self.said("Fifteen minutes are over") and not self.foes())
        await self.two()
        for nid in self.foes():
            act = self.d.active_roaming.pop(nid)
            await self.d._settle_encounter_without_kill(act, left=True)
        self.assertTrue(self.said("The challengers withdrew") and not self.d.active_brawls)
        self.assertTrue((await self.mem.check_cooldown("trial:p01:brawl"))[0])

    async def test_restart_sends_the_foes_away(self) -> None:
        await self.two()
        names = {self.d.roaming_cfgs[n]["mc_name"] for n in self.foes()}
        await self.boot()
        await self.d._load_brawl_desk()
        for n in names:
            self.assertIn(f"player {n} kill", self.rcon.log)
        self.assertEqual((await self.mem.get_kv("brawls"))["foes"], [])

    async def test_a_crash_between_win_and_prize_pays_once(self) -> None:
        await self.two()
        with patch.object(self.d, "_pay_brawls", AsyncMock()):
            await self.win()
        self.assertEqual(await self.owed("P01"), {})
        await self.boot()
        self.d._deliver_owed_items = AsyncMock()
        await self.d._load_brawl_desk()
        self.assertEqual((await self.owed("P01"))["minecraft:emerald"], 8)
        await self.d._load_brawl_desk()
        self.assertEqual((await self.owed("P01"))["minecraft:emerald"], 8)
        self.assertFalse((await self.mem.check_cooldown("trial:p01:brawl"))[0])

    async def test_switched_off(self) -> None:
        await self.two()
        await self.d._park_brawls()
        self.assertFalse(self.d.active_brawls or (await self.mem.get_kv("brawls"))["foes"])


if __name__ == "__main__":
    unittest.main()
