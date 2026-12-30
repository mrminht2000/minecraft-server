"""Captain Thorne's fighters: tactics, pay chest, going on after the paid time, what is said about them, their pages in the book."""

from __future__ import annotations

import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from src.fighter_desk import FIGHTERS, asks_roster, asks_tactic, parse_tactic, sets_pay_chest
from src.log_watcher import LogEvent, parse_line_event
from tests.test_phase_h5_companion import _fake_spawn, _make_h5_director


class PayChest:
    """The mod's side of the pay chest: takes each key once."""

    def __init__(self, emeralds: int | None = 64) -> None:
        self.emeralds, self.keys, self.fail_once = emeralds, {}, False

    def __call__(self, cmd: str) -> str:
        words = cmd.split()
        if words[2] == "paychest":
            self.emeralds = self.emeralds or 0
            return f"FIGHTERPAY pos=1,64,2 dim=minecraft:overworld emeralds={self.emeralds}"
        if self.emeralds is None:
            return "ERR no_paychest"
        if words[2] == "funds":
            return f"FIGHTERPAY pos=1,64,2 dim=minecraft:overworld emeralds={self.emeralds}"
        fee, key = int(words[4]), words[5]
        if key not in self.keys:
            if self.emeralds < fee:
                return f"ERR insufficient_funds need={fee} have={self.emeralds}"
            self.emeralds -= fee
            self.keys[key] = f"PAID fee={fee} back=0"
        if self.fail_once:
            self.fail_once = False
            return ""  # the answer was lost on the way
        return self.keys[key]


class TestWords(unittest.TestCase):
    def test_tactics(self) -> None:
        for want, lines in {
            "evade": ("avoid fights", "@sera né tránh đi", "don't fight", "đừng đánh nữa", "stay out of the fight", "không giao tranh nhé"),
            "defend": ("defensive", "be defensive please", "phòng thủ", "can you be defensive?", "chuyển sang phòng thủ"),
            "aggressive": ("be aggressive", "attack everything", "hung hăng lên", "chủ động tấn công"),
            "counter": ("only counter", "chỉ phản công", "only fight if attacked", "don't attack unless they hit us", "fight back only"),
            "": ("follow me", "defend me", "the zombies are aggressive", "what is your tactic?", "should I attack everything?", "attack that creeper",
                 "guard here", "bảo vệ tôi", "extend 1 hour", "yes"),
        }.items():
            for line in lines:
                self.assertEqual(parse_tactic(line), want, line)
        for line in ("what is your tactic?", "chiến thuật hiện tại là gì", "change tactics", "how do you fight?"):
            self.assertTrue(asks_tactic(line), line)
        self.assertFalse(asks_tactic("be defensive"))

    def test_pay_chest_and_roster(self) -> None:
        for line in ("this is your pay chest", "đây là rương lương của bạn", "lấy lương ở rương này", "set your pay chest", "tôi muốn thiết lập pay chest"):
            self.assertTrue(sets_pay_chest(line), line)
        for line in ("is this your pay chest?", "where is your pay chest", "show me your chest", "follow me"):
            self.assertFalse(sets_pay_chest(line), line)
        for line in ("who can I hire?", "what NPCs do you have?", "thông tin các NPC có thể thuê", "list your fighters", "có những ai để thuê"):
            self.assertTrue(asks_roster(line), line)
        for line in ("hello", "what do you sell?", "hire Sera", "tell me about Elara"):
            self.assertFalse(asks_roster(line), line)

    def test_log_lines(self) -> None:
        for line, kind, player, text in (
            ("CATALOG_PEOPLE P01", "catalog_people", "P01", ""), ("ALLY_TACTIC P01 sera DEFEND", "ally_tactic", "P01", "sera|defend"),
        ):
            ev = parse_line_event(f"[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] {line}")
            self.assertEqual((ev.kind, ev.player, ev.text), (kind, player, text), line)


