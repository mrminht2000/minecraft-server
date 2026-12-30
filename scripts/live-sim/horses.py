"""Does a horse make its rider stronger or weaker, and does he stay on it? The same fights with it and without it."""

import math
import random
import time

from balance import veterans
from duel import Lane, call_npc, enter, prepare, rcon, remount, run_shard
from fighter import Eyes, LogTail, dress

RIDERS = ("kaelen", "zahir", "bjorn", "vanguard", "ignis")


def run_horses(sim, minutes: float = 14) -> None:
    todo = []
    for part in range(30):
        rng = random.Random(f"{sim.suite}{part}")
        rows = [(i, rng.choice(("diamond", "netherite")), 0.6, {"horse": h, "rode": []}, rng.choice(("melee", "careful", "bow")), "horse" if h else "foot")
                for i in RIDERS for h in (1, 0)]
        todo += sorted(rows, key=lambda _: rng.random())
    veterans(sim)
    run_shard(sim, "Db", todo, ("overworld",) * 4 + ("the_nether",), minutes)


def run_ride(sim, minutes: float = 14) -> None:
    """Across real land: he starts thirty blocks away (beyond 42 he looks for nobody) on his horse and wants to fight somebody who stands still."""
    prepare(sim)
    rc, eyes, log = rcon(), Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    stop, rng, rows = time.time() + minutes * 60, random.Random(sim.suite), []
    lane = Lane(0, "overworld")
    k = 0
    while time.time() < stop:
        k += 1
        if k % 2:        # every place twice: with the horse and on foot
            npc, x, z, a = ("kaelen", "zahir", "bjorn")[k // 2 % 3], rng.randrange(-2500, 2500), rng.randrange(-2500, 2500), rng.random() * 6.28
        me = f"Rd{k:02d}"
        rc(f"forceload add {x - 48} {z - 48} {x + 48} {z + 48}")
        time.sleep(6)
        p = enter(sim, rc, lane, me)
        p.floor = None
        dress(rc, me, "diamond")
        rc(f"effect give {me} resistance infinite 4 true")
        rc(f"effect give {me} slow_falling infinite 0 true")
        try:
            rc(f"spreadplayers {x} {z} 0 6 false {me}")
            time.sleep(2)
            bot = call_npc(sim, rc, eyes, p, npc, lane)
            at = sim.pos(me)
            if not bot or not at:
                rows.append({"npc": npc, "end": "no_spawn"})
                continue
            p.pos = tuple(at)
            rc(f"spreadplayers {x + 32 * math.cos(a):.0f} {z + 32 * math.sin(a):.0f} 0 6 false {bot}")
            if k % 2:
                remount(rc, bot)
            else:
                rc(f"humanai unmount {bot}")
            time.sleep(2)
            on = "[" in rc(f"execute as {bot} on vehicle run data get entity @s Pos")
            d0, t0 = sim.dist(sim.pos(bot), sim.pos(me)), time.time()
            rc(f"humanai stance {bot} hostile {me}")
            way = []
            hit = sim.wait(lambda: (
                way.append([round(v) for v in sim.pos(bot) or (0, 0, 0)]) or sim.dist(sim.pos(bot), sim.pos(me)) < 4.5), 60, 1.0)
            rows.append({"npc": npc, "mounted": on, "from": round(d0), "reached": bool(hit), "secs": round(time.time() - t0, 1), "at": [round(v) for v in p.pos], "way": way[::6],
                         "rides_on_arrival": "[" in rc(f"execute as {bot} on vehicle run data get entity @s Pos"),
                         "why": [ln.split("DISMOUNTED ", 1)[1].strip()[-60:] for ln in log.since(t0, f"DISMOUNTED {bot} ")]})
        finally:
            rc(f"humanai detach {npc.capitalize()}")
            rc(f"player {npc.capitalize()} kill")
            p.leave()
            rc(f"forceload remove {x - 48} {z - 48} {x + 48} {z + 48}")
        time.sleep(3)
    sim.check("rides", len(rows) >= 5, rows)
    for name, arm in (("horse", True), ("foot", False)):
        done = [r for r in rows if r.get("mounted") == arm and 20 < r["from"] <= 42]
        sim.check(name, None, {"n": len(done), "reached": sum(r["reached"] for r in done), "secs": sorted(r["secs"] for r in done if r["reached"]),
                               "still_mounted": sum(r["reached"] and r["rides_on_arrival"] for r in done)})
