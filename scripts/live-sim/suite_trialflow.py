"""Ascension Trials end to end: place check, waves, late foe, rest, defeat and going on, restart in the middle, a second fighter,
announced boss moves. Foes are struck down by command in the player's name; how hard they are is measured elsewhere."""

import re
import time

from duel import FLOOR as F
from perf import box, sh


def heard(p, since: float, words: str) -> str:
    return next((m for m in p.heard_since(since) if re.search(words, m)), "")


def hit(sim, foe: str, by: str, amount: float) -> None:
    sim.rcon(f"damage {foe} {amount} minecraft:player_attack by {by}")


def kill(sim, foe: str, by: str) -> bool:
    for _ in range(40):
        if not sim.pos(foe):
            return True
        hit(sim, foe, by, 60)
        time.sleep(0.6)
    return False


def comes(sim, foe: str, timeout: float = 30) -> bool:
    return bool(sim.wait(lambda: sim.pos(foe), timeout, 0.5))


def says(sim, p, text: str, words: str, timeout: float = 25) -> str:
    t = time.time()
    p.say(text)
    return sim.wait(lambda: heard(p, t, words), timeout) or " / ".join(p.heard_since(t)[-4:])


def place(sim, p, x: int, z: int) -> None:
    sim.rcon(f"tp {p.name} {x}.5 {F} {z}.5")
    time.sleep(2.5)


def holes(sim, x: int, z: int) -> str:
    """Blocks missing from the ground or added above it within 28 blocks."""
    a = sim.rcon(f"fill {x - 28} {F - 1} {z - 28} {x + 28} {F - 1} {z + 28} minecraft:grass_block replace #minecraft:air")
    b = sim.rcon(f"fill {x - 28} {F} {z - 28} {x + 28} {F + 6} {z + 28} minecraft:air replace #minecraft:planks")
    c = sim.rcon(f"fill {x - 28} {F} {z - 28} {x + 28} {F + 6} {z + 28} minecraft:air replace minecraft:cobweb")
    return " | ".join((a, b, c))


def run(sim) -> None:
    for rule in ("spawn_mobs false", "advance_time false", "advance_weather false", "keep_inventory true", "immediate_respawn true"):
        sim.rcon(f"gamerule {rule}")
    sim.rcon("time set 6000")
    for x in (0, 300, 600, 900, 1200):
        sim.rcon(f"forceload add {x - 40} -40 {x + 40} 40")
    p = sim.player("SimAnna", 0.5, F, 0.5)
    p.rot = [0.0, 0.0]
    time.sleep(3)
    sim.rcon("setworldspawn 0 62 0")
    safe = lambda name="SimAnna": sim.rcon(f"effect give {name} minecraft:resistance infinite 4 true")  # noqa: E731
    safe()
    for part in (ground, one, two, three, four, five, vexia):
        sim.case(part, p)
        for bot in ("Kaelen", "Vanguard", "Duskshot", "Acolyte", "Ignis", "Valkyr", "Malrec"):
            if sim.pos(bot):
                sim.check(f"left-over {bot} after {part.__name__}", False)
                sim.rcon(f"player {bot} kill")
        safe()
        time.sleep(2)


def ground(sim, p) -> None:
    place(sim, p, 300, 0)
    sim.rcon(f"fill 306 {F - 1} 0 308 {F - 1} 2 minecraft:lava")
    sim.check("lava", "lava beside" in (got := says(sim, p, "!trial 1", "lava beside")), got)
    sim.rcon(f"fill 306 {F - 1} 0 308 {F - 1} 2 minecraft:grass_block")
    sim.rcon(f"fill 306 {F - 21} -12 312 {F - 1} 12 minecraft:air")
    sim.check("cliff", "deep fall" in (got := says(sim, p, "@god open the trial here", "deep fall")), got)
    place(sim, p, 600, 0)
    sim.rcon(f"fill 595 {F} -5 605 {F + 4} 5 minecraft:stone hollow")
    sim.check("narrow", "Too narrow" in (got := says(sim, p, "!trial 1", "Too narrow")), got)
    sim.rcon(f"fill 595 {F} -5 605 {F + 4} 5 minecraft:air")
    sim.rcon(f"fill 615 {F} -5 619 {F + 4} 5 minecraft:oak_planks hollow")
    sim.rcon(f"setblock 617 {F} 0 minecraft:red_bed[part=foot,facing=north]")
    sim.rcon(f"setblock 617 {F} -1 minecraft:red_bed[part=head,facing=north]")
    sim.check("house", "home stands close" in (got := says(sim, p, "@god mở trial ở đây", "home stands")), got)
    sim.check("arena-raw", None, sim.rcon(f"execute in minecraft:overworld run humanai arena 600 {F} 0 12"))
    sim.check("anyway", "Kaelen" in (got := says(sim, p, "!trial 1 anyway", "Trial I: ")), got)
    sim.check("anyway-comes", comes(sim, "Kaelen"))
    t = time.time()
    place(sim, p, 900, 0)       # walks out of the field
    sim.check("left", bool(sim.wait(lambda: heard(p, t, "left the trial ground"), 40)), p.heard_since(t)[-3:])
    sim.check("left-foe-gone", bool(sim.wait(lambda: not sim.pos("Kaelen"), 10)))


