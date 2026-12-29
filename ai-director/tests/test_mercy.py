"""Mercy for beginners, the ransom, its safety against a killed server, and why faking weakness brings nothing."""

import asyncio
import copy
import re
import time
import unittest
from unittest.mock import AsyncMock, patch

from src.log_watcher import LogEvent, parse_line_event
from src.mercy_desk import item_spec, ransom_item
from tests.test_spar_and_events import Base, foe

PICK = '{count: 1, Slot: 12b, components: {"minecraft:enchantments": {"minecraft:efficiency": 4, "minecraft:unbreaking": 3}, "minecraft:damage": 120}, id: "minecraft:diamond_pickaxe"}'
PICK_SPEC = 'minecraft:diamond_pickaxe[minecraft:enchantments={"minecraft:efficiency":4,"minecraft:unbreaking":3},minecraft:damage=120]'
SWORD = '{count: 1, Slot: 0b, id: "minecraft:iron_sword"}'


class TestWhatIsAsked(unittest.TestCase):
    def test_the_data_goes_into_the_command_unchanged(self) -> None:
        self.assertEqual(item_spec(PICK), PICK_SPEC)
        self.assertEqual(item_spec(SWORD), "minecraft:iron_sword")
        for data in ('"minecraft:custom_name": "Old Friend"', '"minecraft:lore": ["a"]', '"minecraft:custom_data": {a: 1b}',
                     '"minecraft:enchantments": {"minecraft:sharpness": 3}, "minecraft:item_name": "x"'):
            self.assertIsNone(item_spec(f'{{count: 1, Slot: 9b, components: {{{data}}}, id: "minecraft:diamond_axe"}}'), data)

    def ask(self, *items: str, held: int | None = 0) -> str:
        good = ransom_item("P01 has the following entity data: [" + ", ".join(items) + "]", held)
        return good[0] if good else ""

    def test_the_best_he_can_spare(self) -> None:
        gold = '{count: 30, Slot: 9b, id: "minecraft:gold_ingot"}'
        self.assertEqual(self.ask(SWORD, gold, PICK), PICK_SPEC)
        self.assertEqual(self.ask(SWORD, gold), "minecraft:gold_ingot")
        self.assertEqual(self.ask(SWORD), "", "his weapon stays")

    def test_protected_things_are_never_asked(self) -> None:
        for what, item in {
            "in his hand": PICK.replace("12b", "3b"),
            "named": PICK.replace('"minecraft:damage": 120', '"minecraft:damage": 120, "minecraft:custom_name": "Mine"'),
            "netherite": '{count: 1, Slot: 9b, id: "minecraft:netherite_axe"}',
            "elytra": '{count: 1, Slot: 9b, id: "minecraft:elytra"}',
            "a full box": '{count: 1, Slot: 9b, components: {"minecraft:container": [{slot: 0, item: {count: 9, id: "minecraft:diamond"}}]}, id: "minecraft:shulker_box"}',
        }.items():
            self.assertEqual(self.ask(item, held=3), "", what)
        best = '{count: 1, Slot: 1b, id: "minecraft:diamond_sword"}'
        self.assertEqual(self.ask(SWORD, best, held=4), "minecraft:iron_sword", "the best weapon stays, whatever he holds")
        self.assertEqual(self.ask(SWORD, PICK.replace("12b", "2b"), held=None), "", "unknown hand: nothing from the hotbar")

    def test_not_when_the_command_could_take_a_protected_one(self) -> None:
        named = '{count: 1, Slot: 20b, components: {"minecraft:custom_name": "Mine"}, id: "minecraft:diamond"}'
        self.assertEqual(self.ask(named, '{count: 5, Slot: 21b, id: "minecraft:diamond"}'), "")

    def test_the_lines_of_the_mod(self) -> None:
        start = "[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] "
        self.assertEqual(parse_line_event(start + "MERCY Garrett SPARES P01"), LogEvent("mercy", "P01", "Garrett|SPARES"))
        self.assertEqual(parse_line_event(start + "MERCY_BETRAYED Garrett BY P01"), LogEvent("mercy", "P01", "Garrett|MERCY_BETRAYED"))


