"""One-sided fights: what the reports say, who remembers a trick, what it pays (the payout is off by default)."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.fakes import FakeRcon, default_rcon_replies, make_director

from src.combat_harness import process_match_report
from src.log_watcher import LogEvent, parse_line_event
from src.memory_store import MemoryStore
from src.loot_and_combat import announce_big_move
from src.pvp_tricks import GAME_DAY, WEEK, gear_share, judge, known
from src.world_director import ActiveRoamingNpc, WorldDirector

DOOR = {"dmgByState": {"NO_LINE:player": 26.0, "CHASING:player": 4.0}, "states": {"NO_LINE": 40.0, "CHASING": 6.0, "CAN_HIT": 3.0}}
FAIR = {"dmgByState": {"CAN_HIT:player": 24.0, "CHASING:arrow": 9.0}, "states": {"CAN_HIT": 20.0, "CHASING": 9.0}}


def report(**more) -> dict:
    return {"bot": "Riven", "player": "P01", "won": False, "duration": 49.0, "dmgDealt": 4.0, "meleeDmg": 30.0,
            "dmgByType": {"player": 30.0}, **more}


def riven() -> ActiveRoamingNpc:
    return ActiveRoamingNpc(
        npc_id="riven", mc_name="Riven", display_name="Riven Nightstalker", tag="mc1_roam_riven", dimension="minecraft:overworld",
        tier=2, is_bandit=True, stance="hostile", spawned_at=1.0, last_interaction=1.0, x=0.0, y=70.0, z=0.0,
    )


class Judgement(unittest.TestCase):
    def test_a_door_is_a_trick_and_a_fair_fight_is_none(self) -> None:
        self.assertEqual(judge(DOOR), ("NO_LINE", True))
        self.assertEqual(judge(FAIR), ("", False))
        self.assertEqual(judge({"dmgByType": {"player": 30.0}}), ("", False), "an older mod says nothing about it")

    def test_kiting_on_open_ground_and_a_short_ambush_are_fair(self) -> None:
        kite = {"dmgByState": {"CHASING:arrow": 40.0}, "states": {"CHASING": 60.0, "CAN_HIT": 1.0}}
        self.assertEqual(judge(kite), ("", False))
        mixed = {"dmgByState": {"NO_PATH:arrow": 10.0, "CAN_HIT:player": 20.0}, "states": {"NO_PATH": 9.0, "CAN_HIT": 10.0}}
        self.assertEqual(judge(mixed), ("NO_PATH", False), "a trick was used, but the fight was won in the open")

    def test_who_is_ready_for_it(self) -> None:
        now = 1_000_000.0
        once = [("NO_PATH", "riven", "shadow_syndicate", now - 60)]
        self.assertEqual(known(once, "riven", "shadow_syndicate", now), ["NO_PATH"])
        self.assertEqual(known(once, "vexia", "shadow_syndicate", now), [], "the news needs a game day")
        self.assertEqual(known(once, "vexia", "shadow_syndicate", now + GAME_DAY), ["NO_PATH"])
        self.assertEqual(known(once, "bjorn", "", now + GAME_DAY), [])
        self.assertEqual(known(once * 3, "bjorn", "", now), ["NO_PATH"], "three times, and strangers talk about it")
        self.assertEqual(known(once, "riven", "shadow_syndicate", now + 1.2 * WEEK), [], "half is forgotten every week")

    def test_what_is_left_of_the_gear(self) -> None:
        self.assertEqual([gear_share(n) for n in (1, 2, 3, 4)], [1.0, 0.5, 0.0, 0.0])


class Recording(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    def test_draw_line(self) -> None:
        line = "[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] MATCH_DRAW stalemate_60s " + json.dumps(report(**DOOR))
        ev = parse_line_event(line)
        self.assertEqual(ev.kind, "match_draw")
        self.assertTrue(ev.text.startswith("stalemate_60s|{"))

    async def test_cold_is_no_box_and_a_bed_is_an_explosion(self) -> None:
        mem = MemoryStore(self.dir / "m.db")
        await mem.init()
        try:
            await process_match_report(mem, "riven", "Riven", "swordsman", report(dmgByType={"freeze": 9.0}))
            self.assertLess(int((await mem.get_relationship("riven", "P01"))["grudge_score"]), 20)
            res = await process_match_report(mem, "bjorn", "Bjorn", "reaver", report(dmgByType={"badrespawnpoint": 20.0}))
            self.assertTrue(res["policy"]["use_crossbow_burst"])
        finally:
            await mem.close()

    async def test_sitting_in_a_cage_is_no_achievement(self) -> None:
        mem = MemoryStore(self.dir / "m.db")
        await mem.init()
        try:
            held = await process_match_report(mem, "riven", "Riven", "swordsman", report(states={"HELD": 48.0, "CAN_HIT": 1.0}))
            open_ = await process_match_report(mem, "bjorn", "Bjorn", "reaver", report(states={"CHASING": 28.0, "CAN_HIT": 21.0}))
            self.assertLess(held["fitness"], open_["fitness"] - 15)
        finally:
            await mem.close()

    async def test_faction_keeps_what_others_learned(self) -> None:
        mem = MemoryStore(self.dir / "m.db")
        await mem.init()
        try:
            await mem.upsert_faction_intel("x", "P01", shared_policy={"axe_shield_break": True, "strafe_flip": 10}, lesson="a", source_npc="A")
            await mem.upsert_faction_intel("x", "P01", shared_policy={"axe_shield_break": False, "use_ender_pearl": True, "strafe_flip": 20}, lesson="b", source_npc="B")
            pol = (await mem.get_faction_intel("x", "P01"))["shared_policy"]
            self.assertEqual(pol, {"axe_shield_break": True, "use_ender_pearl": True, "strafe_flip": 15})
        finally:
            await mem.close()

    async def _kill(self, director, times: int) -> list[tuple[bool, float]]:
        seen = []

        async def note(active, killer, *, basic_only=False, share=1.0, helped=False):
            seen.append((basic_only, share))

        with patch.object(director, "_drop_roaming_loot", side_effect=note):
            for _ in range(times):
                director.active_roaming["riven"] = riven()
                await director.handle_log_event(LogEvent("match_report", "system", json.dumps(report(**DOOR))))
                await director.handle_log_event(LogEvent("npc_killed", "P01", "Riven|FULL|0.0|70.0|0.0|minecraft:overworld"))
        return seen

    async def test_payout_is_off_until_switched_on(self) -> None:
        director, mem, _, _ = await make_director(self.dir, rcon=FakeRcon(replies=default_rcon_replies(players=["P01"])))
        director.online_players = {"P01"}
        try:
            self.assertEqual(await self._kill(director, 3), [(False, 1.0)] * 3)
        finally:
            await mem.close()

    async def test_the_same_trick_pays_less_each_time(self) -> None:
        director, mem, rcon, _ = await make_director(
            self.dir, rcon=FakeRcon(replies=default_rcon_replies(players=["P01"])), settings_overrides={"pvp_trick_payout": True})
        director.online_players = {"P01"}
        try:
            self.assertEqual(await self._kill(director, 3), [(False, 1.0), (False, 0.5), (True, 1.0)], "from the third time on only scraps")
            self.assertTrue(any("Cleverly done" in c for c in rcon.log), "the first time he admires it")
            director.active_roaming["riven"] = riven()
            await director.handle_log_event(LogEvent("match_report", "system", json.dumps(report(**FAIR))))
            self.assertEqual(await director._trick_share(director.active_roaming["riven"], "P01"), 1.0, "a fair win is worth all of it")
        finally:
            await mem.close()

    async def test_travellers_are_called_out_and_the_road_stays_free(self) -> None:
        director, mem, rcon, _ = await make_director(self.dir, rcon=FakeRcon(replies=default_rcon_replies(players=["P01"])))
        director.online_players = {"P01"}
        director.active_roaming["riven"] = riven()
        try:
            ev = parse_line_event("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] CHALLENGE Riven TO P01")
            await director.handle_log_event(ev)
            self.assertTrue(any("tellraw" in c and "P01" in c for c in rcon.log), rcon.log)
            await director.handle_log_event(LogEvent("npc_disengage_neutral", "P01", "Riven|got_away"))
            self.assertNotIn("riven", director.active_roaming)
            self.assertGreater(director.post_death_grace_until["p01"], time.time() + 1100)
        finally:
            await mem.close()

    async def test_a_strong_move_hits_whom_the_mod_fights_not_who_passes_by(self) -> None:
        cfg = {"display_name": "Vexia", "mc_name": "Vexia", "title": "", "chat_color": "red", "icon": ""}
        for reply, struck in (("WARN_OK Vexia spell_snare AT P02", "P02"), ("WARN_OK Vexia spell_snare", "P01"), ("ERR traveller", None)):
            rcon = FakeRcon(replies={"humanai warn ": reply})
            state: dict = {}
            told = await announce_big_move(rcon, "vexia", "Vexia", cfg, (0.0, 64.0, 0.0), "P01", state, "spell_snare")
            self.assertEqual((told, state.get("big_move", {}).get("player")), (struck is not None, struck))

    async def test_nobody_answers_the_challenge(self) -> None:
        self.assertIn("P01", WorldDirector._neutral_leave_line("Riven", "P01", "unanswered"))

    async def test_a_draw_is_no_result_but_teaches(self) -> None:
        director, mem, _, _ = await make_director(self.dir, rcon=FakeRcon(replies=default_rcon_replies(players=["P01"])))
        try:
            await director.handle_log_event(LogEvent("match_draw", "system", "stalemate_60s|" + json.dumps(report(**DOOR))))
            self.assertEqual(await mem.recent_results("P01"), [])
            self.assertEqual(known(await mem.pvp_tricks_of("P01"), "riven", "", time.time()), ["NO_LINE"])
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
