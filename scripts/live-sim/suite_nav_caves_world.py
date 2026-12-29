"""The same in caves of a normal world: somebody waits on the surface right above the NPC."""

import time

from navlib import HP, POS, Run, dismiss, setup, toughen, who
from suite_cave import find_cave, surface
from suite_nav_caves import bram_job, cleared, finish, tick99

SPOTS = [(x, z) for x in (40, 140, 240) for z in (40, 140, 240)]


class Spot(Run):
    """Local coordinates: the cave cell the NPC starts from is (0, 0, 0)."""

    def __init__(self, sim, i, cell, top, mover, n):
        ln = dict(name=f"real{i}_{top - cell[1]}deep", blocks=(), start=(0, 0, 0), goal=(0, top - cell[1], 0), limit=75.0, do=None, cells=(), note="", floor="")
        super().__init__(sim, i, ln, mover, n)
        self.cell = cell

    def w(self, x, y, z):
        return self.cell[0] + x, self.cell[1] + y, self.cell[2] + z


def look(sim, runs, t0):
    now = round(time.time() - t0, 2)
    pos = {m[0]: tuple(map(float, m[1:])) for m in POS.findall(sim.rcon("execute as @a[tag=mv] run data get entity @s Pos"))}
    hp = {m[0]: float(m[1]) for m in HP.findall(sim.rcon("execute as @a[tag=mv] run data get entity @s Health"))}
    for q in runs:
        if q.name not in pos:
            if q.track and q.gone is None and q.arrived is None:
                q.gone = now
            continue
        p = tuple(pos[q.name][i] - q.cell[i] for i in range(3))
        q.track.append((now, p))
        h = hp.get(q.name)
        if h is not None:
            q.hp_lost += max(0, (q.hp or h) - h) if q.arrived is None else 0
            q.hp = h
        g = q.ln["goal"]
        if q.arrived is None and ((p[0] - g[0] - .5) ** 2 + (p[2] - g[2] - .5) ** 2) ** .5 <= 4.6 and abs(p[1] - g[1]) <= 2.5:
            q.arrived = now
    return now