class MercyCase(Base):
    """P01 with a real inventory and tags; `save` and `crash` do to them what the server's saving does."""

    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.d.online_players = {"P01"}
        self.items: list[str] = [SWORD]
        self.emeralds = 0
        self.tags: set[str] = set()
        self.rcon.replies.update({
            "data get entity P01 Inventory": lambda _c: "P01 has the following entity data: [" + ", ".join(self.items) + "]",
            "data get entity P01 SelectedItemSlot": "P01 has the following entity data: 0",
            "clear P01 ": self.clear, "give P01 ": self.give, "tag P01 ": self.tag,
        })
        # The ransom clock is started by hand
        self.waits = asyncio.Event()
        wait = patch("src.mercy_desk.asyncio.sleep", new=self.sleep)
        wait.start()
        self.addCleanup(wait.stop)
        self.save()

    async def sleep(self, sec: float) -> None:
        if sec >= 10:
            await self.waits.wait()

    def clear(self, cmd: str) -> str:
        item, count = re.fullmatch(r"clear P01 (\S+) (\d+)", cmd).groups()
        if item == "minecraft:emerald_block":
            return "No items were found on player P01"
        if item == "minecraft:emerald":
            if count == "0":
                return f"Found {self.emeralds} matching item(s) on player P01"
            took = min(int(count), self.emeralds)
            self.emeralds -= took
            return f"Removed {took} item(s) from player P01" if took else "No items were found on player P01"
        for it in self.items:
            if item_spec(it) == item:
                self.items.remove(it)
                return "Removed 1 item(s) from player P01"
        return "No items were found on player P01"

    def give(self, cmd: str) -> str:
        item, count = re.fullmatch(r"give P01 (\S+) (\d+)", cmd).groups()
        if item == "minecraft:emerald":
            self.emeralds += int(count)
        elif item == PICK_SPEC:
            self.items.append(PICK)
        return f"Gave {count} [{item}] to P01"

    def tag(self, cmd: str) -> str:
        _, _, what, *name = cmd.split()
        if what == "list":
            return f"P01 has {len(self.tags)} tags: {', '.join(self.tags)}" if self.tags else "P01 has no tags"
        (self.tags.add if what == "add" else self.tags.discard)(name[0])
        return "ok"

    def save(self) -> None:
        self.saved = copy.deepcopy((self.items, self.emeralds, self.tags, self.rcon.storage))

    def crash(self) -> None:
        """SIGKILL of the server: everything since the last save is gone, and he joins again."""
        self.items, self.emeralds, self.tags, self.rcon.storage = copy.deepcopy(self.saved)
        self.d._ransoms_checked.clear()

    def picks(self) -> int:
        return self.items.count(PICK)

    async def spared(self, npc: str = "garrett") -> None:
        self.d.active_roaming[npc] = foe(npc, stance="hostile")
        await self.d.handle_log_event(LogEvent("mercy", "P01", f"{npc.capitalize()}|SPARES"))

    async def say(self, text: str) -> None:
        await self.d._handle_chat("P01", text, bypass_cooldown=True)

    async def silence(self) -> None:
        timer = self.d._mercies["p01"].timer
        self.waits.set()
        await timer
        self.waits.clear()

    async def beat(self, npc: str = "garrett") -> None:
        self.d.active_roaming[npc] = foe(npc, stance="hostile")
        await self.d.handle_log_event(LogEvent("npc_killed", "P01", f"{npc.capitalize()}|FULL"))

    async def next_day(self) -> None:
        await self.mem._db.execute("UPDATE pvp_mercy SET spared_at = spared_at - 90000, never_until = never_until - 90000")
        self.d._rank("P01").peace_until = 0.0


