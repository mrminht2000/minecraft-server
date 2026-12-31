"""What players say to the merchants and to Aetherion, line by line, and what has to come of it (`qa_guild_corpus.txt`).

Every line runs through the real chat path, without a language model. Checked is what matters: which tool, which fact, and
above all that nothing is paid, hired or started unasked. Wording is free: an answer is named by where it comes from."""

from __future__ import annotations

import asyncio
import random
import re
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from src.fallback_engine import _WARES, _match_natural_trade, orders_ware
from src.llm_brain import NpcDecision
from src.world_director import ActiveRoleNpc
from tests.fakes import FakeBrain, FakeRcon, default_rcon_replies, make_director

CORPUS = Path(__file__).with_name("qa_guild_corpus.txt")
GOD = "god_aetherion"
WORLD = {"vesper": "minecraft:the_nether", "xylar": "minecraft:the_end"}
PURSE = {f"minecraft:{k}": n for k, n in (
    ("emerald", 200), ("gold_ingot", 100), ("ender_pearl", 16), ("golden_apple", 8), ("amethyst_shard", 32), ("lapis_lazuli", 64))}
SWITCHES = {f"worker_{w}": True for w in ("mira", "tomas", "odette", "dorin", "kestrel")} | {"companion_v2": True, "bram_contract_v2": True}


def said(cmd: str) -> str:
    """The text of a tellraw command without the name in front."""
    text = "".join(re.findall(r'"text": "((?:[^"\\]|\\.)*)"', cmd)).replace('\\"', '"').replace("\\n", " ")
    return text.split("] ", 1)[-1]


