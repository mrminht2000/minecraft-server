"""Who opens a trial: Valen by letter and by name, Orin called over. Malakor's announced blow, and do blazes burn houses?"""

import re
import time

from duel import FLOOR as F
from duel import Lane
from suite_trialflow import comes, heard, hit, kill, place, says


def run(sim) -> None:
    for rule in ("spawn_mobs false", "advance_time false", "advance_weather false", "keep_inventory true", "immediate_respawn true"):
        sim.rcon(f"gamerule {rule}")
    sim.rcon("time set 6000")
    for x in (0, 300):
        sim.rcon(f"forceload add {x - 60} -60 {x + 60} 60")
    p = sim.player("SimAnna", 0.5, F, 0.5)
    time.sleep(3)
    sim.rcon("give SimAnna minecraft:emerald 40")
    sim.rcon("effect give SimAnna minecraft:resistance infinite 4 true")
    for part in (blazes, malakor, letter, orin):
        sim.case(part, p)
        sim.rcon("effect give SimAnna minecraft:resistance infinite 4 true")


def blazes(sim, p) -> None:
    """The same wooden floor under fire of a wild blaze and of one of Ignis's."""
    for tag, burns in (("sim_wild", True), ("mc1_minion", False)):
        place(sim, p, 300, 0)
        sim.rcon(f"fill 288 {F - 1} -12 312 {F - 1} 12 minecraft:oak_planks")
        sim.rcon(f'summon minecraft:blaze 306.5 {F + 3} 0.5 {{Tags:["{tag}","sim_blaze"]}}')
        fires, shots, end = 0, 0, time.time() + 60
        while time.time() < end:
            shots += sim.count("@e[type=minecraft:small_fireball,tag=!sim_seen]")
            sim.rcon("tag @e[type=minecraft:small_fireball] add sim_seen")
            m = re.search(r"filled (\d+)", sim.rcon(f"fill 285 {F - 1} -15 315 {F + 5} 15 minecraft:air replace minecraft:fire"))
            fires += int(m[1]) if m else 0
            time.sleep(0.4)
        sim.rcon("kill @e[tag=sim_blaze]")
        sim.rcon("kill @e[type=item]")
        sim.check(f"blaze-{tag}", shots >= 6 and (fires > 0) == burns, {"shots": shots, "fires": fires})
    sim.rcon(f"fill 288 {F - 1} -12 312 {F - 1} 12 minecraft:grass_block")
    place(sim, p, 0, 0)


def malakor(sim, p) -> None:
    lane = Lane(0, "the_nether")
    lane.build(sim.rcon)
    op = sim.player("SimOp")
    for who, dx in (("SimAnna", 0), ("SimOp", 6)):
        sim.rcon(f"effect give {who} minecraft:resistance infinite 4 true")
        sim.rcon(f"effect give {who} minecraft:fire_resistance infinite 0 true")
        sim.rcon(f"execute in minecraft:the_nether run tp {who} {lane.x + dx}.5 {lane.y} {lane.z}.5")
    time.sleep(4)
    op.say("!npc spawn_roaming malakor")
    if sim.check("malakor-comes", comes(sim, "Malakor", 60)):
        time.sleep(3)
        seen = []
        for how in ("near", "away", "near", "away"):
            sim.rcon("effect clear SimAnna minecraft:weakness")
            at = f"{lane.x}.5 {lane.y} {lane.z}.5"
            sim.rcon(f"execute in minecraft:the_nether run tp SimAnna {at}")
            sim.rcon(f"execute in minecraft:the_nether run tp Malakor {lane.x + 2}.5 {lane.y} {lane.z}.5")
            mark = sim.log_mark()
            hit(sim, "Malakor", "SimAnna", 1)
            warn = sim.wait(lambda: sim.log_lines("BIG_MOVE Malakor spell_cinder WARN", mark), 40, 0.05)
            if how == "away":
                sim.rcon("execute at SimAnna run tp SimAnna ~-12 ~ ~")
            land = sim.wait(lambda: sim.log_lines("BIG_MOVE Malakor spell_cinder LAND", mark), 4, 0.05)
            time.sleep(0.7)
            seen.append((how, bool(warn), bool(land), "weakness" in sim.rcon("data get entity SimAnna active_effects")))
        landed = [s for s in seen if s[2]]
        sim.check("malakor-near-is-hit", any(s[0] == "near" and s[3] for s in landed), seen)
        sim.check("malakor-away-is-not", any(s[0] == "away" for s in landed) and not any(s[0] == "away" and s[3] for s in landed), seen)
        sim.rcon("humanai detach Malakor")
        sim.rcon("player Malakor kill")
    sim.rcon(f"execute in minecraft:overworld run tp SimAnna 0.5 {F} 0.5")
    sim.rcon(f"execute in minecraft:overworld run tp SimOp 200.5 {F} 0.5")
    time.sleep(3)


def letter(sim, p) -> None:
    got = says(sim, p, "Valen, open a trial here", "etter")
    sim.check("valen-letter-offer", "Valen" in got, got)
    t = time.time()
    got = says(sim, p, "yes", r"\w", 15)
    sim.check("valen-letter-sent", None, p.heard_since(t)[-3:])
    came = sim.wait(lambda: heard(p, t, "answered your letter"), 330, 1)
    sim.check("valen-arrives", bool(came) and "start trial" in came, came or p.heard_since(t)[-4:])
    time.sleep(12)
    got = says(sim, p, "@valen start trial", "Trial I: ", 40)
    sim.check("valen-opens", "Valen" in got and "Prize" in got and comes(sim, "Kaelen"), got)
    t = time.time()
    kill(sim, "Kaelen", "SimAnna")
    sim.check("valen-won", bool(sim.wait(lambda: heard(p, t, "conquered"), 20)), p.heard_since(t)[-4:])


def orin(sim, p) -> None:
    op = next(x for x in sim.players if x.name == "SimOp")
    sim.rcon("tp SimOp 20.5 62 20.5")
    time.sleep(3)
    op.say("!npc spawn_traders")
    if not sim.check("orin-there", comes(sim, "Orin", 60), sim.pos("Orin")):
        return
    time.sleep(6)
    where = sim.pos("Orin")
    sim.rcon(f"tp SimAnna {where[0] - 25:.1f} {F} {where[2]:.1f}")
    time.sleep(3)
    before = sim.dist(sim.pos("Orin"), sim.pos("SimAnna"))
    got = says(sim, p, "Orin, open the trial here", "Trial II: |stands close|narrow", 40)
    sim.check("orin-answers-by-name", "Orin" in got, got)
    if "Trial II" not in got:
        got = says(sim, p, "@orin start trial anyway", "Trial II: ", 40)
    if "waves" in got:      # he asks which way
        got = says(sim, p, "in waves", "Prize", 20)
    sim.check("orin-opens", "Trial II" in got and comes(sim, "Vanguard"), got)
    sim.check("orin-walks-over", None, [round(before, 1), round(sim.dist(sim.pos("Orin"), sim.pos("SimAnna")), 1)])
    t = time.time()
    kill(sim, "Vanguard", "SimAnna")
    comes(sim, "Duskshot")
    kill(sim, "Duskshot", "SimAnna")
    sim.check("orin-won", bool(sim.wait(lambda: heard(p, t, "conquered"), 20)), p.heard_since(t)[-4:])