class TestTalk(MercyCase):
    async def test_up_to_eight_emeralds(self) -> None:
        for has, asks in ((20, 8), (3, 3)):
            self.emeralds = has
            await self.spared()
            self.assertTrue(self.said("mercy_how", price=f"{asks} Emeralds"))
            await self.say("give")
            self.assertEqual(self.emeralds, has - asks)
            self.assertIn("humanai mercy leave P01", self.rcon.log)
            await self.next_day()

    async def test_refusing_means_fighting_on(self) -> None:
        self.emeralds = 5
        for word in ("no", "refuse", "@garrett never!", "không"):
            self.rcon.log.clear()
            await self.spared()
            await self.say(word)
            self.assertEqual(self.sent("humanai mercy"), ["humanai mercy fight P01"], word)
        self.assertEqual((self.emeralds, self.d._rank("P01").recent), (5, []), "the fight is not over yet")

    async def test_with_others_in_the_chat_a_bare_yes_or_no_is_not_for_the_npc(self) -> None:
        self.emeralds = 5
        await self.spared()
        self.d.online_players.add("P02")
        for word in ("ok", "no", "yes"):
            await self.say(word)
            self.assertTrue(self.d._mercies["p01"].asked, word)
        await self.say("give")
        self.assertEqual(self.emeralds, 0)

    async def test_dying_or_leaving_ends_the_talk_and_nothing_is_taken(self) -> None:
        for event in (LogEvent("death", "P01", "P01 tried to swim in lava"), LogEvent("leave", "P01", ""), LogEvent("npc_victory", "P01", "Garrett")):
            with self.subTest(event.kind):
                self.emeralds, self.d._rank("P01").recent = 5, []
                self.d.online_players.add("P01")
                await self.spared()
                timer = self.d._mercies["p01"].timer
                await self.d.handle_log_event(event)
                await asyncio.gather(timer, return_exceptions=True)
                self.assertTrue(timer.cancelled())
                await self.say("give")
                self.assertEqual(self.emeralds, 5)
                self.assertEqual(self.d._rank("P01").recent, [False], "one defeat, not two")
                self.assertIn("humanai mercy leave P01", self.rcon.log)
                self.d._mercies.clear()

    async def test_other_words_are_no_answer(self) -> None:
        self.emeralds = 5
        await self.spared()
        for word in ("@thorne yes", "wait a moment"):
            await self.say(word)
            self.assertTrue(self.d._mercies["p01"].asked, word)

    async def test_silence_takes_emeralds_but_no_item(self) -> None:
        self.emeralds, self.items = 5, [SWORD, PICK]
        await self.spared()
        await self.silence()
        self.assertEqual((self.emeralds, self.picks()), (0, 1))
        await self.next_day()
        await self.spared()
        self.assertTrue(self.said("mercy_how", price="your diamond pickaxe"))
        await self.silence()
        self.assertEqual(self.picks(), 1)
        self.assertEqual(self.sent("humanai mercy"), ["humanai mercy leave P01"] * 2)

    async def test_nothing_to_give(self) -> None:
        await self.spared()
        self.assertTrue(self.said("mercy_empty"))
        self.assertEqual(self.sent("humanai mercy"), ["humanai mercy leave P01"])

    async def test_give_with_empty_hands_is_a_refusal(self) -> None:
        self.items = [SWORD, PICK]
        await self.spared()
        self.items = [SWORD]
        await self.say("give")
        self.assertEqual(self.sent("humanai mercy"), ["humanai mercy fight P01"])
        self.assertFalse(self.tags)

    async def test_it_counts_as_a_defeat_with_the_quiet_time_of_one(self) -> None:
        await self.spared()
        self.assertEqual(self.d._rank("P01").recent, [False])
        self.assertGreater(self.d.post_death_grace_until["p01"], time.time() + 800)

    async def test_the_companions_of_the_npc_hold_as_well(self) -> None:
        self.emeralds = 5
        self.d.active_roaming["riven"] = foe("riven", stance="hostile", squad="s")
        self.d.active_roaming["garrett"] = foe("garrett", stance="hostile", squad="s")
        await self.d.handle_log_event(LogEvent("mercy", "P01", "Garrett|SPARES"))
        self.assertTrue(self.d._npc_shows_mercy("riven"))
        await self.say("give")
        self.d.active_roaming.clear()
        self.d._forget_mercies()
        self.assertFalse(self.d._mercies)


class TestPromise(MercyCase):
    async def promised(self, npc: str = "garrett", trial: str = "", power: float = 0.0) -> bool:
        self.rcon.log.clear()
        act = foe(npc, stance="hostile", trial=trial)
        act.power = power
        await self.d._promise_mercy(act, "P01")
        return bool(self.sent("humanai mercy arm"))

    async def test_whom_an_npc_spares(self) -> None:
        self.assertTrue(await self.promised())
        self.assertFalse(await self.promised("kaelen"), "a boss never does")
        self.assertFalse(await self.promised(trial="t"))
        self.assertFalse(await self.promised("rowan"))
        self.d._rank("P01").beaten = {"easy"}
        self.assertFalse(await self.promised(), "he has beaten such foes before")
        self.assertTrue(await self.promised("riven"))
        self.d._rank("P01").level = 1
        with patch.object(self.d, "player_power", new=AsyncMock(return_value=100.0)):
            self.assertFalse(await self.promised("riven", power=120.0))
            self.assertTrue(await self.promised("riven", power=160.0), "far weaker than his foe")
            self.assertFalse(await self.promised("riven"), "strength of the NPC unknown")

    async def test_once_a_day_by_each_npc(self) -> None:
        await self.spared()
        self.assertFalse(await self.promised())
        self.assertTrue(await self.promised("sylas"))
        await self.next_day()
        self.assertTrue(await self.promised())

    async def test_never_for_three_days_after_treachery(self) -> None:
        self.emeralds = 5
        await self.spared()
        await self.say("give")
        await self.d.handle_log_event(LogEvent("mercy", "P01", "Garrett|MERCY_BETRAYED"))
        self.assertTrue(self.said("mercy_betrayed"))
        await self.next_day()
        self.assertFalse(await self.promised())
        for _ in range(2):
            await self.next_day()
        self.assertTrue(await self.promised())