def one(sim, p) -> None:
    place(sim, p, 0, 0)
    got = says(sim, p, "@god open the trial here", "goes on at wave 1 of 1")
    sim.check("one-resumed", "goes on" in got, got)
    if not comes(sim, "Kaelen"):
        sim.check("one-comes", False)
        return
    time.sleep(6)
    t = time.time()
    full = sim.num("Kaelen", "Health") or 24
    for _ in range(40):         # to half of his health: he calls one wraith
        if (sim.num("Kaelen", "Health") or 0) < full * 0.5:
            break
        hit(sim, "Kaelen", "SimAnna", 6)
        time.sleep(0.6)
    sim.wait(lambda: sim.count("@e[tag=mc1_kaelen_minion]"), 25)
    time.sleep(3)
    sim.check("one-wraith", sim.count("@e[tag=mc1_kaelen_minion]") == 1, sim.count("@e[tag=mc1_kaelen_minion]"))
    sim.check("one-warned", bool(heard(p, t, "calls a wraith")), [m for m in p.heard_since(t)][-6:])
    sim.check("one-dead", kill(sim, "Kaelen", "SimAnna"))
    sim.check("one-won", bool(sim.wait(lambda: heard(p, t, "conquered the Ascension Trial"), 20)), p.heard_since(t)[-5:])
    sim.check("one-prize", "Found 1" in sim.rcon("clear SimAnna minecraft:spire_armor_trim_smithing_template 0"),
              sim.rcon("clear SimAnna minecraft:spire_armor_trim_smithing_template 0"))
    sim.check("one-wraith-gone", bool(sim.wait(lambda: not sim.count("@e[tag=mc1_minion]"), 8)))
    sim.check("one-ground-whole", "Successfully" not in (h := holes(sim, 0, 0)), h)
    got = says(sim, p, "!trial 1", "rests for")
    sim.check("one-again-unpaid", "No prize, no spoils" in got, got)
    if comes(sim, "Kaelen"):
        time.sleep(4)
        for old in ("clear SimAnna minecraft:golden_apple", "clear SimAnna minecraft:spire_armor_trim_smithing_template",
                    "kill @e[type=item]", "kill @e[type=experience_orb]"):       # what the first win left
            sim.rcon(old)
        time.sleep(1)

        def owns() -> dict:
            return {"bag": re.findall(r'id: "minecraft:(\w+)"', sim.rcon("data get entity SimAnna Inventory")), "on the ground": sim.count("@e[type=item]"),
                    "orbs": sim.count("@e[type=experience_orb]"), "xp": sim.rcon("experience query SimAnna points") + sim.rcon("experience query SimAnna levels")}
        t, before = time.time(), owns()
        kill(sim, "Kaelen", "SimAnna")
        sim.check("one-again-won", bool(sim.wait(lambda: heard(p, t, "beat Trial I again"), 20)), p.heard_since(t)[-5:])
        time.sleep(2)
        sim.check("one-again-nothing", owns() == before, [before, owns()])


