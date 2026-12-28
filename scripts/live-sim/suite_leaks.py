"""The kit of an NPC stays its own (tridents, arrows), and a traveller who does not answer is left in peace after two minutes."""

import re
import time

from duel import FLOOR, Lane, call_npc, enter, prepare, rcon
from fighter import Eyes, LogTail, dress

Y = FLOOR


def tridents(sim, rc, eyes, log, i, npc):
    """He throws, it comes back to him; the second one is in the air when he dies and is gone with him."""
    lane, name = Lane(i, "overworld"), f"Lk{i}"
    p = enter(sim, rc, lane, name)
    dress(rc, name, "netherite")
    rc(f"attribute {name} minecraft:max_health base set 1000")
    rc(f"effect give {name} minecraft:instant_health 1 9 true")
    bot = call_npc(sim, rc, eyes, p, npc, lane, 12)
    t0 = time.time()
    rc(f"humanai stance {bot} hostile {name}")
    near = f"execute positioned {lane.x} {Y} {lane.z} "

    def throw(secs):
        end, moved = time.time() + secs, time.time()
        while time.time() < end:
            if got := re.search(r"(-?\d)b$", rc(near + "as @e[type=trident,distance=..60,limit=1] run data get entity @s pickup")):
                return got[1]
            n = eyes.pos.get(bot)
            if n and ((n[0] - p.pos[0]) ** 2 + (n[2] - p.pos[2]) ** 2) ** .5 < 5 and time.time() - moved > 6:
                moved = time.time()         # he lands blows for a while (without any he changes his tactics), then he is away again and may throw
                rc(f"tp {bot} {p.pos[0] + 13:.1f} {Y} {p.pos[2]:.1f}")
            time.sleep(0.05)
        return None

    pickup = throw(60)
    sim.check(f"{npc}:nobody-picks-it-up", pickup == "0", {"pickup": pickup})
    back = sim.wait(lambda: "passed" not in rc(near + "if entity @e[type=trident,distance=..60]"), 20)
    has = rc(f"clear {bot} minecraft:trident 0")
    sim.check(f"{npc}:comes-back", bool(back) and "Found 1" in has, {"gone_from_the_world": bool(back), "npc": has[:80]})
    flying = throw(60)
    rc(f"kill {bot}")
    time.sleep(1)
    left = "passed" in rc(near + "if entity @e[type=trident,distance=..60]")
    items = rc(near + "if entity @e[type=item,distance=..60,nbt={Item:{id:\"minecraft:trident\"}}]")
    has = rc(f"clear {name} minecraft:trident 0")
    sim.check(f"{npc}:gone-with-him", flying is not None and not left and "passed" not in items and "No items" in has,
              {"was_flying": flying, "left": left, "item": items[:40], "player": has[:80], "throws": len(log.since(t0, f"PVP_SKILL {bot} TRIDENT_THROW"))})
    p.leave()


def arrows(sim, rc, eyes, log, i, npc):
    lane, name = Lane(i, "overworld"), f"Lk{i}"
    p = enter(sim, rc, lane, name)
    dress(rc, name, "netherite")
    rc(f"effect give {name} minecraft:resistance infinite 4 true")
    bot = call_npc(sim, rc, eyes, p, npc, lane, 16)
    t0, seen, spots = time.time(), set(), 0
    rc(f"humanai stance {bot} hostile {name}")
    near = f"execute positioned {lane.x} {Y} {lane.z} as @e[type=arrow,distance=..60,limit=1,sort=random] run data get entity @s "
    while time.time() - t0 < 45:
        if got := re.search(r"(-?\d)b$", rc(near + "pickup")):
            seen.add(got[1])
        if got := re.search(r"\[(-?[\d.]+)d, (-?[\d.]+)d, (-?[\d.]+)d\]", rc(near + "Pos")):
            if float(got[2]) < Y + 0.6:         # stuck in the ground: walk over it
                rc(f"tp {name} {got[1]} {Y} {got[3]}")
                spots += 1
        time.sleep(0.4)
    has = rc(f"clear {name} minecraft:arrow 0")
    sim.check(f"{npc}:arrows", seen == {"0"} and spots > 2 and "No items" in has, {"pickup": sorted(seen), "walked_over": spots, "player": has[:80]})
    rc(f"kill {bot}")
    p.leave()


def unanswered(sim, rc, eyes, log, i, npc):
    lane, name = Lane(i, "overworld"), f"Lk{i}"
    x, z = lane.x, lane.z
    p = enter(sim, rc, lane, name)
    dress(rc, name, "iron+")
    rc(f"fill {x - 8} {Y - 3} {z - 8} {x + 8} {Y - 1} {z + 8} minecraft:water")
    rc(f"summon oak_boat {x + .5} {Y - .4} {z + .5} {{Tags:[\"leak{i}\"]}}")
    rc(f"ride {name} mount @e[tag=leak{i},limit=1]")
    p.floor = None
    bot = call_npc(sim, rc, eyes, p, npc, lane, 12)
    t0 = time.time()
    rc(f"humanai stance {bot} hostile {name}")
    time.sleep(6)
    answers = [rc(f"humanai warn {bot} 20 spell_snare")]
    low, gone = 20.0, None
    while time.time() - t0 < 170 and not gone:
        p.look_at(x + (time.time() * 7) % 30 - 15, Y + 1, z + 9)        # awake
        low = min(low, p.health)
        gone = log.since(t0, f"DISENGAGE_NEUTRAL {bot} ")
        time.sleep(0.2)
    after = round(time.time() - t0, 1)
    sim.check(f"{npc}:left-in-peace", bool(gone) and "REASON unanswered" in gone[0] and 110 < after < 145 and low >= 20,
              {"after": after, "line": [g[-60:] for g in gone or []], "lowest_health": low, "warn": answers[0][:80],
               "challenges": len(log.since(t0, f"CHALLENGE {bot} TO {name}")), "heard": [m[:150] for m in p.heard_since(t0) if name in m][-2:]})
    sim.check(f"{npc}:no-spell-at-a-boat", "ERR traveller" in answers[0], answers[0][:80])
    p.leave()


def run(sim):
    prepare(sim)
    rc, eyes, log = rcon(), Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    for i, (fn, npc) in enumerate(((tridents, "corvus"), (tridents, "thalassa"), (arrows, "vexia"), (unanswered, "vanguard"))):
        sim.case(lambda s, *a, fn=fn: fn(s, *a), rc, eyes, log, i, npc)