class TestNothingIsGainedByFaking(MercyCase):
    async def spoils(self) -> list[str]:
        self.rcon.log.clear()
        with patch("src.loot_and_combat.random.random", return_value=0.0):
            await self.beat()
        return [c for c in self.rcon.log if c.startswith(("give ", "xp ")) or "summon minecraft:" in c]

    async def test_killing_after_mercy_pays_nothing(self) -> None:
        """A fresh name is spared in every first fight; killing the NPC then must be worth nothing at all."""
        self.assertTrue(await self.spoils(), "an ordinary win pays")
        self.d.ranks.clear()
        for ending in ("MERCY_BETRAYED", "MERCY_REFUSED"):
            self.emeralds = 0
            await self.spared()
            await self.d.handle_log_event(LogEvent("mercy", "P01", f"Garrett|{ending}"))
            self.assertEqual(await self.spoils(), [], ending)
            self.assertTrue(self.said("spoils_spared", npc="garrett"))
        self.assertEqual((self.d.player_rank("P01"), self.d._rank("P01").progress), (0, 0.0))

    async def test_the_item_does_not_come_back_by_treachery(self) -> None:
        self.items = [SWORD, PICK]
        await self.spared()
        await self.say("give")
        await self.d.handle_log_event(LogEvent("mercy", "P01", "Garrett|MERCY_BETRAYED"))
        await self.beat()
        self.assertEqual(self.picks(), 0)

    async def test_standing_still_only_brings_defeats(self) -> None:
        for npc in ("garrett", "sylas"):
            await self.spared(npc)
        r = self.d._rank("P01")
        self.assertEqual((r.recent, r.level, r.progress), ([False, False], 0, 0.0))
        self.assertEqual((await self.d._is_player_protected_from_pvp_spawn("P01", time.time() + 1000)), (True, "peace"))


class TestItemIsSafe(MercyCase):
    async def give_pick(self) -> None:
        self.items = [SWORD, PICK]
        self.save()
        await self.spared()
        await self.say("give")
        self.assertEqual(self.picks(), 0)

    async def beat_him_later(self) -> None:
        await self.next_day()
        await self.beat()

    async def test_it_comes_back_with_all_its_data(self) -> None:
        await self.give_pick()
        await self.beat_him_later()
        self.assertEqual(self.picks(), 1)
        self.assertFalse(self.tags)
        await self.beat_him_later()
        self.assertEqual(self.picks(), 1, "once")

    async def test_another_npc_does_not_have_it(self) -> None:
        await self.give_pick()
        await self.next_day()
        await self.beat("riven")
        self.assertEqual(self.picks(), 0)

    async def test_server_killed_before_the_loss_was_saved(self) -> None:
        await self.give_pick()
        self.crash()
        await self.d._tick_ransoms()
        self.assertEqual(self.picks(), 1, "he still has it")
        await self.beat_him_later()
        self.assertEqual(self.picks(), 1, "and gets no second one")

    async def test_server_killed_after_the_loss_was_saved(self) -> None:
        await self.give_pick()
        self.save()
        self.crash()
        await self.d._tick_ransoms()
        await self.beat_him_later()
        self.assertEqual(self.picks(), 1)

    async def test_server_killed_after_the_return(self) -> None:
        for saved in (False, True):
            with self.subTest(saved=saved):
                await self.give_pick()
                self.save()
                await self.beat_him_later()
                if saved:
                    self.save()
                self.crash()
                for _ in range(2):
                    self.d._ransoms_checked.clear()
                    await self.d._tick_ransoms()
                self.assertEqual(self.picks(), 1)

    async def test_director_killed_between_taking_and_writing_it_down(self) -> None:
        from src.purchase_ledger import settle_purchases

        self.items = [SWORD, PICK]
        await self.spared()

        async def killed(*_a: object, **_k: object) -> None:
            raise SystemExit

        with patch("src.mercy_desk.transfer_purchase", new=killed), patch("src.purchase_ledger.Purchase.finish", new=killed):
            with self.assertRaises(SystemExit):
                await self.say("give")
        self.assertEqual(self.picks(), 0)
        await settle_purchases(self.d)
        await self.d._deliver_owed_items("P01")
        self.assertEqual(self.picks(), 1, "with its enchantments")

    async def test_given_back_while_he_was_away(self) -> None:
        await self.give_pick()
        self.rcon.replies["tag P01 "] = "No entity was found"
        await self.beat_him_later()
        self.assertEqual(self.picks(), 0)
        self.rcon.replies["tag P01 "] = self.tag
        await self.d._tick_ransoms()
        self.assertEqual(self.picks(), 1)


if __name__ == "__main__":
    unittest.main()