def two(sim, p) -> None:
    got = says(sim, p, "!trial", "Trial II")
    sim.check("two-asks-which-way", "In waves, one on one" in got, got)
    got = says(sim, p, "1v1", "Prize")
    sim.check("two-duel-told", "Vanguard, then Duskshot" in got, got)
    comes(sim, "Vanguard")
    time.sleep(3)
    full = sim.num("Vanguard", "Health") or 24
    for _ in range(30):
        if (sim.num("Vanguard", "Health") or 0) < full * 0.45:
            break
        hit(sim, "Vanguard", "SimAnna", 4)
        time.sleep(0.6)
    time.sleep(7)
    sim.check("two-duel-nobody-joins", not sim.pos("Duskshot") and bool(sim.pos("Vanguard")), sim.num("Vanguard", "Health"))
    t = time.time()
    place(sim, p, 300, 0)
    sim.check("two-duel-waits", bool(sim.wait(lambda: heard(p, t, "waits at foe 1 of 2"), 40)), p.heard_since(t)[-3:])
    place(sim, p, 0, 0)
    got = says(sim, p, "!trial 2 in waves", "Trial II: ")
    sim.check("two-told", "joined by Duskshot at half health" in got and "Prize" in got, got)
    sim.check("two-first", comes(sim, "Vanguard"))
    time.sleep(8)
    sim.check("two-alone", not sim.pos("Duskshot"))
    full, t = sim.num("Vanguard", "Health") or 40, time.time()
    while (sim.num("Vanguard", "Health") or 0) > full * 0.45 and time.time() < t + 30:
        hit(sim, "Vanguard", "SimAnna", 5)
        time.sleep(0.6)
    t = time.time()
    sim.check("two-late-joins", comes(sim, "Duskshot", 15) and bool(sim.pos("Vanguard")), round(time.time() - t, 1))
    kill(sim, "Vanguard", "SimAnna")
    kill(sim, "Duskshot", "SimAnna")
    sim.check("two-won", bool(sim.wait(lambda: heard(p, t, "conquered"), 20)), p.heard_since(t)[-5:])


def three(sim, p) -> None:
    got = says(sim, p, "@god open trial 3 here in waves", "Trial III")
    sim.check("three-told", "Vanguard, then Duskshot and Acolyte" in got, got)
    comes(sim, "Vanguard")
    time.sleep(3)
    t = time.time()
    kill(sim, "Vanguard", "SimAnna")
    sim.check("three-second-wave", comes(sim, "Duskshot") and comes(sim, "Acolyte"), round(time.time() - t, 1))
    time.sleep(4)
    t = time.time()
    sim.rcon("effect clear SimAnna")
    sim.rcon("damage SimAnna 500 minecraft:out_of_world")
    sim.check("three-waits", bool(sim.wait(lambda: heard(p, t, "waits at wave 2 of 2"), 20)), p.heard_since(t)[-4:])
    sim.check("three-foes-gone", bool(sim.wait(lambda: not sim.pos("Duskshot") and not sim.pos("Acolyte"), 10)))
    time.sleep(3)
    place(sim, p, 0, 0)
    sim.rcon("effect give SimAnna minecraft:resistance infinite 4 true")
    got = says(sim, p, "@god continue the trial", "goes on at wave 2")
    sim.check("three-goes-on", "wave 2 of 2" in got, got)
    sim.check("three-same-wave", comes(sim, "Duskshot") and comes(sim, "Acolyte") and not sim.pos("Vanguard"))
    t = time.time()
    kill(sim, "Duskshot", "SimAnna")
    kill(sim, "Acolyte", "SimAnna")
    sim.check("three-won", bool(sim.wait(lambda: heard(p, t, "conquered"), 20)), p.heard_since(t)[-5:])


def four(sim, p) -> None:
    says(sim, p, "!trial 4 in waves", "Trial IV")
    comes(sim, "Ignis")
    # ash: whoever stands near when it lands is hit, whoever stepped away is not
    seen = {"near": [], "away": []}
    for how in ("near", "away", "near", "away"):
        mark = sim.log_mark()
        sim.rcon("effect clear SimAnna minecraft:mining_fatigue")
        warn = sim.wait(lambda: [ln for ln in sim.log_lines("BIG_MOVE Ignis spell_ash WARN", mark)], 45, 0.05)
        t = time.time()
        if how == "away":
            sim.rcon("execute at SimAnna run tp SimAnna ~12 ~ ~")
        land = sim.wait(lambda: sim.log_lines("BIG_MOVE Ignis spell_ash LAND", mark), 4, 0.05)
        wait = round(time.time() - t, 2)
        time.sleep(0.8)
        near = sim.dist(sim.pos("Ignis"), sim.pos("SimAnna"))
        seen[how].append((bool(warn), bool(land), wait, "mining_fatigue" in sim.rcon("data get entity SimAnna active_effects"), round(near, 1)))
        place(sim, p, 0, 0)
        sim.rcon("tp Ignis 3.5 62 0.5")
    sim.check("four-near-is-hit", any(w and ln and hitby for w, ln, _, hitby, _ in seen["near"]), seen)
    sim.check("four-away-is-not", any(w and ln and not hitby for w, ln, _, hitby, _ in seen["away"])
              and not any(hitby for *_, hitby, _ in seen["away"]), seen)
    t = time.time()
    kill(sim, "Ignis", "SimAnna")
    sim.check("four-rest-told", bool(sim.wait(lambda: heard(p, t, "20 seconds"), 10)), p.heard_since(t)[-3:])
    t = time.time()
    sim.check("four-valkyr", comes(sim, "Valkyr", 40) and 15 < time.time() - t < 30, round(time.time() - t, 1))
    time.sleep(3)
    ai, t = box("ai-director"), time.time()
    sh(f"docker kill -s KILL {ai}; docker start {ai}")
    sim.check("four-after-restart", bool(sim.wait(lambda: heard(p, t, "waits at wave 2 of 2"), 90)), p.heard_since(t)[-4:])
    sim.check("four-restart-foe-gone", bool(sim.wait(lambda: not sim.pos("Valkyr"), 10)))
    got = says(sim, p, "!trial", "goes on at wave 2 of 2", 40)
    sim.check("four-goes-on", "goes on" in got, got)
    comes(sim, "Valkyr")
    kill(sim, "Valkyr", "SimAnna")
    sim.check("four-won", bool(sim.wait(lambda: heard(p, t, "conquered"), 20)), p.heard_since(t)[-5:])