def batch(sim, spots, mover, serial):
    bram = mover in ("B1", "B2")
    runs = [Spot(sim, i, c, top, mover, serial + i) for i, (c, top) in enumerate(spots)]
    if bram:
        sim.rcon(f"humanai builder flag {'true' if mover == 'B2' else 'false'}")
    for q in runs:
        g = q.ln["goal"]
        sim.rcon(f"tp {q.goal_name} {q.xyz(g[0] + .5, g[1], g[2] + .5)}")
        q.spawn()
    sim.wait(lambda: all(q.name in sim.rcon("list") for q in runs), 10)
    time.sleep(1)
    mark = sim.log_mark()
    for q in runs:
        if bram:
            sim.rcon(f"tag {q.name} add mv")
            bram_job(sim, q)
        else:
            q.enlist()
    t0, last, busy = time.time(), 0, []
    while True:
        now = look(sim, runs, t0)
        for q in runs:
            if bram:
                q.arrived = q.arrived if q.state.get("dug") else None
                if q.arrived is None and q.track and q.track[-1][1][1] > q.ln["goal"][1] - 5 and cleared(sim, q):
                    q.arrived, q.state["dug"] = now, True
        if now - last > 2:
            last = now
            busy.append(tick99(sim))
            for q in runs:
                if q.arrived is None and q.gone is None and now - q.state.get("asked", 0) > 14:
                    q.state["asked"] = now
                    q.order()
        if now > 75 or all(q.arrived is not None or q.gone is not None for q in runs):
            break
        time.sleep(0.1)
    log = sim.log_lines("[MC1-HUMAN-AI]", mark)
    row = []
    for q in runs:
        res = q.result(log)
        res["way"] = [ln.split("[MC1-HUMAN-AI] ")[1][:90] for ln in log if "NAV_WAY" in ln and f" {q.name} " in ln][:12]
        res["trail"] = [[t, *(round(v) for v in p)] for t, p in q.track[::max(1, len(q.track) // 24)]]
        ok = res["t"] is not None and not res["died"]
        sim.check(f"{mover}:{q.ln['name']}{'(weak)' if ok and ([m for m in res['tp'] if m != 'VAULT'] or res['hops']) else ''}", ok, res)
        row.append(f"{q.ln['name']} {'STUCK' if res['t'] is None else round(res['t'])}[{''.join(m[0] for m in res['tp'][:12]) or 'h' * min(4, res['hops'])}]")
        finish(sim, q, mover)
    print(f"== {mover}: " + " | ".join(row), flush=True)
    sim.check(f"mspt:{mover}", None, dict(max=max(b[0] for b in busy), p99=max(b[1] or 0 for b in busy), busy=busy[:12]))
    time.sleep(2)


def crowd(sim, spots, which=(1, 2, 3), n=12):
    """A dozen big searches at the same time."""
    names = [who(f"Many{i}") for i in range(n)]
    for i, name in enumerate(names):
        (x, y, z), _ = spots[which[i % len(which)]]
        sim.rcon(f"player {name} spawn at {x}.5 {y} {z}.5 facing 0 0 in minecraft:overworld in survival")
    sim.wait(lambda: all(m in sim.rcon("list") for m in names), 10)
    time.sleep(10)
    idle, mark = tick99(sim), sim.log_mark()
    for i, name in enumerate(names):
        sim.rcon(f"humanai merchant {name} sim_{name}")
        sim.check(f"asked:{name}", None, sim.rcon(f"humanai walkto {name} {who(f'Goal{which[i % len(which)]}')}"))
    busy = []
    for _ in range(25):
        time.sleep(1)
        busy.append(tick99(sim))
    ways = [ln.split("NAV_WAY ")[1][-40:] for ln in sim.log_lines("NAV_WAY", mark)]
    sim.check("crowd-mspt", len(ways) >= n - 2 and max(b[0] for b in busy) < idle[0] + 8, dict(npcs=n, idle=idle, avg_max=max(b[0] for b in busy), p99_max=max(b[1] or 0 for b in busy), ways=ways, busy=busy))
    for name in names:
        dismiss(sim, name, "W")


def run(sim):
    setup(sim, ((0, 300, 0, 300),))
    sim.player("Watcher", 40.5, 200, 40.5)      # somebody has to be online
    sim.rcon("gamemode spectator Watcher")
    found = []
    for x, z in SPOTS:
        if len(found) == 6:
            break
        top = surface(sim, x, z)
        c = find_cave(sim, x, z, top - 12, max(top - 34, -30))
        if c:
            t = surface(sim, c[0], c[2])
            if 8 <= t - c[1] <= 31:
                found.append((c, t))
                sim.rcon(f"fill {c[0] - 1} {t - 1} {c[2] - 6} {c[0] + 2} {t - 1} {c[2] + 5} stone")
                sim.rcon(f"fill {c[0] - 1} {t} {c[2] - 6} {c[0] + 2} {t + 3} {c[2] + 5} air")
    sim.check("caves", len(found) >= 3, found)
    for i, (c, t) in enumerate(found):
        sim.rcon(f"player {who(f'Goal{i}')} spawn at {c[0]}.5 {t} {c[2]}.5 facing 90 0 in minecraft:overworld in creative")
    time.sleep(3)
    for i in range(len(found)):
        sim.rcon(f"gamemode survival {who(f'Goal{i}')}")
        toughen(sim, who(f"Goal{i}"))
    serial = 0
    for mover in ("W", "C2", "C1", "H", "B2", "B1"):
        sim.rcon(f"humanai companionv2 flag {'false' if mover == 'C1' else 'true'}")
        sim.case(batch, found, mover, serial)
        serial += 10
    sim.case(crowd, found)
