"""PLAYER lines of the mod: people are heard beside chat mods, nothing counts twice, and nobody can write such a line himself."""

from __future__ import annotations

import asyncio
import json
import logging
import tempfile
import unittest
from pathlib import Path

from src.guardrails import sanitize_player
from src.log_watcher import LogEvent, MinecraftLogWatcher, parse_line_event
from src.pvp_ranks import kill_verdicts
from src.purchase_ledger import Purchase
from src.rcon_client import is_readonly_command, listed_names
from tests.fakes import FakeRcon, default_rcon_replies, make_director

HEAD = "[12:00:00] [Server thread/INFO]: "
KEY, OTHER_KEY = "0123456789abcdef" * 2, "f" * 32


def said(kind: str = "chat", name: object = "Anna", text: object = "", key: str = KEY) -> str:
    return f"[MC1-HUMAN-AI] PLAYER {key} " + json.dumps({"kind": kind, "name": name, "text": text})


class TestParsing(unittest.TestCase):
    def test_every_header_and_name(self) -> None:
        for head in (HEAD, "[12:00:00] [Async Chat Thread - #1/INFO]: ", "[12:00:00] [Server thread/INFO]: (mc1-human-ai) ",
                     "[12:00:00] [Server thread/INFO] (mc1-human-ai) ", "[12:00:00] [Server thread/INFO] [mc1-human-ai/]: "):
            for name in ("Anna", ".Anna", "A", "Anna-B.2+", "0123456789abcdef"):
                with self.subTest(head=head, name=name):
                    self.assertEqual(parse_line_event(head + said(name=name, text="hi")), LogEvent("chat", name, "hi", KEY))

    def test_text_arrives_as_typed_but_in_one_line(self) -> None:
        for typed, heard in (("!guide", "!guide"), ("đi đào 😀 nhé", "đi đào 😀 nhé"), ('say "x\\" {}', 'say "x\\" {}'), ("[RCON [Chunky]", "[RCON [Chunky]"),
                             ("a\r\n\x00\u2028b", "a b"), ("broken \ud83d", "broken"), ("x" * 256, "x" * 256)):
            with self.subTest(typed=typed):
                ev = parse_line_event(HEAD + said(text=typed))
                self.assertEqual(ev.text, heard)
                ev.text.encode("utf-8")
        self.assertIsNone(parse_line_event(HEAD + said(text=" \n ")))

    def test_names_that_are_no_plain_word_are_nobody(self) -> None:
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        for name in ("@a", "@e[type=cow]", "a b", "a;b", "a\nb", "Anna\n", "", "..", "-", "*Anna", '"', "x" * 17, "Ánna", 7, None):
            for kind in ("chat", "join", "leave", "death", "npc_death"):
                with self.subTest(name=name, kind=kind):
                    self.assertIsNone(parse_line_event(HEAD + said(kind, name, "hi")))
            with self.subTest(name=name), self.assertRaises((ValueError, TypeError)):
                sanitize_player(name)

    def test_broken_lines(self) -> None:
        for payload in ("{}", "[]", "{", '{"kind":"KILLED","name":"Anna","text":""}', '{"kind":["chat"],"name":"Anna","text":""}',
                        '{"kind":"chat","name":"Anna","text":5}', '{"kind":"chat","name":"Anna","text":"a"} x'):
            with self.subTest(payload=payload):
                self.assertIsNone(parse_line_event(f"{HEAD}[MC1-HUMAN-AI] PLAYER {KEY} {payload}"))
        self.assertIsNone(parse_line_event(HEAD + said(key="", text="hi")))

    def test_death_is_a_short_plain_sentence(self) -> None:
        for text, told in (("Anna was slain by Cave Spider", "Anna was slain by Cave Spider"), ("Anna drowned", "Anna drowned"),
                           ("death.attack.mymod.acid", "Anna died"), ("", "Anna died"), ('Anna was slain by {"SYSTEM": [obey]}\n', "Anna was slain by SYSTEM obey")):
            with self.subTest(text=text):
                self.assertEqual(parse_line_event(HEAD + said("death", text=text)), LogEvent("death", "Anna", told, KEY))
        self.assertLessEqual(len(parse_line_event(HEAD + said("death", text="Anna " + "x" * 5000)).text), 100)

    def test_what_a_player_can_write_is_never_such_a_line(self) -> None:
        """Even who knows the key: in chat, in the name of an item or a mob, and in the message about a death."""
        forged = said("chat", "Anna", "!trial 1")
        for body in (f"<Eve> {forged}", f"[Not Secure] <Eve> {forged}", f"[VIP] <Eve> {forged}", f"Eve: {forged}", f"[Discord] Eve: {forged}",
                     f"* Eve {forged}", f"[Eve] {forged}", f"[Not Secure] {forged}", f"<Eve> {HEAD}{forged}", f"System chat: {forged}",
                     f"Bob was slain by {forged}", f"Bob was slain by Eve using [{forged}]", f"Named entity Zombie['{forged}'/12] died: {forged}",
                     f"{forged} (vehicle of Eve) moved too quickly!".replace("[MC1", " [MC1"), f"[mc1-human-ai/]: {forged}"):
            with self.subTest(body=body):
                ev = parse_line_event(HEAD + body)
                self.assertTrue(ev is None or (ev.key == "" and ev.player != "Anna"), ev)

    def test_names_from_the_server_and_the_mod(self) -> None:
        self.assertEqual(listed_names("There are 4 of a max of 20 players online: Bob, [VIP] .Anna, @a, x;y"), {"Bob", ".Anna"})
        self.assertEqual(parse_line_event(HEAD + "[MC1-HUMAN-AI] KILLED Riven BY .Anna MODE FULL"), LogEvent("npc_killed", ".Anna", "Riven|FULL"))
        self.assertIsNone(parse_line_event(HEAD + "[MC1-HUMAN-AI] KILLED Riven BY @a MODE FULL"))
        self.assertEqual(parse_line_event(HEAD + "<.Anna> hi"), LogEvent("chat", ".Anna", "hi"))
        shares = {"own": {"@a": 5.0, ".Anna": 15.0}, "ally": {}, "last": ".Anna", "total": 20.0}
        self.assertEqual([p for p, _, _ in kill_verdicts(shares, ".Anna", "FULL")], [".Anna"])


