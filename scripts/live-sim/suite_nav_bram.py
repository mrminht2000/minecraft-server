"""Bram without contract v2 (the production default) walks to a site beside a gap and beside lava; NPCs with a goal nobody can reach stay cheap."""

import re
import time

from navlib import SLOTS, Run, goals, lane, setup, who
from suite_nav_hazards import strip

PILE = ("20 0 0 22 1 1 dirt", "20 0 4 20 0 4 chest")   # what he digs up goes into the chest
LANES = [
    lane("bram_flat", *PILE),
    lane("bram_gap2_bridge8", *strip(10, 11, "air", -6, -1), *PILE),
    lane("bram_gap1_bridge8", *strip(10, 10, "air", -6, -1), *PILE),
    lane("bram_lava1_way8", *strip(10, 10, "lava", -1, -1), *PILE),
    lane("bram_gap2_full", "10 -6 -3 11 -1 11 air", *PILE, note="no way on foot: his own blink has to bring him over"),
]


def bram(sim):
    r, runs = sim.rcon, []
    sim.check("bram-v2-off", "false" in r("humanai builder flag false").lower())
    for i, ln in enumerate(LANES):
        q = Run(sim, i, ln, "B", 700 + i)
        q.build()
        q.spawn()
        runs.append(q)
    sim.wait(lambda: all(q.name in r("list") for q in runs), 10)
    time.sleep(1)
    mark = sim.log_mark()
    for q in runs:
        for x, y, z, which in ((20.5, -1, .5, "pos1"), (22.5, 1, 1.5, "pos2")):
            r(f"tp {q.goal_name} {q.xyz(x, y, z)}")
            r(f"humanai builder marker {q.goal_name} {which}")
        r(f"tp {q.goal_name} {q.xyz(18.5, 0, 6.5)}")
        q.state["start"] = r(f"humanai builder start {q.name} {q.goal_name} flatten grandmaster none north")
    low = {q.name: 0.0 for q in runs}
    lava = {q.name: 0 for q in runs}
    path = {q.name: [] for q in runs}
    t0 = time.time()
    while time.time() - t0 < 60 and any("t" not in q.state for q in runs):
        for q in runs:
            p = sim.pos(q.name)
            if p is None:
                continue
            path[q.name].append((round(time.time() - t0, 1), round(p[0], 1), round(p[1], 1), round(p[2] - q.oz, 1)))
            low[q.name] = min(low[q.name], p[1])
            lava[q.name] += "passed" in r(f"execute at {q.name} if block ~ ~ ~ lava")
            if "t" not in q.state and all(sim.is_block(*q.w(x, y, z), "air") for x in (20, 21, 22) for y in (0, 1) for z in (0, 1)):
                q.state["t"] = round(time.time() - t0, 1)
        time.sleep(0.1)
    log = sim.log_lines("TELEPORT", mark)
    for q in runs:
        n = q.ln["name"]
        blinks = len([ln for ln in log if q.name in ln])
        ok = "t" in q.state and (n == "bram_gap2_full" or (low[q.name] > -1.2 and lava[q.name] == 0))
        sim.check(n, ok, dict(done=q.state.get("t"), lowest=round(low[q.name], 1), in_lava=lava[q.name], blinks=blinks,
                              start=q.state["start"][:80], path=path[q.name][::4][:40]))
        r(f"humanai builder cancel {q.name}")
        r(f"player {q.name} kill")


def unreachable(sim, n=12):
    """Companions on an open plain, owners on single blocks 20 above them: every search fails."""
    r = sim.rcon
    r("humanai companionv2 flag true")
    names = [who(f"U{i}") for i in range(n)]
    for i, name in enumerate(names):
        x, z = 10 + (i % 4) * 24, 420 + (i // 4) * 24
        r(f"setblock {x} -41 {z} stone")
        r(f"tp {who(f'Goal{i}')} {x}.5 -40 {z}.5")
        r(f"player {name} spawn at {x - 8}.5 -60 {z}.5 facing -90 0 in minecraft:overworld in survival")
    sim.wait(lambda: all(m in r("list") for m in names), 10)
    time.sleep(7)
    idle = sim.mspt()
    for i, name in enumerate(names):
        r(f"humanai attach {name} KNIGHT COMPANION_FOLLOW")
        r(f"humanai companion {name} {who(f'Goal{i}')} follow")
    busy = []
    for _ in range(9):
        time.sleep(1)
        p99 = re.search(r"P99: ([0-9.]+)", r("tick query"))
        busy.append((sim.mspt(), p99 and float(p99.group(1))))
    sim.check("unreachable-goal-cost", max(b[0] for b in busy) < idle + 6, dict(npcs=n, idle_mspt=idle, busy_mspt_and_p99=busy))
    for name in names:
        r(f"player {name} kill")


def run(sim):
    setup(sim, ((-16, 110, 0, SLOTS * 20 + 32), (-16, 110, 400, 500)))
    goals(sim, SLOTS)
    sim.case(bram)
    sim.case(unreachable)