class TestFighters(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.d, self.mem, self.rc = await _make_h5_director(Path(self._tmp.name))
        for other in ("P02", "P03", "P04"):  # nobody else within earshot
            self.d.player_positions[other] = (500.0, 64.0, 0.0, "minecraft:overworld")
        self.chest = PayChest()
        for what in ("funds", "charge", "paychest"):
            self.rc.replies[f"humanai companionv2 {what} "] = self.chest
        self.rc.replies["humanai companionv2 tactic "] = lambda c: f"COMPANIONV2_TACTIC bot={c.split()[3]} tactic={c.split()[4].upper()}"
        self.rc.replies["humanai companionv2 tactics "] = "TACTICS shown"
        self.bag: list[int] = []

        async def bag(p: str, need: int) -> bool:
            self.bag.append(need)
            return False

        self.d._take_emeralds_or_blocks = bag  # type: ignore[method-assign]

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    def hired(self, cid: str = "elara", left: float = 100.0, prepaid: int = 0) -> object:
        act = _fake_spawn(self.d, cid, "P01")
        act.is_companion, act.owner_player, act.companion_unit_cost = True, "P01", 16
        act.companion_expires_at, act.companion_prepaid_emeralds = time.time() + left, prepaid
        return act

    def said(self) -> str:
        return " ".join(c for c in self.rc.log if "tellraw" in c)

    async def test_asks_and_a_yes_is_paid_from_the_chest(self) -> None:
        act = self.hired()
        await self.d._tick_companion_v2_expiry(act, time.time())
        self.assertIn("Shall I stay with you? 16 Emeralds", self.said())
        self.assertEqual(self.chest.emeralds, 64, "asking takes nothing")
        n = len(self.rc.log)
        await self.d._tick_companion_v2_expiry(act, time.time())
        self.assertNotIn("Shall I stay", " ".join(self.rc.log[n:]), "asked once")
        await self.d._handle_chat("P01", "yes")
        self.assertEqual((self.chest.emeralds, act.companion_prepaid_emeralds, self.bag), (48, 16, []))
        act.companion_expires_at = time.time() - 1
        self.assertFalse(await self.d._tick_companion_v2_expiry(act, time.time()), "he stays")
        self.assertGreater(act.companion_expires_at, time.time() + 1100)
        self.assertEqual((self.chest.emeralds, act.companion_prepaid_emeralds), (48, 0))
        await self.d._handle_chat("P01", "yes")
        self.assertEqual(self.chest.emeralds, 48, "a second yes answers nothing")

    async def test_a_bare_yes_beside_a_friend_needs_the_name(self) -> None:
        act = self.hired()
        self.d.player_positions["P02"] = (2.0, 64.0, 0.0, "minecraft:overworld")
        await self.d._tick_companion_v2_expiry(act, time.time())
        await self.d._handle_chat("P01", "yes")
        self.assertEqual(self.chest.emeralds, 64)
        self.assertIn("@elara yes", self.said())
        await self.d._handle_chat("P01", "@elara yes")
        self.assertEqual(self.chest.emeralds, 48)

    async def test_no_and_silence_take_nothing(self) -> None:
        act = self.hired()
        await self.d._tick_companion_v2_expiry(act, time.time())
        await self.d._handle_chat("P01", "@elara no")
        act.companion_expires_at = time.time() - 1
        self.assertTrue(await self.d._tick_companion_v2_expiry(act, time.time()), "he leaves")
        self.assertEqual((self.chest.emeralds, self.bag), (64, []))

    async def test_yes_after_he_left_brings_him_back(self) -> None:
        act = self.hired(left=170.0)
        await self.d._tick_companion_v2_expiry(act, time.time())
        act.companion_expires_at = time.time() - 1
        act.companion_seen_at = time.time()
        await self.d._tick_companion_v2_expiry(act, time.time())
        self.assertIn("p01", self.d.paused_companions)
        await self.d._handle_chat("P01", "@elara yes")
        self.assertEqual((self.chest.emeralds, self.d.paused_companions["p01"]["prepaid_emeralds"]), (48, 16))
        self.assertFalse(self.d._companion_unpaid(self.d.paused_companions["p01"]))

    async def test_always_goes_on_by_himself_until_the_chest_is_empty(self) -> None:
        act = self.hired(left=100.0)
        self.chest.emeralds = 40
        await self.d._handle_chat("P01", "@elara always extend")
        for want in (24, 8):
            act.companion_expires_at = time.time() - 1
            self.assertFalse(await self.d._tick_companion_v2_expiry(act, time.time()))
            self.assertEqual(self.chest.emeralds, want)
        act.companion_expires_at = time.time() + 60
        await self.d._tick_companion_v2_expiry(act, time.time())
        self.assertIn("pay chest runs dry", self.said())
        act.companion_expires_at = time.time() - 1
        self.assertTrue(await self.d._tick_companion_v2_expiry(act, time.time()))
        self.assertEqual((self.chest.emeralds, self.bag), (8, []), "never out of the bag unasked")
        self.chest.emeralds = 20
        await self.d._handle_chat("P01", "@elara yes")
        self.assertEqual((self.chest.emeralds, self.d.paused_companions["p01"]["prepaid_emeralds"]), (4, 16), "filled again, a yes calls him back")
        await self.d._handle_chat("P01", "@elara stop extending automatically")
        self.assertEqual(self.d.companion_auto, {})

    async def test_a_failed_save_does_not_lose_what_the_chest_paid(self) -> None:
        act = self.hired()
        with patch("src.world_director.transfer_purchase", side_effect=RuntimeError("disk full")), self.assertRaises(RuntimeError):
            await self.d._prepay_companion_turns("P01", act, 1)
        self.assertEqual((self.chest.emeralds, act.companion_prepaid_emeralds), (48, 16))

    async def test_many_ways_to_say_always(self) -> None:
        self.hired()
        for line in ("always extend, don't ask", "always extend", "tự động gia hạn nhé", "luôn gia hạn, đừng hỏi", "extend by yourself from now on"):
            self.d.companion_auto.clear()
            await self.d._handle_chat("P01", f"@elara {line}")
            self.assertEqual(self.d.companion_auto, {"p01:elara": True}, line)
        for line in ("don't extend automatically", "đừng tự gia hạn nữa", "stop the auto renew"):
            self.d.companion_auto["p01:elara"] = True
            await self.d._handle_chat("P01", f"@elara {line}")
            self.assertEqual(self.d.companion_auto, {}, line)
        await self.d._handle_chat("P01", "@elara do you always extend?")
        self.assertEqual(self.d.companion_auto, {})
        self.assertEqual(self.chest.emeralds, 64)

    async def test_lost_answer_is_not_paid_twice(self) -> None:
        act = self.hired()
        self.chest.fail_once = True
        ok, note = await self.d._prepay_companion_turns("P01", act, 1)
        self.assertTrue(ok, note)
        self.assertEqual((self.chest.emeralds, act.companion_prepaid_emeralds), (48, 16))
        await self.d._prepay_companion_turns("P01", act, 1)
        self.assertEqual((self.chest.emeralds, act.companion_prepaid_emeralds), (32, 32), "the next turn has a key of its own")
        self.assertEqual((await self.mem.get_kv("companion_bonds"))["p01:elara"]["charges"], 2)

    async def test_without_a_chest_a_yes_asks_the_bag(self) -> None:
        self.chest.emeralds = None
        act = self.hired()
        await self.d._tick_companion_v2_expiry(act, time.time())
        self.assertIn("this is your pay chest", self.said())
        await self.d._handle_chat("P01", "@elara yes")
        self.assertEqual(self.bag, [16])
        self.assertIn("p01", self.d._extend_asked, "he may fill the chest and say yes again")

    async def test_a_friend_pays_from_his_own_bag(self) -> None:
        act = self.hired()
        await self.d._prepay_companion_turns("P02", act, 1)
        self.assertEqual((self.chest.emeralds, self.bag), (64, [16]))

    async def test_pay_chest_by_words(self) -> None:
        self.hired()
        await self.d._handle_chat("P01", "@elara this is your pay chest")
        self.assertTrue(any(c == "humanai companionv2 paychest P01 P01" for c in self.rc.log))
        self.assertIn("I take my pay from the chest at 1, 64, 2", self.said())

    async def test_tactics_are_told_kept_and_shown(self) -> None:
        act = self.hired("sera")
        await self.d._handle_chat("P01", "@sera chỉ phản công")
        self.assertIn("humanai companionv2 tactic Sera counter", self.rc.log)
        self.assertEqual(await self.mem.get_kv("companion_tactics"), {"p01:sera": "counter"})
        await self.d._handle_chat("P01", "@sera what is your tactic?")
        self.assertIn("I only strike back now", self.said())
        self.assertIn("humanai companionv2 tactics P01", self.rc.log)
        await self.d.handle_log_event(LogEvent("ally_tactic", "P01", "sera|defend"))
        self.assertEqual(self.d._tactic_of("P01", "sera"), "defend")
        await self.d.handle_log_event(LogEvent("ally_tactic", "P01", "sera|nonsense"))
        self.assertEqual(self.d._tactic_of("P01", "sera"), "defend")
        self.rc.log.clear()
        await self.d._bind_companion(act, "follow")
        self.assertIn("humanai companionv2 tactic Sera defend", self.rc.log, "told again when he comes back")

    async def test_thorne_answers_about_the_one_he_was_asked_about(self) -> None:
        async def ask(line: str) -> tuple[str, str]:
            intro, lines = await self.d._fighter_question("P01", "thorne", line)
            return intro, "\n".join(lines)

        for line in ("tell me about Elara", "who is Elara?", "Elara làm được gì?", "thông tin Elara", "Elara"):
            intro, text = await ask(line)
            self.assertTrue(intro, line)
            self.assertIn("Healing", text, line)
            self.assertNotIn("Garrick", text, line)
            self.assertIn("Recruit 8, veteran 16, elite 32", text, line)
        for line in ("who can I hire?", "thông tin các NPC có thể thuê", "what NPCs do you have?"):
            intro, text = await ask(line)
            self.assertTrue(all(f.capitalize() in text for f in FIGHTERS), (line, text))
            self.assertGreaterEqual(len(text.splitlines()), 6)
        for line in ("hire Sera", "can I hire Elara?", "yes", "what if Sera dies?", "how long can I hire her?", "what do you sell?", "who can dig a tunnel?"):
            self.assertEqual((await ask(line))[0], "", line)
        intro, lines = await self.d._fighter_question("P01", "barnaby", "who is Garrick?")
        self.assertIn("Thorne", intro)
        self.assertIn("Garrick", lines[0])
        for line in [*(await self.d._fighter_roster("P01")), *(await self.d._fighter_card("P01", "garrick"))]:
            self.assertLessEqual(len(line), 130, line)

    async def test_the_language_model_is_not_asked(self) -> None:
        with patch.object(self.d.brain, "decide") as decide:
            await self.d._talk_to_role_npc("P01", "thorne", "tell me about Finn")
        decide.assert_not_called()
        self.assertIn("Bow, arrows", self.said())

    async def test_pages_about_people_fit_the_book(self) -> None:
        self.rc.replies["humanai worker list"] = "WORKERS n=1 | id=tomas-p02 type=tomas owner=P02 worker=tomas"
        self.hired("garrick", left=1000.0, prepaid=160)
        self.d.companion_tactics["p01:garrick"] = "counter"
        await self.d.handle_log_event(LogEvent("catalog_people", "P01", ""))
        pages = [c for c in self.rc.log if c.startswith("humanai people add P01 ")]
        self.assertGreaterEqual(len(pages), 4)
        self.assertEqual([c.split()[4] for c in pages], ["true", *["false"] * (len(pages) - 1)])
        self.assertEqual(self.rc.log[-1], "humanai people open P01")
        for cmd in pages:
            self.assertLess(len(cmd.encode()), 1300, "one RCON packet")
            name, button, command, body = cmd.split(" ", 5)[5].split("|")
            self.assertRegex(name, r"^[A-Z][a-z]+$")
            self.assertRegex(command, r"^(?:/(?:ally|chests) [a-z]+)?$")
            self.assertEqual(bool(button), bool(command))
            self.assertLessEqual(2 + sum(book_lines(ln) for ln in body.split("/")), 14, body)
        self.assertTrue(any("Garrick|Tactics|/ally garrick|" in c for c in pages))


def book_lines(text: str) -> int:
    """As CatalogPolicy.lines: pixels of the game's font on a page of 114."""
    def width(word: str) -> int:
        return sum(2 if c in "i.,:;!|'" else 3 if c == "l" else 4 if c in "tI[] " else 5 if c in "fk()\"<>" else 6 for c in word)

    lines, at = 1, 0
    for word in re.split(" ", text):
        if at and at + width(word) > 114:
            lines, at = lines + 1, 0
        at += width(word) + 4
    return lines


if __name__ == "__main__":
    unittest.main()
