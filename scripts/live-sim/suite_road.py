"""Nobody is attacked on the way: boat, swimming, riding; the fight starts on land; tridents are announced; 32 blocks away he lets go."""

import re
import time

from duel import FLOOR, Lane, Sim_uuid, call_npc, enter, prepare, rcon
from fighter import Eyes, LogTail, dress

Y = FLOOR


def pond(rc, x, z, r=14):
    for dx in range(-r, r, 14):
        rc(f"fill {x + dx} {Y - 4} {z - r} {x + min(dx + 13, r)} {Y - 1} {z + r} minecraft:water")


def flee(sim, rc, eyes, log, p, bot, name, secs=45):
    """Always 40 blocks ahead of him, as on a fast horse."""
    t = time.time()
    while time.time() - t < secs:
        n = eyes.pos.get(bot)
        if n and abs(n[2] - p.pos[2]) < 36:
            rc(f"tp {name} {n[0]:.1f} {Y} {n[2] + 40:.1f}")
        if got := log.since(t, f"DISENGAGE_NEUTRAL {bot} "):
            return got
        time.sleep(0.3)
    return None


def scene(sim, rc, eyes, log, i, npc, how):
    lane, name = Lane(i, "overworld"), f"Rd{i}"
    x, z = lane.x, lane.z
    rc(f"forceload add {x - 64} -48 {x + 64} 48")
    time.sleep(2)
    p = enter(sim, rc, lane, name)
    dress(rc, name, "iron+")
    if how in ("boat", "swim"):
        pond(rc, x, z)
        rc(f"tp {name} {x + .5} {Y - .4} {z + .5}")
        p.floor, p.on_ground = None, False      # floats; no steps of its own
    if how in ("boat", "horse"):
        kind = "oak_boat" if how == "boat" else "horse"
        rc(f"summon {kind} {x + .5} {Y - .4 if how == 'boat' else Y} {z + .5} {{Tags:[\"ride{i}\"],Tame:1b,NoAI:1b}}")
        rc(f"ride {name} mount @e[tag=ride{i},limit=1]")
        p.floor = None
    bot = call_npc(sim, rc, eyes, p, npc, lane, 19)
    if not bot:
        sim.check(f"{how}:{npc}", False, "no spawn")
        return
    t0 = time.time()
    rc(f"humanai stance {bot} hostile {name}")
    low, near = p.health, 99.0
    while time.time() - t0 < 40:
        time.sleep(0.1)
        low = min(low, p.health)
        n = eyes.pos.get(bot)
        if n:
            near = min(near, ((n[0] - p.pos[0]) ** 2 + (n[2] - p.pos[2]) ** 2) ** .5)
    called = log.since(t0, f"CHALLENGE {bot} TO {name}")
    shots = log.since(t0, f"PVP_SKILL {bot} ") + log.since(t0, f"BIG_MOVE {bot} ")
    sim.check(f"{how}:{npc}:left-alone", low >= 20 and bool(called) and not shots,
              {"lowest_health": low, "challenges": len(called), "moves": [s[-60:] for s in shots][:4], "nearest": round(near, 1),
               "heard": [m[:140] for m in p.heard_since(t0) if bot in m or "traveller" in m][:3]})
    # he lands: now it is a fight
    t1 = time.time()
    rc(f"ride {name} dismount")
    p.on_ground, p.floor = True, Y
    rc(f"tp {name} {x + 16.5} {Y} {z + .5}")
    hurt = sim.wait(lambda: p.health < 20 or p.deaths, 25)
    sim.check(f"{how}:{npc}:fight-on-land", bool(hurt), {"after": round(time.time() - t1, 1), "health": p.health})
    big = [(ts, ln.split("BIG_MOVE ", 1)[1]) for ts, ln in log.lines if ts > t1 and f"BIG_MOVE {bot} trident" in ln]
    if npc in ("corvus", "thalassa"):
        more = sim.wait(lambda: any(f"BIG_MOVE {bot} trident LAND" in ln for ln in log.since(t1)) or p.deaths, 25)
        big = [(ts, ln.split("BIG_MOVE ", 1)[1]) for ts, ln in log.lines if ts > t1 and f"BIG_MOVE {bot} trident" in ln]
        warn = [ts for ts, ln in big if ln.endswith("WARN")]
        land = [ts for ts, ln in big if ln.endswith("LAND")]
        sim.check(f"{how}:{npc}:trident-announced", None if not land else land[0] - warn[0] > 0.8, {"events": [ln for _, ln in big][:8], "more": bool(more)})
    # he walks off: 32 blocks away it is over
    t2 = time.time()
    gone = None if p.deaths else flee(sim, rc, eyes, log, p, bot, name)
    sim.check(f"{how}:{npc}:lets-go", None, {"after": round(time.time() - t2, 1), "line": [g[-70:] for g in gone or []][:1]})
    p.leave()


def getaway(sim, rc, eyes, log, i, npc):
    """Struck once, then 34 blocks away at once: he gives up, and says so."""
    lane, name = Lane(i, "overworld"), f"Rd{i}"
    rc(f"forceload add {lane.x - 64} -48 {lane.x + 64} 48")
    time.sleep(2)
    p = enter(sim, rc, lane, name)
    dress(rc, name, "iron+")
    bot = call_npc(sim, rc, eyes, p, npc, lane, 6)
    t0 = time.time()
    rc(f"humanai stance {bot} hostile {name}")
    p.attack(Sim_uuid(rc, bot))
    time.sleep(1)
    gone = flee(sim, rc, eyes, log, p, bot, name)
    m = re.search(r"REASON (\S+)", gone[0]) if gone else None
    sim.check(f"getaway:{npc}", bool(m) and m[1] == "got_away", {"after": round(time.time() - t0, 1), "reason": m and m[1], "draw": bool(log.since(t0, "MATCH_DRAW"))})
    p.leave()


def run(sim):
    prepare(sim)
    rc, eyes, log = rcon(), Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    for i, (npc, how) in enumerate((("riven", "boat"), ("corvus", "swim"), ("thalassa", "boat"), ("bjorn", "horse"), ("kiana", "swim"))):
        sim.case(lambda s, *a: scene(s, *a), rc, eyes, log, i, npc, how)
    sim.case(lambda s, *a: getaway(s, *a), rc, eyes, log, 6, "garrett")
