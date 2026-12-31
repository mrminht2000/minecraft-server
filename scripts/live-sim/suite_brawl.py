"""Brawls end to end: two people and a hired fighter against three foes, the prize once a day, a defeat, a restart in the middle.
Foes are struck down by command in the player's name; how hard they are is measured elsewhere."""

import re
import time

from duel import FLOOR as F
from perf import box, sh
from suite_trialflow import heard, hit, says
from worklib import bag, talk

ROLES = {"boss": ("Kaelen", "Ignis", "Valkyr", "Malrec"), "ranged": ("Vexia", "Duskshot", "Kiana"), "healer": ("Acolyte", "Doc"),
         "front": ("Vanguard", "Riven", "Corvus", "Zahir", "Bjorn", "Malakor", "Thalassa", "Talon", "Brute"), "caster": ("Morrigan", "Sylas")}
ALL = [n for names in ROLES.values() for n in names]


def here(sim) -> list[str]:
    names = sim.rcon("list")
    return [n for n in ALL if re.search(rf"\b{n}\b", names)]


def fight(sim, by: str, timeout: float = 90) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        foes = here(sim)
        if not foes:
            return True
        for f in foes:
            hit(sim, f, by, 60)
        time.sleep(0.6)
    return False


def ready(sim, x: int, *who: str) -> None:
    for k, name in enumerate(who):
        sim.rcon(f"tp {name} {x + 3 * k}.5 {F} 0.5")
        sim.rcon(f"effect give {name} minecraft:resistance infinite 4 true")
    time.sleep(3)


def begin(sim, a, b, want: int, tag: str) -> list[str]:
    """Signs both up and waits for the foes."""
    t = time.time()
    a.say("!brawl")
    sim.check(f"{tag}-called", bool(sim.wait(lambda: heard(b, t, "calls a brawl"), 15)), b.heard_since(t)[-3:])
    b.say("join")
    sim.check(f"{tag}-joined", bool(sim.wait(lambda: heard(a, t, "SimBen joins the brawl. 2"), 15)), a.heard_since(t)[-3:])
    a.say("go")
    line = sim.wait(lambda: heard(a, t, "The brawl begins"), 60)
    foes = here(sim)
    sim.check(f"{tag}-as-many-foes", len(foes) == want, [line, foes])
    return foes


def run(sim) -> None:
    for rule in ("spawn_mobs false", "advance_time false", "advance_weather false", "keep_inventory true", "immediate_respawn true"):
        sim.rcon(f"gamerule {rule}")
    sim.rcon("time set 6000")
    for x in (0, 300):
        sim.rcon(f"forceload add {x - 40} -40 {x + 40} 40")
    a, b = sim.player("SimAnna", 0.5, F, 0.5), sim.player("SimBen", 3.5, F, 0.5)
    for p in (a, b):
        for slot, what in (("armor.head", "helmet"), ("armor.chest", "chestplate"), ("armor.legs", "leggings"), ("armor.feet", "boots"), ("hotbar.0", "sword")):
            sim.rcon(f"item replace entity {p.name} {slot} with minecraft:diamond_{what}")
    op = sim.player("SimOp", 0.5, F, 6.5)
    time.sleep(3)
    op.say("!npc spawn_traders")
    sim.wait(lambda: "Thorne" in sim.rcon("list"), 60, 1)
    sim.rcon("give SimAnna emerald 64")
    time.sleep(3)
    talk(sim, a, "hire", "@thorne hire Sera", "Sera")
    sim.check("sera-is-here", bool(sim.wait(lambda: sim.pos("Sera"), 20)))
    sim.rcon(f"tp SimOp -200 {F} -200")
    sim.case(by_valen, a)
    ready(sim, 300, "SimAnna", "SimBen")
    sim.wait(lambda: sim.dist(sim.pos("Sera"), sim.pos("SimAnna")) < 12, 30, 1)
    sim.case(win, a, b)
    sim.case(again, a, b)
    sim.case(lose, a, b)
    sim.case(restart, a, b)


