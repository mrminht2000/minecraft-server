"""What NPCs know and say: one lore file grounds the language model's prompt and answers for it when it is away."""

from __future__ import annotations

import re
import tempfile
import time
import unittest
from pathlib import Path

from src.fallback_engine import FallbackContext, asks_buyer, fallback_decide, who_sells
from src.lore import chat_topic, is_question_like
from src.worker_chat import detect_worker_chat_intent, is_refusal, parse_companion_order, spell_out
from src.world_director import ActiveRoamingNpc, WorldDirector
from tests.fakes import make_director
from tests.test_worker_desk import WorkerCase

VIETNAMESE = re.compile("[ăâđêôơưàáảãạèéẻẽẹìíỉĩịòóỏõọùúủũụỳýỷỹỵ]", re.IGNORECASE)


class TestWords(unittest.TestCase):
    def test_small_talk_topics(self) -> None:
        for text, topic in (
            ("chào cô", "greet"), ("hey there", "greet"), ("cảm ơn nha", "thanks"), ("ty", "thanks"), ("kể chuyện cười đi", "joke"),
            ("trời mưa rồi", "weather"), ("đói không", "food"), ("mày xấu quá", "insult"), ("good job", "praise"),
            ("where are you from?", "past"), ("ông làm thợ mỏ lâu chưa", "past"), ("bạn làm được gì", "job"), ("who r u", "job"),
            ("what happens if you die?", "struck"), ("let me pass please", "passage"), ("bán gì vậy", "wares"),
        ):
            self.assertEqual(chat_topic(text), topic, text)
        for text in ("dig north 100 blocks", "bán lúa mì", "xếp hai đội ra hai bên", "status"):
            self.assertEqual(chat_topic(text), "", text)

    def test_chat_spelling(self) -> None:
        self.assertEqual(spell_out("bạn làm dc gì ko"), "bạn làm được gì không")
        self.assertEqual(spell_out("ban lam dc gi ko"), "ban lam duoc gi khong")  # no accents where the player types none
        self.assertEqual(spell_out("@ko look at the kiosk"), "@ko look at the kiosk")

    def test_worker_words(self) -> None:
        for text, intent in (
            ("đào 100 block hết bao nhiêu", "ask_price"), ("giá sao vậy", "ask_price"), ("đào luôn quặng nhé", "mine_ores_on"),
            ("vứt đá cuội đi", "discard_cobble_on"), ("nghỉ tay chút đi", "pause"), ("làm lại đi", "resume"),
            ("vẽ bản đồ quanh đây", "map_fill"), ("sao dừng rồi", "status"), ("thu hoạch được bao nhiêu rồi", "status"),
            ("vẽ bản đồ tới làng", "explorer_map"),
        ):
            self.assertEqual(detect_worker_chat_intent(text), intent, text)
        for text in ("thôi khỏi", "thôi không cần đâu", "không mua nữa"):
            self.assertTrue(is_refusal(text), text)
        self.assertFalse(is_refusal("không cần đào nữa"))
        self.assertEqual(parse_companion_order("nghỉ việc đi"), "dismiss")
        for text in ("mình về nhà đi", "let's go home", "let us go home now", "thôi nghỉ được rồi, đánh tiếp nào"):
            self.assertNotEqual(parse_companion_order(text), "dismiss", text)
        for text in ("mở hạng nào", "độ sâu nào", "đào quặng gì", "sao thế"):
            self.assertTrue(is_question_like(text), text)
        for text in ("đi nào", "loại nào cũng được", "có gì báo tôi", "đừng đào quặng nào"):
            self.assertFalse(is_question_like(text), text)