def five(sim, p) -> None:
    friend = sim.player("SimBen", 4.5, F, 4.5)
    sim.rcon("effect give SimBen minecraft:resistance infinite 4 true")
    watcher = sim.player("SimCara", -6.5, F, -6.5)
    sim.rcon("gamemode spectator SimCara")
    for slot, item in (("head", "helmet"), ("chest", "chestplate"), ("legs", "leggings"), ("feet", "boots")):
        sim.rcon(f"item replace entity SimAnna armor.{slot} with minecraft:netherite_{item}")
    sim.rcon("item replace entity SimAnna hotbar.0 with minecraft:netherite_sword")
    says(sim, p, "!trial 5 in waves", "Trial V")
    comes(sim, "Vanguard")
    comes(sim, "Acolyte")
    time.sleep(6)
    health = lambda foe: float((re.search(r"is ([\d.]+)", sim.rcon(f"attribute {foe} minecraft:max_health get")) or [0, 0])[1])  # noqa: E731
    before = health("Vanguard")
    hit(sim, "Vanguard", "SimAnna", 8)      # she fights first, so he is the second
    time.sleep(0.8)
    end = time.time() + 20
    while time.time() < end and health("Vanguard") == before:
        sim.rcon("effect give Vanguard minecraft:instant_health 1 3 true")   # he must not fall meanwhile
        hit(sim, "Vanguard", "SimBen", 6)
        time.sleep(0.6)
    after = health("Vanguard")
    sim.check("five-friend-counts-watcher-not", abs(after - before * 2) < 1, [before, after])
    kill(sim, "Vanguard", "SimBen")
    kill(sim, "Acolyte", "SimAnna")
    sim.check("five-boss", comes(sim, "Malrec", 40))
    time.sleep(2)
    t = time.time()
    kill(sim, "Malrec", "SimAnna")
    sim.check("five-won", bool(sim.wait(lambda: heard(p, t, "conquered"), 20)), p.heard_since(t)[-5:])
    sim.check("five-relic", "Crownbreaker" in sim.rcon("data get entity SimAnna Inventory"))
    sim.check("five-ground-whole", "Successfully" not in (h := holes(sim, 0, 0)), h)
    watcher.leave()


def vexia(sim, p) -> None:
    op = sim.player("SimOp", 2.5, F, 2.5)
    sim.rcon("effect give SimOp minecraft:resistance infinite 4 true")
    place(sim, p, 0, 0)
    op.say("!npc spawn_roaming vexia")
    if not sim.check("vexia-comes", comes(sim, "Vexia", 60)):
        return
    time.sleep(3)
    seen = []
    for _ in range(4):
        mark = sim.log_mark()
        sim.rcon("effect clear SimAnna minecraft:slowness")
        sim.rcon(f"tp Vexia 2.5 {F} 0.5")
        hit(sim, "Vexia", "SimAnna", 1)
        land = sim.wait(lambda: sim.log_lines("BIG_MOVE Vexia spell_snare LAND", mark), 30, 0.05)
        time.sleep(0.7)
        seen.append((bool(land), "slowness" in sim.rcon("data get entity SimAnna active_effects")))
    sim.check("vexia-snare", any(a and b for a, b in seen), seen)
    sim.rcon("humanai detach Vexia")
    sim.rcon("player Vexia kill")
