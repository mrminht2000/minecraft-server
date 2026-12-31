"""An owner takes NPCs out of personas/*.yaml or adds his own: the director starts, plays on, and says what is off."""

from __future__ import annotations

import asyncio
import copy
import logging
import random
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import yaml

from src.combat_harness import inspect_player_gear
from src.llm_brain import NpcDecision
from src.log_watcher import LogEvent
from src.roster import load_cast, what_is_off
from src.trial_desk import TRIALS
from src.worker_desk import _COMPANIONS
from src.world_director import ActiveRoleNpc, ActiveRoamingNpc
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon, default_rcon_replies, make_director

OVER = "minecraft:overworld"
GOOD = "ARENA columns=441 open=430 drop=0 lava=0 water=0 built=0 beds=0"
ALL_ON = {f"worker_{w}": True for w in ("mira", "tomas", "odette", "dorin", "kestrel")} | {"companion_v2": True, "bram_contract_v2": True}
_load = yaml.safe_load
_parsed: dict[str, Any] = {}


def parsed(name: str) -> Any:
    text = (PERSONAS_DIR / name).read_text(encoding="utf-8")
    if text not in _parsed:
        _parsed[text] = _load(text)
    return copy.deepcopy(_parsed[text])


OUTLAWS = [n["id"] for n in parsed("roaming_npcs.yaml")["npcs"]]
MERCHANTS = [n["id"] for n in parsed("special_roles.yaml")["npcs"]]
WORKERS = [c["id"] for c in parsed("workers.yaml")["characters"]]


def offline(**kw: Any) -> NpcDecision:
    """No language model: what the scripted lines say."""
    return kw["fallback_fn"]() if kw.get("fallback_fn") else NpcDecision(kw["fallback_speech"], "friendly", "none", {}, 0, "")