class TestLore(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.d, self.mem, _, _ = await make_director(Path(self._tmp.name))

    async def asyncTearDown(self) -> None:
        await self.mem.close()
        self._tmp.cleanup()

    def test_everybody_has_a_voice_and_every_line_fits_and_is_english(self) -> None:
        d: WorldDirector = self.d
        everybody = {"god_aetherion", *d.roaming_cfgs, *d.role_cfgs, *d.worker_catalog.characters}
        self.assertEqual(everybody - set(d.lore.npcs), set())
        for npc_id, me in d.lore.npcs.items():
            for text in (d.lore.prompt_block(npc_id), *me.values()):
                self.assertIsNone(VIETNAMESE.search(text), text)
                self.assertNotIn("{", d.lore._say(text))
            for topic in ("job", "past", "joke", "thanks", "feeling", "food", "weather", "insult", "praise", "opinion", "bye", "greet"):
                self.assertIn(topic, {*me, *d.lore.voices[me["voice"]]})
            self.assertLessEqual(max(len(d.lore._say(v)) for v in me.values()), 280, npc_id)  # npc_say cuts there

        for me in d.lore.remarks.values():
            self.assertEqual({k: len(v) >= 3 for k, v in me.items()}, {"won": True, "dusk": True})

    def test_numbers_come_from_the_configuration(self) -> None:
        block = self.d.lore.prompt_block("dorin")
        self.assertIn("within 64 blocks", block)
        self.assertIn("Cedric sells one for 10 Emeralds", block)
        self.assertIn(f"{self.d.worker_catalog.get_price('dorin', 'caving_emeralds', 6)} Emeralds for 20 minutes", block)
        self.assertIn("Orin pays 12 Emeralds for me", self.d.lore.struck("kaelen"))

    def test_no_outlaw_asks_for_a_toll_it_cannot_take(self) -> None:
        for npc_id, cfg in self.d.roaming_cfgs.items():
            if not cfg.get("toll_item"):
                said = " ".join([*(cfg.get("encounter_line") or []), cfg["fallback_speech"]])
                self.assertIsNone(re.search(r"\b(?:coin|toll|tribute|pay|emeralds)\b", said, re.IGNORECASE), f"{npc_id}: {said}")

    async def test_a_real_answer_beats_the_standing_line_but_never_an_order(self) -> None:
        def ask(npc: str, text: str, line: str = "KNOWN") -> str:
            return fallback_decide(FallbackContext(npc_id=npc, player="P01", message=text, lore_line=line), "Standing line.").speech

        self.assertEqual(ask("riven", "hello"), "KNOWN")
        self.assertEqual(ask("riven", "hello", ""), "Step out of my woods, P01, before my steel drinks crimson. One more step and we fight.")
        for npc, order in (("riven", "fight me"), ("garrett", "i'll pay"), ("barnaby", "buy a saddle"), ("sera", "follow me"), ("god_aetherion", "heal me")):
            self.assertNotEqual(ask(npc, order), "KNOWN", npc)

    async def test_words_to_another_player_are_not_for_the_npc_in_sight(self) -> None:
        self.d.online_players = {"P01", "Steve"}
        for text in ("Steve ơi đi đào không", "Steve, wait for me", "lát vào lại nha Steve", "hey Steve come here"):
            self.assertTrue(self.d._speaks_to_a_player("P01", text), text)
        for text in ("where is Steve?", "Steve ở đâu", "take me to Steve", "do you know Steve", "hello"):
            self.assertFalse(self.d._speaks_to_a_player("P01", text), text)

    async def test_the_prompt_knows_the_npc_the_realm_and_the_companions_contract(self) -> None:
        now = time.time()
        act = ActiveRoamingNpc("sera", "Sera", "Sera the Shieldmaiden", "mc1_sera", "minecraft:overworld", 3, False, "follow", now, now, 0, 70, 0)
        act.is_companion, act.owner_player, act.companion_expires_at, act.companion_unit_cost = True, "P01", now + 600, 16
        self.d.active_roaming["sera"] = act
        await self.d._talk_to_roaming_npc("P01", act, "tell me about the war")
        call = self.d.brain.calls[-1]
        self.assertIn("I am Sera, your shield", call["system_prompt"])
        self.assertIn("Orin is the smith who pays bounties", call["system_prompt"])
        self.assertIn("16 for each 20 minutes; level 1 of 5", call["user_context"])

    async def test_only_clear_words_or_a_yes_cost_the_paid_time(self) -> None:
        self.d.online_players = {"P01"}
        self.d.brain.decision = lambda **k: k["fallback_fn"]()
        for text, answer, stays in (
            ("go home", None, True), ("tối rồi, về nhà đi", "no", True), ("bye", "yes", False), ("về đi", "yes", False),
            ("dismiss", None, False), ("nghỉ việc đi", None, False), ("mình về nhà đi", "yes", True), ("đi theo tôi", "yes", True),
        ):
            now = time.time()
            act = ActiveRoamingNpc("sera", "Sera", "Sera the Shieldmaiden", "mc1_sera", "minecraft:overworld", 3, False, "follow", now, now, 0.5, 70, 0.5)
            act.is_companion, act.owner_player, act.companion_expires_at, act.companion_unit_cost = True, "P01", now + 600, 16
            self.d.active_roaming["sera"] = act
            await self.d._handle_chat("P01", f"@sera {text}")
            if answer:
                self.assertIn("sera", self.d.active_roaming, f"{text}: asked first")
                await self.d._handle_chat("P01", f"@sera {answer}")
            self.assertEqual("sera" in self.d.active_roaming, stays, f"{text} / {answer}")
            self.d._pending_hire_offers.clear()


class TestUnaskedWords(WorkerCase):
    async def asyncSetUp(self) -> None:
        await super().asyncSetUp()
        self.now = time.time() + 1000.0
        self.fighting, self.quiet = False, False
        self.server.replies["humanai activity "] = lambda _c: f"ACTIVITY state=ACTIVE in_combat={str(self.fighting).lower()} hostile_near=false"
        self.server.replies["execute if entity @a[name=P01,tag=!mc1_quiet]"] = lambda _c: "Test failed" if self.quiet else "Test passed"

    async def tick(self, dist: float, after: float = 3.0, state: str = "ACTIVE") -> str:
        """One round of the director loop with P01 this far from everybody; returns what was said."""
        self.now += after
        self.d.player_positions = {"P01": (0.0, 64.0, 0.0, "minecraft:overworld")}
        self.d._snapshot_bot_positions = {i["mc_name"].lower(): (dist, 64.0, 0.0, "minecraft:overworld") for i in self.d._active_workers.values()}
        self.d._snapshot_activity = {"p01": {"state": state}}
        before = len(self.server.log)
        await self.d._tick_idle_words(self.now)
        return "\n".join(c for c in self.server.log[before:] if "tellraw" in c)

    async def working(self, wtype: str = "dorin") -> dict[str, object]:
        """A worker that lacks nothing, and an owner who has seen 100 units of its work."""
        await self.hire(wtype)
        c = self.equip(wtype)
        c.update(units=100, funds=20)
        c["has"].add("plan")
        await self.mem.set_kv(f"worker_seen:{c['id']}", [100, 0])
        return c

    async def test_a_returning_owner_hears_the_true_count_once(self) -> None:
        c = await self.working()
        self.assertEqual(await self.tick(5), "", "just hired beside him: no greeting")
        self.assertEqual(await self.tick(80), "")
        c["units"] = 164
        said = await self.tick(5, after=400)
        self.assertIn("64 blocks cleared since you last came", said)
        self.assertIn("@a[name=P01,tag=!mc1_quiet]", said)
        quiet_ticks = len(self.server.log)
        self.assertEqual(await self.tick(5), "")
        await self.tick(80)
        self.assertEqual(await self.tick(5, after=60), "", "five minutes between two words")
        self.assertEqual(len(self.server.log), quiet_ticks, "nobody to greet, nothing asked of the server")
        await self.tick(80)
        self.assertRegex(await self.tick(5, after=400), "Hmph|Aye")  # nothing new: a plain greeting

    async def test_what_he_lacks_comes_first_and_one_worker_speaks_for_all(self) -> None:
        (await self.working("tomas"))["units"] = 150
        c = await self.working()
        c.update(units=150, paused="true", reason="output_full")
        self.d._active_workers = {k: self.d._active_workers[k] for k in ("dorin", "tomas")}
        await self.tick(80)
        self.assertIn("the output chest is full", await self.tick(5, after=400))
        self.assertEqual(await self.tick(5, after=30), "")

    async def test_silent_in_a_fight_for_the_afk_the_quiet_and_right_after_his_own_words(self) -> None:
        await self.working()
        await self.tick(80)
        self.fighting = True
        self.assertEqual(await self.tick(5, after=400), "")
        self.fighting = False
        self.quiet = True
        self.assertEqual(await self.tick(5, after=20), "")
        self.quiet = False
        self.assertEqual(await self.tick(5, after=20, state="MANUAL_AFK"), "")
        self.assertNotEqual(await self.tick(5, after=20), "", "the greeting was only put off")
        await self.tick(80)
        self.d._idle_words.note("dorin", "P01", self.now + 390)  # as every line of his does, a stop reason or a chest question
        self.assertEqual(await self.tick(5, after=400), "")
        self.assertFalse(self.d._idle_words.ready("dorin", "P01", self.now))

    async def test_every_line_of_a_worker_starts_the_pause(self) -> None:
        await self.working()
        self.d._idle_words._last_sent.clear()
        await self.d._tell_stop("P01", "dorin", "output_full")
        self.assertFalse(self.d._idle_words.ready("dorin", "P01", time.time()))

    async def test_a_companion_speaks_after_the_fight_not_in_it(self) -> None:
        act = ActiveRoamingNpc("sera", "Sera", "Sera the Shieldmaiden", "mc1_sera", "minecraft:overworld", 3, False, "follow", 0, 0, 4, 64, 0)
        act.is_companion, act.owner_player = True, "P01"
        self.d.active_roaming["sera"] = act
        self.assertEqual(await self.tick(5), "")
        self.d._companion_moment["p01"] = ("won", self.now + 90)
        self.fighting = True
        self.assertEqual(await self.tick(5), "")
        self.fighting = False
        said = await self.tick(5, after=20)
        self.assertTrue(any(line.split(",")[0] in said for line in self.d.lore.remarks["sera"]["won"]), said)
        self.d._companion_moment["p01"] = ("dusk", self.now + 90)
        self.assertEqual(await self.tick(5, after=60), "", "the same pause for companions")


class TestWorkersTalk(WorkerCase):
    async def test_questions_about_him_are_answered_and_change_nothing(self) -> None:
        await self.hire("dorin")
        self.equip("dorin")
        for text, answer in (
            ("@dorin đào tới đâu rồi", "blocks dug"), ("@dorin đào kim cương ở độ sâu nào", "y -59"),
            ("@dorin 1 emerald đào được mấy block", "128 blocks per Emerald"), ("@dorin what can you do?", "I dig tunnels"), ("@dorin do you work when I'm offline?", "as long as their pay lasts"),
            ("@dorin tell me a joke", None), ("@dorin who is Mira?", "sorts storehouses"),
        ):
            self.brain.decision = None
            calls = len(self.brain.calls)
            shown = await self.say(text)
            if len(self.brain.calls) > calls:  # talk goes to the model; this is what is said without it
                shown = self.brain.calls[-1]["fallback_speech"]
            self.assertIn(answer or "", shown, text)
            self.assertNotIn("I do not quite follow you", shown, text)
            self.assertNotIn("Say 'yes' and I dig", shown, text)
        prompt = self.brain.calls[-1]
        self.assertIn("Two hundred years under stone", prompt["system_prompt"])
        self.assertIn("Live Scene:", prompt["user_context"])

    async def test_asking_how_to_add_a_field_adds_none(self) -> None:
        await self.hire("tomas")
        self.equip("tomas")
        for text in ("@tomas muốn thêm ruộng thì làm sao", "@tomas how do i add a second field?"):
            self.assertIn("Mark two corners with the Surveyor's Wand", await self.say(text))
        self.assertFalse(self.server.ran("humanai tomas addfield tomas-p01 -"))

    async def test_a_question_to_a_merchant_about_god_does_not_summon_him(self) -> None:
        await self.say("@aldric who is Aetherion?")
        self.assertFalse(self.d.god_active)

    async def test_who_sells_it_comes_from_the_real_trades(self) -> None:
        self.d.active_roles.pop("barnaby")
        for text, seller, ware in (
            ("ai bán sách phép?", "Eldrin", "Unbreaking III Tome (14 Emeralds)"), ("who sells enchanted books?", "Eldrin", "Efficiency IV Tome"),
            ("mua yên ngựa ở đâu", "Barnaby", "Saddle (6 Emeralds)"), ("where can I buy a bell?", "Cedric", "10 Emeralds"),
            ("ai bán totem", "Barnaby", "Totem of Undying (52 Emeralds). Only on rare days"),
        ):
            for npc in ("god_aetherion", "aldric", "dorin", "garrett"):
                facts, line = await self.d._known_line(npc, "P01", text)
                self.assertIn(f"{seller} sells: ", line, f"{npc}: {text}")
                self.assertIn(ware, line)
                self.assertIn(line, facts)
                self.assertEqual(fallback_decide(FallbackContext(npc_id=npc, player="P01", message=text, lore_line=line), "x").speech, line)
        self.assertIn("invite Barnaby", line)
        self.assertIn("Xylar trades only in the End", self.d._who_sells_line("orin", "P01", "ai bán cánh elytra"))
        for text in ("mua yên ngựa", "bán lúa mì đi", "where can I sell iron?", "who are you?"):
            self.assertEqual(who_sells(text), {}, text)
        await self.hire("odette")
        self.equip("odette")
        await self.say("@odette ai bán sách")  # a question, no leave to sell books
        self.assertFalse(self.server.ran("humanai odette allow"))

    async def test_god_carries_the_letter_too(self) -> None:
        for npc in ("orin", "barnaby"):
            self.d.active_roles.pop(npc)
        self.assertIn("A letter to Orin", await self.say("@god mời orin tới đây"))
        self.assertIn("A letter to Barnaby", await self.say("@god gọi Barnaby giúp tôi"))
        self.assertIn("flies to Barnaby", await self.say("@god yes"))
        self.assertFalse(self.d.god_active)

    async def test_the_weather_is_the_real_one_and_the_lost_find_home(self) -> None:
        asked = 'execute if predicate {"type":"minecraft:weather_check","raining":true}'
        for reply, sky in (("Test passed", "Rain falls"), ("Test failed", "The sky is clear."), ("Failed to parse", "")):
            self.server.replies[asked] = reply
            self.d._sit_cache.clear()
            for npc in ("god_aetherion", "garrett", "mira"):
                line = (await self.d._known_line(npc, "P01", "trời hôm nay thế nào"))[1]
                self.assertTrue(line.startswith(sky) and len(line) > 30, line)
        for text in ("how is the weather?", "trời hôm nay thế nào", "is it raining?"):
            self.assertEqual(fallback_decide(FallbackContext(npc_id="god_aetherion", player="P01", message=text, lore_line="SKY"), "").speech, "SKY")
        self.assertEqual(fallback_decide(FallbackContext(npc_id="god_aetherion", player="P01", message="clear the storm", lore_line="SKY"), "").tool, "set_weather_clear")
        for text in ("how do I get home?", "tôi bị lạc rồi"):
            self.assertIn("recall me", (await self.d._known_line("god_aetherion", "P01", text))[1])

    async def test_whoever_has_goods_is_sent_to_odette(self) -> None:
        for text in ("where can I sell iron?", "bán sắt ở đâu", "ai mua lúa mì vậy"):
            for npc in ("god_aetherion", "orin", "dorin"):
                self.assertIn("Odette sells your goods", (await self.d._known_line(npc, "P01", text))[1], text)
            self.assertEqual(fallback_decide(FallbackContext(npc_id="orin", player="P01", message=text, lore_line="KNOWN"), "").speech, "KNOWN")
        self.assertFalse(asks_buyer("chuông bán ở đâu"))
        self.assertTrue(who_sells("chuông bán ở đâu"))

    async def test_god_comes_closer_when_told_to(self) -> None:
        await self.say("@god hello")
        for text in ("@god lại đây", "@god come here"):
            self.server.log.clear()
            await self.say(text)
            self.assertTrue(any(" run tp Aetherion " in c for c in self.server.log), text)
        self.server.log.clear()
        await self.say("@god ở lại đây")
        self.assertFalse(any(" run tp Aetherion " in c for c in self.server.log))
        here = fallback_decide(FallbackContext(npc_id="god_aetherion", player="P01", message="@god come here", live_world={}), "")
        away = fallback_decide(FallbackContext(npc_id="god_aetherion", player="P01", message="@god lại đây", live_world={"god_physical": False}), "")
        self.assertIn("I am here", here.speech)
        self.assertIn("another soul", away.speech)

    async def test_help_shows_the_guide(self) -> None:
        self.assertIn("Valoria Quick Guide", await self.say("!help"))

    async def test_orders_with_idle_words_in_them_are_carried_out(self) -> None:
        for wtype in ("dorin", "tomas", "odette", "mira"):
            await self.hire(wtype)
            self.equip(wtype)
            for text, op in (
                ("stop your work", "pause"), ("pause your work", "pause"), ("tạm dừng công việc của bạn", "pause"), ("dừng lại nào", "pause"),
                ("continue your work", "resume"), ("go back to your work, resume", "resume"), ("tiếp tục đi nào", "resume"),
            ):
                self.server.log.clear()
                await self.say(f"@{wtype} {text}")
                self.assertTrue(self.server.ran(f"humanai worker {op} {wtype}-p01"), f"{wtype}: {text}")
            self.assertIn("End our contract?", await self.say(f"@{wtype} thanks for your work, end our contract"))
            await self.say(f"@{wtype} no")
        for text, on in (("đào quặng đi nào", "true"), ("đào quặng luôn, gặp quặng nào cũng lấy", "true"), ("đừng đào quặng nào nữa", "false"),
                         ("mine ores, my trade is slow", "true")):
            self.server.log.clear()
            await self.say(f"@dorin {text}")
            self.assertTrue(self.server.ran(f"humanai dorin mineores dorin-p01 {on}"), text)
        for text in ("dig north 50 blocks and do your job", "đào hầm hướng bắc 50 block, có gì báo tôi", "đào xuống y 11, cần gì thì nói"):
            self.assertIn("Say 'yes' and I dig", await self.say(f"@dorin {text}"), text)
            await self.say("@dorin no")
        for item, text in (("wheat", "bán lúa mì đi nào"), ("iron_ingot", "bán sắt cho dân làng nào cũng được")):
            await self.say(f"@odette {text}")
            self.assertTrue(self.server.ran(f'humanai odette allow odette-p01 "minecraft:{item}"'), text)

    def test_you_are_no_ware(self) -> None:
        for text in ("bạn đang ở đâu", "ban dang o dau", "bạn có biết làng ở đâu không", "ban co biet nha toi o dau khong", "bản đồ kho báu ở đâu",
                     "bàn chế tạo để ở đâu", "who wants to fight?", "bạn cất sắt ở đâu", "cho bạn sắt này", "trời mưa ở đâu có sắt"):
            self.assertFalse(asks_buyer(text), text)
            self.assertEqual(who_sells(text), {}, text)
        for text in ("bán sắt ở đâu", "ban sat o dau", "ai mua lúa mì", "who wants my wheat?", "bán cho ai bây giờ"):
            self.assertTrue(asks_buyer(text), text)

    async def test_asking_who_sells_it_buys_nothing(self) -> None:
        for tool, text in (("execute_trade", "@orin ai bán sắt"), ("execute_trade", "@orin who sells iron")):
            shown = await self.say(text, tool=tool, trade_id="iron_pack")
            self.assertIn("Say 'yes'", shown)
            self.assertFalse(self.server.ran("clear P01 minecraft:emerald 4"))
            await self.say("@orin no")

    async def test_strangers_learn_the_price_and_where_to_go(self) -> None:
        self.d.active_roles.pop("orin")
        self.assertIn("128 blocks per Emerald", await self.say("@dorin how much?"))
        self.assertIn("invite Orin", await self.say("@dorin hello"))

    async def test_a_wish_for_help_brings_an_offer_and_a_question_about_fighters_none(self) -> None:
        self.assertIn("Shall I send for her?", await self.say("@barnaby có ai xếp kho không"))
        for question in ("what is the difference between Sera and Finn?", "Sera khác Finn chỗ nào"):
            shown = await self.say(f"@thorne {question}", tool="hire_companion")
            self.assertIn("Finn shoots", shown)
            self.assertEqual(self.d._pending_hire_offers, {})