class Village(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        asyncio.get_running_loop().set_debug(False)  # a thousand lines: twice as fast
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.bags: dict[str, dict[str, int]] = {}
        self.dim = "minecraft:overworld"
        village = self

        class Here(dict):  # everybody is where the talk is
            def get(self, key: str, default: Any = None) -> str:
                return village.dim

        self.rcon = FakeRcon(replies=default_rcon_replies(players=["Q000"], inventories=self.bags, dimensions=Here()))
        self.last = NpcDecision("", "", "none", {}, 0, "")
        self.brain = FakeBrain(decision=self.scripted)
        self.d, self.mem, _, _ = await make_director(Path(self._tmp.name), rcon=self.rcon, brain=self.brain, settings_overrides=SWITCHES)
        self.trial = self.d.start_ascension_trial = AsyncMock()
        self.hire = self.d._hire_companion = self.d._hire_builder = self.d._hire_worker = AsyncMock(return_value=(True, "Hired."))
        self.d._get_or_roll_special_deal = AsyncMock(return_value=(None, False))
        self.d._persist_active_builders = self.d.dismiss_god = AsyncMock()
        self.d._summon_god_near = AsyncMock(return_value=True)
        real = asyncio.sleep
        quick = patch("asyncio.sleep", lambda sec=0, *a: real(sec if sec > 10 else 0))  # the 3 s of a recall
        quick.start()
        self.addCleanup(quick.stop)
        self.n = 0

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    def scripted(self, **kw: Any) -> NpcDecision:
        self.last = kw["fallback_fn"]()
        self.tool = self.last.tool
        return self.last

    async def meet(self, npc: str, **state: int) -> str:
        """A new player in front of this NPC; nobody else is near."""
        self.n += 1
        p = f"Q{self.n:03d}"
        self.dim = WORLD.get(npc, "minecraft:overworld")
        self.bags[p] = dict(PURSE)
        self.d.online_players = {p, "Q000"}
        self.d.player_positions = {p: (0.5, 70.0, 0.5, self.dim), "Q000": (900.5, 70.0, 0.5, self.dim)}
        self.d.active_roles.clear()
        self.d.guardrails.active_sky_vote = None
        self.d.god_active, self.d.god_summoner = False, None
        self.d._merchant_away_until.clear()
        if npc != GOD:
            self.d.active_roles[npc] = ActiveRoleNpc(npc, npc, f"mc1_role_{npc}", self.dim, 0, time.time() + 9e3, 3.5, 70, 0.5)
            mythic = (self.d.role_cfgs[npc].get("mythic_trades") or [{"id": ""}])[0]["id"]
            await self.mem.set_kv(f"daily_mythic:{npc}:{self.d._today_key()}", {"trade_id": mythic, "available": False, "sold": False, "sold_to": ""})
        for faction, key in (("valoria_guild", "rep"), ("shadow_syndicate", "syn")):
            if state.get(key):
                await self.mem.adjust_reputation(p, state[key], faction=faction)
        for _ in range(state.get("kills", 0)):
            await self.mem.record_bandit_kill(p, "garrett", "Garrett", 2)
        for item in ("wheat", "pumpkin", "apple") if state.get("goods") else ():
            self.bags[p][f"minecraft:{item}"] = 64
        return p

    async def say(self, npc: str, p: str, text: str) -> str:
        """What came of these words, in one label (see the head of the corpus)."""
        self.rcon.log.clear()
        self.trial.reset_mock()
        self.hire.reset_mock()
        self.tool = "none"
        bag, rep = dict(self.bags[p]), await self.mem.get_reputation(p)
        quests = len(await self.mem.get_active_quests(p))
        await self.d._handle_chat(p, text if text.startswith("@") else f"@{'god' if npc == GOD else npc} {text}")
        await asyncio.sleep(0)
        self.lines = [said(c) for c in self.rcon.log if "tellraw" in c and p in c or "tellraw @a" in c]
        if (vote := self.d.guardrails.active_sky_vote) and vote.task:
            vote.task.cancel()
        self.angry = await self.mem.get_reputation(p) < rep
        now = self.bags[p]
        gained = [k.split(":")[1] for k in now if now[k] > bag.get(k, 0)]
        paid = [k.split(":")[1] for k in bag if now.get(k, 0) < bag[k]]
        offer = self.d._pending_hire_offers.get(p.lower())
        if self.trial.await_count:
            return "starts trial"
        if self.hire.await_count:
            return "hires"
        if len(await self.mem.get_active_quests(p)) > quests:
            return "task"
        if paid and gained:
            return f"buys {' '.join(gained)}"
        if paid:
            return f"pays {' '.join(paid)}"
        if gained:
            return f"gets {' '.join(gained)}"
        if offer:
            args = offer["args"]
            what = args.get("trade_id") or args.get("companion_id") or args.get("kind") or ""
            return f"asks {offer['tool'] if offer['tool'] != 'execute_trade' else ''} {what}".replace("  ", " ").strip()
        if self.tool not in {"none", "execute_trade"}:
            return f"does {self.tool}"
        return self.source(npc, p, self.lines[0] if self.lines else "")

    def source(self, npc: str, p: str, line: str) -> str:
        """Which entry of lore.yaml, or which scripted answer, this line is."""
        lore = self.d.lore
        if not line:
            return "silence"
        if line.startswith("I sell: "):
            return "wares"
        if found := re.search(r"\b(\w+) sells: ", line):
            return f"seller {found[1]}"
        rep = "the reputation given below"
        texts = {"job": "job", **{k: k for k in lore.npcs[npc] if k not in {"voice", "does"}}}
        named = [(k, lore._say(lore.npcs[npc][k])) for k in texts if k in lore.npcs[npc]]
        named += [(k, lore._say(t["fact"])) for k, t in lore._topics.get(npc, {}).items()]
        named += [(k, lore._say(t["fact"])) for k, t in lore.realm.items()]
        named += [("struck", lore.struck(npc))]
        for key, text in named:
            if line == text or (rep in text and line.startswith(text.split(rep)[0])):
                return key
        cold = [v for k in ("low_rep_scorned", "low_rep_hated") for v in self.d.role_cfgs.get(npc, {}).get(k) or []]
        if any(line == v.replace("{player}", p) for v in cold):
            return "scorned"
        if any(line.startswith(use) for use in lore.wares.values()):
            return "use"
        for key, variants in lore.voices[lore.npcs[npc]["voice"]].items():
            for v in variants:
                pattern = re.sub(r"\\\{(\w+)\\\}", ".+", re.escape(v))
                if re.search(pattern, line):
                    return key if key == "unclear" else f"talk {key}"
        for start, label in (
            ("As you wish", "no"), ("As thou wilt", "no"), ("No shame", "no"), ("Yes to what", "yes?"), ("That is not on my shelf", "not sold"),
            ("My tomes", "tomes"), ("Five trials", "trials"), ("Four blades", "fighters"), ("Here is what you should know", "fighters"),
            ("Sera, Finn, Elara and Garrick fight", "about fighters"), ("Once a day I may", "terms"), ("I can close thy wounds", "terms"),
            ("I can banish", "terms"), ("A Decree:", "terms"), ("Such treasures", "refused"), ("Valoria's pact", "refused"), ("Easy there", "not today"), ("Mind your words", "offended"), ("Hah, now you speak", "liked"), ("It is ", "clock"),
        ):
            if line.startswith(start):
                return label
        if about := re.match(r"(?:Free now\. |Works for \w+\. )?(Bram|Mira|Tomas|Dorin|Kestrel) \w+s ", line):
            return f"about {about[1]}"
        return f"“{' '.join(line.replace(p, 'P').split()[:5])}”"


def corpus() -> list[tuple[str, dict[str, int], list[tuple[str, str]]]]:
    """[(npc, state, [(line, label), ...]), ...]: one entry for each talk."""
    talks: list[tuple[str, dict[str, int], list[tuple[str, str]]]] = []
    npc = ""
    for raw in CORPUS.read_text(encoding="utf-8").splitlines():
        if not raw.strip() or raw.startswith("#"):
            continue
        if raw.startswith("["):
            npc = raw.strip("[] ")
            continue
        text, label = (s.strip() for s in raw.rsplit(" = ", 1))
        if text.startswith("> "):
            talks[-1][2].append((text[2:], label))
            continue
        state = {k: int(v) for k, v in re.findall(r"\b(\w+):(-?\d+)", text[1 : text.index("}")])} if text.startswith("{") else {}
        for one in (npc,) if npc != "everybody" else (*_WARES, GOD):
            talks.append((one, state, [(re.sub(r"^\{[^}]*\} *", "", text), label)]))
    return talks


class TestCorpus(Village):
    async def test_every_line(self) -> None:
        random.seed(7)
        for npc, state, talk in corpus():
            p = await self.meet(npc, **state)
            for text, label in talk:
                got = await self.say(npc, p, text)
                with self.subTest(npc=npc, text=text):
                    self.assertIn(got, [s.strip() for s in label.split(" | ")], self.lines)
                    self.assertEqual(self.angry, "angry" in state, "hard feelings")


class TestWrongModel(Village):
    """The language model picks a tool the words do not ask for: nothing is taken, hired or started."""

    CASES = [
        ("barnaby", "hello", "execute_trade", {"trade_id": "saddle"}), ("barnaby", "I already have a saddle", "execute_trade", {"trade_id": "saddle"}),
        ("barnaby", "nice weather", "execute_trade", {"trade_id": "nautilus"}), ("barnaby", "buy a name tag", "execute_trade", {"trade_id": "saddle"}),
        ("barnaby", "tôi có yên rồi", "execute_trade", {"trade_id": "saddle"}), ("barnaby", "hello", "give_item", {"item": "diamond"}),
        ("barnaby", "hello", "unlock_vip_discount", {}), ("barnaby", "hello", "hire_mira", {}), ("barnaby", "yes", "execute_trade", {"trade_id": "saddle"}),
        ("orin", "hello", "start_ascension_trial", {}), ("orin", "my friend died in a trial", "start_ascension_trial", {}),
        ("orin", "what is your job?", "offer_quest", {}), ("orin", "good job", "offer_quest", {}), ("orin", "I love steel", "execute_trade", {"trade_id": "anvil"}),
        ("orin", "lend me Bram", "hire_builder", {}), ("valen", "hello", "start_trial", {"tier": 5}), ("valen", "stop the trial", "start_trial", {}),
        ("eldrin", "curse you!", "cleanse_curse", {}), ("eldrin", "my sword is cursed", "cleanse_curse", {}), ("eldrin", "hello", "cleanse_curse", {}),
        ("thorne", "Sera is pretty", "hire_companion", {"companion_id": "sera"}), ("thorne", "don't hire Sera", "hire_companion", {"companion_id": "sera"}),
        ("cedric", "Bram is great", "hire_builder", {}), ("cedric", "I love bells", "execute_trade", {"trade_id": "sanctuary_bell"}),
        ("freya", "how is the harvest?", "offer_quest", {}), ("freya", "I want to eat cake with you", "execute_trade", {"trade_id": "cake"}),
        ("aldric", "sell me an enchanted book", "execute_trade", {"trade_id": "book_quill"}), ("xylar", "in the end I won", "execute_trade", {"trade_id": "end_rods"}),
        ("vesper", "buy 10 obsidian", "execute_trade", {"trade_id": "obsidian"}), ("lyra", "I hate brewing", "complete_quest", {}),
        (GOD, "hello", "astral_recall", {}), (GOD, "I recall that day", "astral_recall", {}), (GOD, "I offer you my thanks", "divine_offering", {"kind": "tribute"}),
        (GOD, "you are kind", "divine_offering", {"kind": "absolution"}), (GOD, "Q000 is my friend", "astral_tether", {"target": "Q000"}),
        (GOD, "yes", "astral_recall", {}), (GOD, "is it raining?", "set_weather_clear", {}), (GOD, "I like rain", "set_weather_clear", {}),
        (GOD, "give me diamonds", "grant_blessing", {"item": "diamond", "count": 64}), (GOD, "don't heal me", "heal_and_feed", {}), (GOD, "hello", "kill_all", {}),
    ]

    async def test_a_wrong_tool_costs_nothing(self) -> None:
        for npc, text, tool, args in self.CASES:
            p = await self.meet(npc)
            self.brain.decision = NpcDecision("Done!", "friendly", tool, dict(args), 0, "", provider="qwen")
            got = await self.say(npc, p, text)
            with self.subTest(npc=npc, text=text, tool=tool):
                self.assertNotIn(got.split()[0], {"buys", "pays", "gets", "hires", "task", "starts"})
                self.assertIsNone(self.d.guardrails.active_sky_vote)
                self.assertFalse(self.d.guardrails.pending_tethers)
                if tool in {"execute_trade", "cleanse_curse", "astral_recall", "divine_offering"}:
                    self.assertNotIn("Done!", self.lines[0], "it must not sound as if something was done")

    async def test_a_greeting_stays_a_greeting_and_an_order_an_order(self) -> None:
        for npc, text, tool, args, want in (
            ("barnaby", "hello", "execute_trade", {"trade_id": "saddle"}, "talk greet"),
            ("barnaby", "gimme that horse seat", "execute_trade", {"trade_id": "saddle"}, "asks saddle"),  # the model's guess, asked first
            ("barnaby", "buy a saddle", "execute_trade", {"trade_id": "saddle"}, "buys saddle"),
            ("eldrin", "lift the curse", "cleanse_curse", {}, "pays emerald"), ("orin", "give me a task", "offer_quest", {}, "task"),
            ("orin", "good job", "offer_quest", {}, "talk praise"), ("valen", "start trial", "start_trial", {}, "starts trial"),
            (GOD, "bring me home please", "astral_recall", {}, "pays emerald"), (GOD, "you are kind", "divine_offering", {"kind": "tribute"}, "talk praise"),
        ):
            p = await self.meet(npc)
            self.brain.decision = NpcDecision("Done!", "friendly", tool, dict(args), 0, "", provider="qwen")
            with self.subTest(npc=npc, text=text):
                self.assertEqual(await self.say(npc, p, text), want, self.lines)


class TestKnowledge(Village):
    async def test_everybody_explains_himself_and_each_of_his_wares_and_subjects(self) -> None:
        lore = self.d.lore
        for npc in (*self.d.role_cfgs, GOD):
            p = await self.meet(npc)
            for text in ("what can you do?", "bạn làm được gì", "who are you"):
                self.assertEqual(await self.say(npc, p, text), "job", npc)
            for key, topic in lore._topics.get(npc, {}).items():
                for word in topic["triggers"]:
                    line = lore.rule(npc, f"tell me more about {word}")
                    facts = [lore._say(t["fact"]) for t in (*lore._topics[npc].values(), *lore.realm.values())] + list(lore.npcs[npc].values())
                    self.assertIn(line, facts, f"{npc}: {key}: {word}")
        ids = {t["id"] for cfg in self.d.role_cfgs.values() for kind in ("trades", "vip_trades", "mythic_trades") for t in cfg.get(kind) or []}
        self.assertEqual(ids - {"sanctuary_bell"}, set(lore.wares), "every ware has its use; the Bell has a rule of its own")

    def test_every_ware_is_known_by_its_own_name_and_nobody_sells_another_in_its_place(self) -> None:
        for npc, cfg in self.d.role_cfgs.items():
            for ware in cfg["trades"]:
                name = re.sub(r"^\d+x |\W*[(—].*| Lv\..*", "", ware["label"]).lower()
                self.assertEqual((_match_natural_trade(npc, f"buy {name}", False) or ("",))[0], ware["id"], f"{npc}: {name}")
                self.assertTrue(orders_ware(npc, f"buy {name}", ware["id"], ware["sell_count"], False), name)
                self.assertFalse(orders_ware(npc, f"how much is {name}?", ware["id"], ware["sell_count"], False), name)
                self.assertFalse(orders_ware(npc, f"buy 77 {name}", ware["id"], ware["sell_count"], False), name)
                for other in set(_WARES) - {npc}:
                    found = _match_natural_trade(other, f"buy {name}", False)
                    if found and not name.endswith("arrows"):  # Valen's arrows are spectral, and he has no others
                        theirs = next(t for t in self.d.role_cfgs[other]["trades"] if t["id"] == found[0])
                        self.assertEqual(theirs["sell_item"], ware["sell_item"], f"{other} for {name}")

    async def test_hearsay_is_true_and_in_his_own_voice(self) -> None:
        lore = self.d.lore
        for npc in self.d.role_cfgs:
            p = await self.meet(npc)
            for other in ("orin", "vesper", "garrett", "malrec", GOD):
                if other == npc:
                    continue
                name = other.split("_")[-1].capitalize()
                kind = "rumor" if other in {"garrett", "malrec"} else "knows"
                self.assertEqual(await self.say(npc, p, f"what do you know about {name}?"), f"talk {kind}", self.lines)
                self.assertIn(lore.about(other), self.lines[0])

    async def test_merchants_and_the_god_keep_notes_and_a_note_is_never_an_order(self) -> None:
        for npc in ("barnaby", "cedric", "orin", GOD):
            name = "Aetherion" if npc == GOD else npc.capitalize()
            for text in ("remind me in 5 minutes to buy a saddle", f"{name}, remember my farm is south", "nhắc tôi 5 phút nữa mua chuông", "remember to heal me"):
                p = await self.meet(npc)
                got = await self.say(npc, p, text)
                with self.subTest(npc=npc, text=text):
                    self.assertRegex(self.lines[0], "I remind you|I shall remember this")
                    self.assertRegex(got, "^“")  # nothing bought, done or offered
        for npc, text, want in (
            ("barnaby", "remind me how much is a saddle", "asks saddle"), ("cedric", "forget it", "no"), ("cedric", "Orin, remember my name", "talk heard"),
            ("orin", "forget the task", "does abandon_quest"), ("orin", "dig a tunnel", "asks hire_dorin"), ("aldric", "build a bridge", "about Bram"),
            ("barnaby", "how do I beat you?", "struck"), (GOD, "xây xấu quá", "talk insult"), (GOD, "find a village", "does locate_hint"),
        ):
            with self.subTest(npc=npc, text=text):
                self.assertEqual(await self.say(npc, await self.meet(npc), text), want)

    async def test_words_for_a_friend_are_no_business_of_the_npc(self) -> None:
        p = await self.meet("barnaby")
        self.rcon.replies["data get entity Q"] = lambda c: "[-90.0f, 0.0f]" if c.endswith("Rotation") else "[0.5d, 70.0d, 0.5d]"
        for text in ("Q000, buy a saddle", "hey Q000 sell me a saddle", "do you think aetherion is strong?", "I met aetherion yesterday"):
            self.rcon.log.clear()
            await self.d._handle_chat(p, text)
            self.assertEqual(self.bags[p], PURSE, text)
            self.assertFalse(self.d.god_active, text)


if __name__ == "__main__":
    unittest.main()
