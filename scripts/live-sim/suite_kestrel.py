"""Kestrel in a normal world: hint, map, treasure map, locked places, guide on foot, chart, cancel, refunds."""

import re
import subprocess
import time

from suite_cave import surface
from worklib import bag, beside, calm, coins, container, lines, stand, talk


def run(sim):
    calm(sim)
    x, z = 40, 40
    y = surface(sim, x, z)
    sim.rcon(f"fill {x - 8} {y - 1} {z - 8} {x + 8} {y - 1} {z + 8} stone")
    sim.rcon(f"fill {x - 8} {y} {z - 8} {x + 8} {y + 6} {z + 8} air")
    p = sim.player("SimAnna", x + 0.5, y, z + 1.5)
    op = sim.player("SimOp", x + 0.5, y, z + 0.5)
    time.sleep(3)
    op.say("!npc spawn_traders")
    sim.wait(lambda: "Valen" in sim.rcon("list"), 60, 1)
    time.sleep(3)
    stand(sim, p, x + 0.5, y, z + 1.5)
    talk(sim, p, "early", "@kestrel find me a village", "Aldric")
    beside(sim, p, "Aldric")
    talk(sim, p, "offer", "@aldric who can find a village for me?", "Kestrel.*send for her")
    talk(sim, p, "offer-yes", "@aldric yes", "Name a place|service|way to you")
    talk(sim, p, "prices", "@kestrel giá bao nhiêu?", "4.*10")
    talk(sim, p, "no-money", "@kestrel tìm làng gần nhất", "4 Emeralds")
    talk(sim, p, "no-money-yes", "@kestrel yes", "do not carry")
    sim.rcon("give SimAnna emerald 64")
    sim.rcon("give SimAnna map 3")
    village = sim.rcon("execute at SimAnna run locate structure #village")
    t = time.time()
    talk(sim, p, "scout", "@kestrel tìm làng gần nhất", "4 Emeralds")
    talk(sim, p, "scout-yes", "@kestrel yes", "minutes|at once")
    talk(sim, p, "scout-status", "@kestrel status", "village")
    sim.wait(lambda: any(re.search(r"-?\d+.*-?\d+", m) and "village" in m.lower() for m in lines(p, t + 8)[2:]), 420, 2)
    sim.check("scout-result", None, {"sec": round(time.time() - t), "said": lines(p, t), "truth": village, "coins": coins(bag(sim, "SimAnna"))})
    talk(sim, p, "locked", "@kestrel find an ancient city", "perilous|diamond")
    talk(sim, p, "unknown", "@kestrel find Atlantis", ban="Say 'yes'")
    have = bag(sim, "SimAnna")
    t = time.time()
    talk(sim, p, "map", "@kestrel draw a map to a shipwreck", "10 Emeralds and an empty map")
    talk(sim, p, "map-yes", "@kestrel yes", "minutes|at once")
    time.sleep(3)  # nine real minutes otherwise; the hint above was waited for in full
    ask = "import sqlite3; print(sqlite3.connect('/data/ai-director/memory.db').execute(\"SELECT value_json FROM kv_state WHERE key='kestrel_trips'\").fetchone()[0])"
    out = subprocess.run(["docker", "exec", container("ai-director"), "python", "-c", ask], capture_output=True, text=True, check=False).stdout
    trip = next(iter(re.findall(r"kt-[\d-]+", out)), "")
    sim.check("map-completed-by-command", bool(trip), [trip, sim.rcon(f"humanai kestrel complete {trip}")])
    sim.wait(lambda: bag(sim, "SimAnna")["filled_map"] > 0, 60, 1)
    now = bag(sim, "SimAnna")
    sim.check("map-given", now["filled_map"] == 1 and coins(have) - coins(now) == 10 and have["map"] - now["map"] == 1,
              {"sec": round(time.time() - t), "bag": dict(now), "said": lines(p, t)})
    # Guide: she walks ahead, the player keeps up
    t = time.time()
    got = talk(sim, p, "guide", "@kestrel dẫn tôi đến làng", "blocks away", wait=30)
    talk(sim, p, "guide-yes", "@kestrel yes", r"\w")
    trace, tele = [], 0
    last = None
    while time.time() - t < 600:
        k, me = sim.pos("Kestrel"), sim.pos("SimAnna")
        if k and me:
            if last and sim.dist(k, last) > 12:
                tele += 1
            last = k
            if sim.dist(k, me) > 5:
                sim.rcon(f"tp SimAnna {k[0]:.1f} {k[1]:.1f} {k[2] + 1:.1f}")
            trace.append([round(time.time() - t), [round(v) for v in k]])
        if any(re.search(r"arriv|here it is|we are here|there", m, re.I) for m in lines(p, t)[2:]):
            break
        time.sleep(1)
    sim.check("guide", None, {"sec": round(time.time() - t), "jumps": tele, "said": lines(p, t), "track": trace[::20], "truth": village, "coins": coins(bag(sim, "SimAnna"))})
    if not any("Kestrel" in m and "arriv" in m.lower() for m in lines(p, t)):
        talk(sim, p, "guide-status", "@kestrel status", "lead you")
        talk(sim, p, "guide-cancel", "@kestrel cancel the trip", "called off")
        time.sleep(3)
        sim.check("guide-refund", None, coins(bag(sim, "SimAnna")))
    time.sleep(max(0.0, t + 62 - time.time()))  # she searches the map once a minute
    have = bag(sim, "SimAnna")
    talk(sim, p, "treasure", "@kestrel I want a treasure map", "12 Emeralds and an empty map")
    talk(sim, p, "treasure-yes", "@kestrel yes", "minutes|at once|find|no such")
    time.sleep(2)
    talk(sim, p, "treasure-cancel", "@kestrel hủy chuyến", "called off|no trip")
    time.sleep(4)
    now = bag(sim, "SimAnna")
    sim.check("cancel-refund", None, {"before": [coins(have), have["map"]], "after": [coins(now), now["map"]]})
    talk(sim, p, "smalltalk", "@kestrel what is the most beautiful place you have seen?")
    sim.check("mspt", None, [sim.mspt(), sim.rcon("humanai kestrel list")])