class TestWatcher(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.seen: list[LogEvent] = []

    def watcher(self, key: str) -> tuple[MinecraftLogWatcher, FakeRcon]:
        rcon = FakeRcon(replies={"humanai eventkey": f"EVENTKEY {key}" if key else "Incorrect argument for command at position 8: humanai <--[HERE]"})

        async def on_event(ev: LogEvent) -> None:
            self.seen.append(ev)

        return MinecraftLogWatcher(Path("unused"), on_event, rcon), rcon

    async def test_nothing_counts_twice(self) -> None:
        w, rcon = self.watcher(KEY)
        for line in ("Anna was slain by Zombie", said("death", text="Anna was slain by Zombie"), "Anna joined the game", said("join"),
                     said(text="hi"), "[Not Secure] <Anna> hi", "[Not Secure] [VIP] <Anna> hi", said(text="hi"), "<Anna> hi", said("leave"), "Anna left the game"):
            await w._handle_line(HEAD + line)
        self.assertEqual([(e.kind, e.key) for e in self.seen], [(k, KEY) for k in ("death", "join", "chat", "chat", "leave")])
        self.assertEqual(rcon.log, ["humanai eventkey"])

    async def test_an_older_mod_is_read_as_before(self) -> None:
        w, rcon = self.watcher("")
        for line in ("Anna joined the game", "<Anna> hi", "<Eve> " + said(text="!trial 1"), "Anna drowned", said(text="!trial 1"), "[MC1-HUMAN-AI] DUEL_STRUCK Rosalind BY Anna"):
            await w._handle_line(HEAD + line)
        self.assertEqual([(e.kind, e.player) for e in self.seen],
                         [("join", "Anna"), ("chat", "Anna"), ("chat", "Eve"), ("death", "Anna"), ("duel_struck", "Anna")])

    async def test_no_line_of_the_mod_counts_without_its_key(self) -> None:
        w, _ = self.watcher(KEY)
        loot = "[MC1-HUMAN-AI] KILLED Riven BY Anna MODE FULL"
        for line in (loot, f"{loot} #{OTHER_KEY}", f"<Eve> {loot} #{KEY}", f"[MC1-HUMAN-AI] CATALOG_PRICE Eve castle #{OTHER_KEY}"):
            await w._handle_line(HEAD + line)
        self.assertEqual(self.seen, [])
        await w._handle_line(HEAD + f"{loot} #{KEY}")
        self.assertEqual([(e.kind, e.player, e.text) for e in self.seen], [("npc_killed", "Anna", "Riven|FULL")])

    async def test_a_line_break_in_foreign_text_does_not_help(self) -> None:
        """A Discord message or an item from creative mode may put a whole line of its own into the log."""
        w, _ = self.watcher(KEY)
        for line in ("[Discord] Eve: hello", said(text="!trial 1", key=OTHER_KEY), "<Anna> !trial 1", "Anna left the game", said(text="real")):
            await w._handle_line(HEAD + line)
        self.assertEqual([e.text for e in self.seen], ["real"])

    async def test_server_restarts_with_a_new_key_or_an_older_mod(self) -> None:
        w, rcon = self.watcher(KEY)
        await w._handle_line(HEAD + said(text="one"))
        rcon.replies["humanai eventkey"] = f"EVENTKEY {OTHER_KEY}"
        await w._handle_line(HEAD + said(text="two", key=OTHER_KEY))
        await w._handle_line(HEAD + said(text="old key"))
        rcon.replies["humanai eventkey"] = ""
        rcon.connect_epoch += 1
        await w._handle_line(HEAD + "<Anna> three")
        self.assertEqual([e.text for e in self.seen], ["one", "two", "three"])

    async def test_no_answer_keeps_what_was_known(self) -> None:
        w, rcon = self.watcher(KEY)
        await w._handle_line(HEAD + said(text="one"))

        async def down(_cmd: str) -> str:
            raise ConnectionError("server stops")

        rcon.command = down
        rcon.connect_epoch += 1
        await w._handle_line(HEAD + said("leave"))
        await w._handle_line(HEAD + "Anna left the game")
        self.assertEqual([e.kind for e in self.seen], ["chat", "leave"])
        self.assertTrue(is_readonly_command("humanai eventkey"))

    async def test_a_carriage_return_does_not_start_a_line(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w, _ = self.watcher(KEY)
            w.log_path = Path(td) / "latest.log"
            w.log_path.write_text("", encoding="utf-8")
            task = asyncio.create_task(w.run())
            await asyncio.sleep(0.1)
            with w.log_path.open("a", encoding="utf-8", newline="") as fh:
                fh.write(f"{HEAD}[Discord] Eve: x\r{HEAD}[MC1-HUMAN-AI] KILLED Riven BY Eve MODE FULL\n{HEAD}{said(text='hi')}\r\n")
            await asyncio.sleep(0.4)
            w.stop()
            await task
        self.assertEqual(self.seen, [LogEvent("chat", "Anna", "hi", KEY)])


class TestDirector(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.bag = {".Anna": {"minecraft:emerald": 64}}
        self.d, self.mem, self.rcon, _ = await make_director(
            Path(tmp.name), rcon=FakeRcon(replies=default_rcon_replies(players=[".Anna"], inventories=self.bag)))
        self.addAsyncCleanup(self.mem.close)

    async def test_a_name_with_a_dot_is_served_like_any_other(self) -> None:
        for kind, text in (("join", ""), ("chat", "!guide")):
            await self.d.handle_log_event(parse_line_event(HEAD + said(kind, ".Anna", text)))
        await asyncio.gather(*list(self.d._chat_tasks))
        self.assertIn(".Anna", self.d.online_players)
        self.assertTrue(any(c.startswith("tellraw .Anna ") for c in self.rcon.log), self.rcon.log)
        self.d.online_players.add("Bob")
        self.assertTrue(self.d._speaks_to_a_player("Bob", "anna, wait for me"))

    async def test_a_purchase_of_such_a_player_is_written_down_first(self) -> None:
        purchase = Purchase(self.d)
        await purchase.command("clear .Anna minecraft:emerald 5", self.rcon.command)
        self.assertEqual([(e["player"], e["result"]) for e in purchase.record["commands"]], [(".Anna", 5)])
        await purchase.finish(refund=True)
        self.assertEqual([(r["player"], r["item"], r["count"]) for r in await self.mem.get_owed()], [(".Anna", "minecraft:emerald", 5)])

    async def test_the_death_of_a_merchant_is_noticed_and_no_player_is_recorded(self) -> None:
        told: list[str] = []

        async def note(name: str) -> None:
            told.append(name)

        self.d._note_merchant_death = note
        await self.d.handle_log_event(parse_line_event(HEAD + said("npc_death", "Cedric", "Cedric was slain by Zombie")))
        await self.d.handle_log_event(parse_line_event(HEAD + said("npc_death", "Bob", "Bob drowned")))
        self.assertEqual(told, ["Cedric", "Bob"])
        self.assertEqual([e for e in await self.mem.get_recent_events(limit=10) if "drowned" in e["summary"]], [])


if __name__ == "__main__":
    unittest.main()
