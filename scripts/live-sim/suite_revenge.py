"""Whoever beats a player holds the field for two minutes: he strikes nobody first, and anybody may take revenge."""

import math
import time

from novicelib import arena, beaten, call, gone, heard, provoke, reset, slay, strike
from worklib import G, stand


def falls(sim, p, npc: str) -> tuple[bool, int, float]:
    """The player loses against this NPC and is back on his feet. Returns (fell, log mark, time of his death)."""
    reset(sim, p)
    sim.rcon(f"give {p.name} minecraft:emerald 5")  # with nothing to take he would spare the beginner and go
    mark = sim.log_mark()
    if not call(sim, p, npc):
        return False, mark, 0.0
    provoke(sim, p, npc)
    end = beaten(sim, p, npc, mark)
    if end == "spared":  # a blow is a refusal, and there is no second mercy
        time.sleep(1.5)
        strike(sim, p, npc)
        end = "killed" if sim.wait(lambda: sim.log_lines(f"NPC_VICTORY {npc.capitalize()} OVER {p.name}", mark), 60) else "still alive"
    fell = time.time()
    ok = end == "killed" and bool(sim.log_lines(f"NPC_VICTORY {npc.capitalize()} OVER {p.name}", mark))
    sim.check(f"{npc}-wins", ok, [end, sim.log_lines("NPC_VICTORY", mark)[-1:]])
    time.sleep(2)
    return ok, mark, fell


def beside(sim, who, npc: str, dx: float) -> None:
    x, y, z = sim.pos(npc.capitalize())
    stand(sim, who, round(x + dx, 2), round(y, 2), round(z, 2))


def drift(a, b) -> float:
    return math.dist(a, b) if a and b else 999.0


def both_take_revenge(sim, p, mate):
    ok, mark, _ = falls(sim, p, "riven")
    if not ok:
        return
    sim.check("told", any("holds the field" in m for m in heard(p, 0)), heard(p, 0)[-4:])
    beside(sim, p, "riven", 5)
    beside(sim, mate, "riven", -5)
    at, health, worst, far = sim.pos("Riven"), sim.num("Riven", "Health"), 20.0, 0.0
    for _ in range(40):
        worst = min(worst, p.health, mate.health)
        far = max(far, drift(at, sim.pos("Riven")))
        time.sleep(1)
    sim.check("waits-and-strikes-nobody", worst >= 19 and far < 2, {"lowest health": worst, "moved": round(far, 1)})
    sim.check("does-not-heal", (sim.num("Riven", "Health") or 999) <= health + 0.1, [health, sim.num("Riven", "Health")])
    sim.rcon(f"effect give {mate.name} minecraft:resistance 60 2 true")
    strike(sim, mate, "riven")
    hurt = sim.wait(lambda: mate.health < 19, 25)
    sim.check("fights-the-friend-who-struck", bool(hurt), [mate.health, p.health])
    before = sim.num("Riven", "Health")
    strike(sim, p, "riven")
    sim.check("the-fallen-hits-him-too", (sim.num("Riven", "Health") or 0) < before, [before, sim.num("Riven", "Health")])
    line = slay(sim, p, "riven", mark)
    sim.check("revenge-is-taken", bool(line), line)


def bitten(sim, p, mate):
    """A monster comes while he waits; then nobody comes and he goes."""
    ok, mark, fell = falls(sim, p, "garrett")
    if not ok:
        return
    stand(sim, p, 30, sim.pos("Garrett")[1], 30)
    stand(sim, mate, 33, sim.pos("Garrett")[1], 30)
    x, y, z = sim.pos("Garrett")
    sim.rcon(f"summon husk {x + 2:.1f} {y:.1f} {z:.1f}")
    sim.check("defends-himself-against-a-monster", bool(sim.wait(lambda: sim.count("@e[type=husk]") == 0, 45, 1)), sim.num("Garrett", "Health"))
    left = gone(sim, "garrett", 150)
    sec = time.time() - fell
    sim.check("goes-after-two-minutes", left and 110 <= sec <= 145, [round(sec), sim.log_lines("DISENGAGE_NEUTRAL Garrett", mark)[-1:]])


def the_pair_fights_together(sim, p, mate):
    ok, mark, _ = falls(sim, p, "brute")
    if not ok or not sim.pos("Doc"):
        sim.check("pair-stands", False, sim.rcon("list"))
        return
    sim.rcon("effect clear " + mate.name)
    stand(sim, p, 40, sim.pos("Doc")[1], 40)
    time.sleep(8)
    sim.rcon(f"effect give {mate.name} minecraft:resistance 60 4 true")
    at = sim.pos("Brute")
    strike(sim, mate, "doc")
    moved = sim.wait(lambda: drift(at, sim.pos("Brute")) > 1.0 or sim.log_lines("BIG_MOVE Brute", mark) and None, 20)
    sim.check("strike-one-and-both-fight", bool(moved), [at, sim.pos("Brute"), sim.pos("Doc")])


def run(sim):
    p = arena(sim)
    mate = sim.player("Mate", 6.5, G, 6.5)
    time.sleep(2)
    for part in (both_take_revenge, bitten, the_pair_fights_together):
        sim.case(part, p, mate)