def by_valen(sim, a) -> None:
    at = sim.pos("Valen")
    if not at:
        sim.check("valen", None, "is not here today")
        return
    sim.rcon(f"tp SimAnna {at[0] + 2} {at[1]} {at[2]}")
    time.sleep(3)
    said = says(sim, a, "@valen start a brawl", "calls a brawl|home stands|Too narrow|fall lies|water")
    sim.check("valen-opens-it", bool(re.search("calls a brawl|home stands|Too narrow", said)), said)
    a.say("cancel")
    time.sleep(3)


def win(sim, a, b) -> None:
    foes = begin(sim, a, b, 3, "win")
    roles = {r for r, names in ROLES.items() if set(names) & set(foes)}
    sim.check("mixed-team", {"boss", "ranged", "healer"} <= roles, [foes, sorted(roles)])
    time.sleep(12)
    grown = [ln for ln in sim.log_lines("FIGHT_JOINED") if any(f in ln for f in foes)]
    before = [bag(sim, n)["emerald"] for n in ("SimAnna", "SimBen")]
    t = time.time()
    sim.check("beaten", fight(sim, "SimAnna"), here(sim))
    grown += [ln for ln in sim.log_lines("FIGHT_JOINED") if any(f in ln for f in foes)]
    sim.check("nobody-grows-by-company", not grown, grown[:2])
    sim.check("won", bool(sim.wait(lambda: heard(a, t, "won a brawl against 3"), 20)), a.heard_since(t)[-4:])
    sim.check("both-told", all(sim.wait(lambda p=p: heard(p, t, "Your share of the brawl: 10x Emerald"), 15) for p in (a, b)))
    time.sleep(4)
    got = [bag(sim, n)["emerald"] - v for n, v in zip(("SimAnna", "SimBen"), before)]
    sim.check("both-paid", all(g >= 10 for g in got), got)


def again(sim, a, b) -> None:
    t = time.time()
    begin(sim, a, b, 3, "again")
    sim.check("rest-told-first", bool(heard(a, t, "Your brawl prize rests")), a.heard_since(t)[-4:])
    before = [bag(sim, n)["emerald"] for n in ("SimAnna", "SimBen")]
    fight(sim, "SimAnna")
    sim.check("rest-told-after", bool(sim.wait(lambda: heard(a, t, "You won the brawl again"), 20)), a.heard_since(t)[-4:])
    time.sleep(5)
    got = [bag(sim, n)["emerald"] - v for n, v in zip(("SimAnna", "SimBen"), before)]
    sim.check("nothing-paid", not any(got), got)


def lose(sim, a, b) -> None:
    t = time.time()
    begin(sim, a, b, 3, "lose")
    sim.rcon("kill SimBen")
    sim.check("one-down", bool(sim.wait(lambda: heard(a, t, "SimBen is down. Still standing: 1"), 15)), a.heard_since(t)[-3:])
    sim.check("goes-on", bool(here(sim)), here(sim))
    sim.rcon("kill SimAnna")
    sim.check("lost", bool(sim.wait(lambda: heard(a, t, "The brawl is lost"), 15)), a.heard_since(t)[-3:])
    sim.check("foes-gone", bool(sim.wait(lambda: not here(sim), 20)), here(sim))


def restart(sim, a, b) -> None:
    ready(sim, 300, "SimAnna", "SimBen")
    t = time.time()
    a.say("!brawl")
    b.say("join") if sim.wait(lambda: heard(b, t, "calls a brawl"), 15) else None
    sim.wait(lambda: heard(a, t, "SimBen joins"), 15)
    a.say("go")
    sim.wait(lambda: heard(a, t, "The brawl begins"), 60)
    foes, ai = here(sim), box("ai-director")
    sh(f"docker kill -s KILL {ai}; docker start {ai}")
    sim.check("restart-sends-them-away", bool(foes) and bool(sim.wait(lambda: not here(sim), 120, 1)), [foes, here(sim)])