class Trouble(logging.Handler):
    """The director catches most errors and writes them down: here each of them fails the test."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.found: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        args = record.args if isinstance(record.args, tuple) else ()
        if record.exc_info or any(isinstance(a, (LookupError, AttributeError, TypeError, ValueError)) for a in args):
            self.found.append(f"{record.name}: {record.getMessage()} {[repr(a) for a in args]}")


class TestRoster(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.trouble = Trouble()
        root = logging.getLogger("mc1")
        before = root.level, root.propagate
        root.setLevel(logging.DEBUG)
        root.propagate = False
        root.addHandler(self.trouble)
        self.addCleanup(lambda: (root.removeHandler(self.trouble), root.setLevel(before[0]), setattr(root, "propagate", before[1])))
        random.seed(7)
        nap = asyncio.sleep
        patcher = patch("asyncio.sleep", lambda _sec, *_a: nap(0))
        patcher.start()
        self.addCleanup(patcher.stop)

    async def asyncSetUp(self) -> None:
        asyncio.get_running_loop().set_debug(False)  # it takes most of the time here

    async def _director(self, without: tuple[str, ...] = (), more: dict[str, list[dict[str, Any]]] | None = None) -> Any:
        """A server whose YAML files lack `without` and have `more` ({file: [entries]})."""
        def load(text: Any) -> Any:
            if text not in _parsed:
                _parsed[text] = _load(text)
            data = copy.deepcopy(_parsed[text])
            for key in ("npcs", "characters"):
                if isinstance(data, dict) and isinstance(data.get(key), list):
                    data[key] = [e for e in data[key] if e["id"] not in without]
                    if key == "npcs":
                        data[key] += copy.deepcopy((more or {}).get("roaming" if data[key][:1] and "tier" in data[key][0] else "roles", []))
            return data

        td = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(td.cleanup)
        self.rcon = FakeRcon(replies={**default_rcon_replies(), "execute in minecraft:overworld run humanai arena": GOOD,
                                      "humanai spawntoggle status": "SPAWNMODE off epoch=0 pending=false healthy=true"})
        with patch.object(yaml, "safe_load", load):
            d, mem, _, _ = await make_director(Path(td.name), rcon=self.rcon, brain=FakeBrain(decision=offline), settings_overrides=ALL_ON)
        self.addAsyncCleanup(mem.close)
        d.online_players = {"P01", "P02"}
        d.player_positions = {"P01": (0.5, 70.0, 0.5, OVER), "P02": (4.5, 70.0, 0.5, OVER)}
        d.first_player_seen_at = 1.0
        d._latest_mspt = 10.0
        d.player_power = AsyncMock(return_value=400.0)
        d.player_rank = lambda _p: 5
        d._rank("P01").level = 5
        d._is_player_protected_from_pvp_spawn = AsyncMock(return_value=(False, ""))
        d._is_player_near_bell = AsyncMock(return_value=False)

        async def spawn(*, player: str, cfg: dict[str, Any], **more: Any) -> ActiveRoamingNpc:
            now = time.time()
            act = ActiveRoamingNpc(cfg["id"], cfg["mc_name"], cfg["display_name"], "", OVER, int(cfg["tier"]), bool(cfg.get("is_bandit", True)),
                                   more.get("forced_stance") or "warning", now, now, 3, 70, 3, fight_target=player,
                                   squad_id=more.get("squad_id", ""), trial_id=more.get("trial_id", ""), combat_state={"max_health": 40.0})
            d.active_roaming[cfg["id"]] = act
            return act

        d._spawn_adaptive_fake_player = spawn
        return d

    async def _tour(self, d: Any, *, chat: bool) -> None:
        """Everything that names an NPC of its own accord."""
        await d.startup_cleanup()
        for nid, cfg in d.role_cfgs.items():
            d.active_roles[nid] = ActiveRoleNpc(nid, cfg["display_name"], "", OVER, time.time(), time.time() + 999, 3.0, 70, 0, mc_name=cfg["mc_name"])
        for tier in TRIALS:
            for word in ("waves", "one on one", "all at once") if chat else ("waves",):
                await self.mem_clear(d, tier)
                await d.start_ascension_trial("P01", tier, message=word)
                there = [n for w in TRIALS[tier] for n in (*w.foes, w.late) if n in d.roaming_cfgs]
                self.assertEqual(bool(d.active_trials), bool(there) and not (word == "all at once" and len(there) < 2), (tier, word))
                for tr in list(d.active_trials.values()):
                    self.assertEqual({n for w in tr.plan for n in (*w.foes, w.late) if n}, set(there))
                    self.assertTrue(all(w.foes for w in tr.plan))
                    d._trial_status("P01")
                    if tr.late:
                        await d._late_foe_joins(tr)
                    await d._pause_trial(tr.trial_id, "")
                    self.assertTrue(d._trial_status("P01"))
                d.active_roaming.clear()
        d._trial_saves.clear()

        for word in ("!brawl", "go"):
            await d._brawl_talk("P01", word)
        for b in list(d.active_brawls.values()):
            await d._end_brawl(b, "brawl_over")
        d.active_roaming.clear()

        for attempt in range(4 if chat else 2):
            d.last_world_event_at, d.active_world_event = 0.0, None
            d._query_daytime = AsyncMock(return_value=18000 if attempt % 2 else 6000)
            d.active_roaming.clear()
            d.active_roles.clear()
            await d._maybe_trigger_world_event(5000.0 + attempt)
            await d._maybe_faction_skirmish(5000.0)
        gear = await inspect_player_gear(self.rcon, "P01")
        d.active_roaming.clear()
        await d._spawn_syndicate_hunter_pair("P01", OVER, (0.5, 70.0, 0.5), gear)
        d.active_roaming.clear()
        await d._spawn_endgame_raiding_squad("P01", OVER, (0.5, 70.0, 0.5), gear)
        d.active_roaming.clear()
        for nid, cfg in d.roaming_cfgs.items():
            if cfg.get("is_bandit", True) and (chat or cfg.get("partner")):
                self.assertTrue(await d.spawn_roaming_near_player("P01", forced_id=nid), nid)
                d.active_roaming.clear()
                await d._partner_for("P01", nid)

        await d.handle_log_event(LogEvent("death", "P01", "P01 was slain"))
        await d.handle_log_event(LogEvent("death", "P01", "P01 was slain"))
        self.assertTrue(set(d.priority_special_queue) <= set(d.role_cfgs))
        d._letters["p01"] = {"player": "P01", "npc_id": "cedric", "fee": 3, "arrive_at": 1.0}
        await d._tick_letters(time.time() + 3600)
        await d._maybe_visit_a_home(time.time() + 7200)
        await d._maybe_spawn_wanderer(time.time() + 7200)
        await d.spawn_special_traders_at_player("P01")
        await d._people_pages("P01")
        await d._fighter_roster("P01")
        for wtype in ("mira", "tomas", "dorin", "kestrel", "odette", "bram", "companion"):
            await d._hireling_line(wtype, "P01")
        for text in LINES if chat else LINES[:6]:
            await d._handle_chat("P01", text, bypass_cooldown=True)
            d._pending_hire_offers.clear()
        for merchant in [*d.role_cfgs] if chat else [n for n in ("thorne", "cedric", "valen") if n in d.role_cfgs]:
            for text in ("who can I hire?", "hire someone", "tell me about Vexia and Cedric", "what do you sell?", "how much is a bell?", "I want to spar"):
                await d._talk_to_role_npc("P01", merchant, text)
        await d._director_tick(1)

    @staticmethod
    async def mem_clear(d: Any, tier: int) -> None:
        d._trial_saves.clear()
        d.active_trials.clear()
        d.memory.get_ascension = AsyncMock(return_value={"player": "p01", "highest_tier": tier - 1, "total_clears": 0, "last_clear_at": 0.0})

    # ------------------------------------------------------------------

    async def test_the_whole_cast_has_everything(self) -> None:
        d = await self._director()
        self.assertEqual(what_is_off(d), [])
        self.assertEqual((list(d.roaming_cfgs), list(d.role_cfgs)), (OUTLAWS, MERCHANTS), "nobody is left out")
        self.assertIsNone(d.lore._gone)
        await self._tour(d, chat=True)
        self.assertEqual(self.trouble.found, [])

    async def test_without_any_one_of_them(self) -> None:
        for nid in dict.fromkeys((*OUTLAWS, *MERCHANTS, *WORKERS)):
            with self.subTest(without=nid):
                self.trouble.found.clear()
                d = await self._director((nid,))
                self.assertNotIn(nid, {**d.roaming_cfgs, **d.role_cfgs, **d.worker_catalog.characters, **d.lore.npcs})
                await self._tour(d, chat=False)
                self.assertEqual(self.trouble.found, [])

    async def test_without_a_whole_kind(self) -> None:
        kinds = {"outlaws": [n for n in OUTLAWS if n not in (*_COMPANIONS, "rowan", "bram")], "fighters": list(_COMPANIONS), "roaming": OUTLAWS,
                 "merchants": MERCHANTS, "workers": [*WORKERS, "bram"], "everybody": [*OUTLAWS, *MERCHANTS, *WORKERS]}
        for kind, ids in kinds.items():
            with self.subTest(without=kind):
                self.trouble.found.clear()
                d = await self._director(tuple(ids))
                await self._tour(d, chat=True)
                self.assertEqual(self.trouble.found, [])

    async def test_the_log_says_what_is_off(self) -> None:
        for nid, wanted in (("cedric", {"hiring bram", "Bells and blueprints (cedric)"}), ("duskshot", {"trial II without duskshot", "trial III without duskshot", "raiding squad"}),
                            ("kaelen", {"trial I"}), ("doc", {"pair brute and doc"}), ("finn", {"fighter finn"}), ("mira", {"hiring mira"}), ("pip", {"pair rosalind and pip"})):
            self.assertEqual(set(what_is_off(await self._director((nid,)))), wanted, nid)
        with self.assertLogs("mc1.director", "INFO") as said:
            await self._director(("kaelen", "thorne"))
        self.assertEqual([m for m in said.output if "Off, because" in m], [
            "INFO:mc1.director:Off, because their NPCs are not in personas/*.yaml: trial I; hiring fighters"])

    async def test_nobody_is_sent_to_somebody_who_is_not_there(self) -> None:
        d = await self._director(("cedric",))
        self.assertNotIn("Cedric", d.lore.rule("freya", "how does a bell work?"))
        self.assertNotIn("Cedric", d.lore.prompt_block("freya"))
        d.active_roles["freya"] = ActiveRoleNpc("freya", "Freya", "", OVER, 0, 0, 3.0, 70, 0, mc_name="Freya")
        self.assertIn("takes no work", await d._hireling_line("bram", "P01"))
        self.assertNotIn("Cedric", d._for_hire_line("freya", own=True))

    async def test_who_is_not_there_is_neither_hired_out_nor_named_as_seller(self) -> None:
        d = await self._director(("bram", "finn", "barnaby"))
        tool, _, line = await d._gate_hire("P01", "cedric", "hire Bram", "hire_builder", {})
        self.assertEqual(tool, "none")
        self.assertIn("takes no work", line)
        self.assertNotIn("p01", d._pending_hire_offers)
        tool, args, _ = await d._gate_hire("P01", "thorne", "hire Finn", "hire_companion", {"companion_id": "finn"})
        self.assertEqual((tool, d._pending_hire_offers["p01"]["args"]["companion_id"]), ("none", "sera"), "somebody else is offered, not hired")
        self.assertEqual(d._who_sells_line("freya", "P01", "who sells a saddle?"), "")
        self.assertIn("Cedric", d._who_sells_line("freya", "P01", "who sells bells?"))

    async def test_a_trial_nobody_is_left_for_bars_no_other(self) -> None:
        d = await self._director(("kaelen",))
        d.active_roles.clear()
        await d.start_ascension_trial("P01", 1)
        self.assertEqual(d.active_trials, {})
        self.assertTrue(any("stands ready for that trial" in c for c in self.rcon.log))
        await d.start_ascension_trial("P01", message="waves")
        self.assertEqual([tr.tier for tr in d.active_trials.values()], [2])

    async def test_a_waiting_trial_whose_wave_is_gone_is_forgotten(self) -> None:
        d = await self._director(("malrec",))
        save = {"player": "P01", "tier": 5, "wave": 1, "way": "waves", "until": time.time() + 500, "standing": None}
        await d.memory.set_kv("trial_saves", {"p01": save, "p02": {**save, "player": "P02", "wave": 0}})
        await d._load_trial_desk()
        self.assertEqual(list(d._trial_saves), ["p02"])

    async def test_an_outlaw_and_a_merchant_by_yaml_alone(self) -> None:
        outlaw = {
            "id": "ragna", "display_name": "Ragna the Red", "title": "River Pirate (Tier 2)", "chat_color": "red", "icon": "x", "tier": 2,
            "difficulty": "easy", "spawn_weight": 5000, "combat_style": "knight", "initial_stance": "warning", "equipment": {"mainhand": "minecraft:iron_axe"},
            "triggers": ["ragna"], "fallback_speech": "Your boat or your boots!", "system_prompt": "You are Ragna, a river pirate.",
        }
        merchant = {
            "id": "mori", "display_name": "Mori the Fisher", "title": "Fishmonger", "chat_color": "aqua", "icon": "x", "profession": "minecraft:fisherman",
            "triggers": ["mori"], "fallback_speech": "Fresh from the river.", "system_prompt": "You are Mori, a fishmonger.",
            "lore": {"does": "sells river fish"},
            "trades": [{"id": "cod", "label": "5x Cod (1 Emerald)", "buy_item": "minecraft:emerald", "buy_count": 1, "sell_item": "minecraft:cod", "sell_count": 5}],
        }
        d = await self._director(more={"roaming": [outlaw], "roles": [merchant]})
        self.assertEqual(what_is_off(d), [])
        self.assertTrue({"ragna", "mori"} <= d._managed_bot_names, "the mod is told that they are NPCs")
        await self._tour(d, chat=True)
        d.active_roaming.clear()
        came = False
        for _ in range(60):  # the draw picks a group first, then somebody of it
            d.active_roaming.clear()
            d.npc_last_spawned_at.clear()
            await d.spawn_roaming_near_player("P01")
            if came := "ragna" in d.active_roaming:
                break
        self.assertTrue(came, "comes by himself")
        for text in ("hello", "who are you?", "what is your past?", "how do I beat you?", "let me pass", "what do you know about Mori?", "you are ugly", "blorp"):
            await d._talk_to_roaming_npc("P01", d.active_roaming["ragna"], text)
        d.active_roles.clear()
        d._home_share = lambda: 0.5
        with patch("src.world_director.HOME_MERCHANTS", frozenset(MERCHANTS)):
            d._last_global_special_spawn_at, d.special_spawn_times, d.special_retry_after = 0.0, {}, {}
            d.priority_special_queue.clear()
            self.assertTrue(await d._maybe_spawn_wanderer(time.time() + 9000))
        self.assertIn("mori", d.active_roles)
        self.rcon.log.clear()
        for text in ("hello", "who are you?", "what do you sell?", "sell me cod", "tell me about Ragna", "live here", "any work for me?", "blorp"):
            await d._talk_to_role_npc("P01", "mori", text)
        said = "\n".join(self.rcon.log)
        self.assertIn("5x Cod", said)
        self.assertIn("River Pirate", said)
        self.assertEqual(self.trouble.found, [])

    def test_broken_entries_are_left_out_with_a_word(self) -> None:
        good = next(n for n in parsed("roaming_npcs.yaml")["npcs"] if n["id"] == "garrett")
        self.assertEqual(load_cast(None, roaming=True), {})
        self.assertEqual(load_cast({"npcs": None}, roaming=False), {})
        for change, word in (({"id": "Bad Id"}, "id"), ({"mc_name": "a b"}, "mc_name"), ({"title": None}, "missing title"), ({"difficulty": "x"}, "difficulty"),
                             ({"equipment": {}}, "strength"), ({"equipment": {"mainhand": "minecraft:stick"}}, "strength")):
            entry = {k: v for k, v in {**good, **change}.items() if v is not None}
            with self.subTest(change=change), self.assertLogs("mc1.roster", "WARNING") as said:
                self.assertEqual(load_cast({"npcs": [entry]}, roaming=True), {})
            self.assertIn(word, said.output[0])
        with self.assertLogs("mc1.roster", "WARNING"):
            self.assertEqual(list(load_cast({"npcs": [good, "text", {**good, "id": "twin"}]}, roaming=True)), ["garrett"])


LINES = (
    "!next", "!npc", "!spar", "!trial", "@bram build me a house", "invite Cedric",
    "@cedric come here", "@valen start a brawl", "Valen, open a trial here", "@orin claim my bounty", "@god who can I hire?", "@god give me a decree",
    "where is Thorne?", "@sera follow me", "@mira hello", "@odette hello", "@kestrel find a village", "@thalassa show me a wreck", "!quests", "!rep",
    "!spar garrett", "!spar stop", "invite Thorne", "yes", "@thorne hire Finn", "@thorne who are your fighters?", "remind me in 5 minutes to eat", "!status",
)


if __name__ == "__main__":
    unittest.main()
