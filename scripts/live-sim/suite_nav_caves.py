"""NPCs down in caves, with somebody waiting for them on the surface: a way out that first leads away, no way out, open shafts, a floor that gives way.

Every lot is a block of stone with one cave in it; the surface is y=0 (feet), the goal stands above the cave.
Movers as in navlib, and Bram on the way to a pile of dirt he has to clear, under his old (B1) and his new (B2) contract.
R is a wayfarer who fell far below his home.
"""

import re
import time

from navlib import Run, dismiss, poll, setup, toughen, who

LOT, X1, X2, Z2, LOW = 48, -8, 50, 40, -34
COPY = 112          # where the untouched copy of a lot stands, along x
GOAL, HIGH = (8, 0, 8), 12


def room(d, x1=2, z1=3, x2=14, z2=13, h=4):
    return f"{x1} {-d} {z1} {x2} {h - 1 - d} {z2} air"


def tube(*pts):
    """A tunnel 2 wide and 3 high (4 above a step) through these floor cells: level along one axis, or one up per block."""
    out, a = [], pts[0]
    for b in pts[1:]:
        n = max(abs(b[i] - a[i]) for i in range(3))
        flat = a[1] == b[1]
        for k in range(1 if flat else n + 1):
            p = a if flat else tuple(a[i] + (b[i] - a[i]) * k // n for i in range(3))
            q = b if flat else p
            lo, hi = [min(p[i], q[i]) for i in range(3)], [max(p[i], q[i]) for i in range(3)]
            out.append(f"{lo[0]} {lo[1]} {lo[2]} {hi[0]} {hi[1] + (2 if flat else 3)} {hi[2] + 1} air")
        a = b
    return out


def cave(name, *blocks, start, goal=GOAL, limit=75.0, do=None):
    return dict(name=name, blocks=blocks, start=start, goal=goal, limit=limit, do=do, cells=(), note="", floor="stone")


def collapse(q, t, p):
    """The ground gives way under the walking NPC."""
    if not q.state.get("done") and p[0] >= 13:
        q.state["done"] = True
        x, z = round(p[0] - .5), round(p[2] - .5)
        q.fill(f"{x - 1} -4 {z - 1} {x + 2} -1 {z + 1} air")
    if q.state.get("done") and p[1] < -5:
        q.state["fell"] = True


MID = (8, 0, 20)     # above the wide halls: more cells than the short search looks at
CAVES = [
    cave("cave8_small", room(8), *tube((15, -8, 8), (30, -8, 8), (38, 0, 8)), start=(5, -8, 5)),
    cave("cave8", room(8, -6, 2, 24, 38), *tube((25, -8, 30), (28, -8, 30), (36, 0, 30)), start=(5, -8, 17), goal=MID),
    cave("cave15", room(15, -6, 2, 24, 38), *tube((25, -15, 28), (34, -15, 28), (34, -15, 22), (19, 0, 22)), start=(5, -15, 17), goal=MID),
    cave("cave30", room(30, -6, 2, 24, 38), *tube((25, -30, 22), (30, -30, 22), (44, -16, 22), (44, -16, 27), (32, -4, 27), (32, -4, 32), (42, -4, 32), (46, 0, 32)),
         start=(5, -30, 17), goal=MID, limit=90),
    cave("sealed12", room(12), start=(5, -12, 5), limit=45),
    cave("sealed25", room(25, -6, 2, 24, 38), start=(5, -25, 17), goal=MID, limit=45),
    cave("shaft10", "19 -10 7 21 -1 9 air", start=(20, -10, 8), limit=60),
    cave("shaft20", "19 -20 7 21 -1 9 air", start=(20, -20, 8), limit=60),
    cave("hall12_hole", room(12, 2, 2, 22, 21, 6), "17 -6 15 20 -1 18 air", start=(5, -12, 5), limit=60),
    cave("floor_gives_way", room(8, -5, 3, 24, 38), *tube((25, -8, 34), (28, -8, 34), (36, 0, 34)), start=(0, 0, 20), goal=(26, 0, 20), do=collapse),
]


class Lot(Run):
    def __init__(self, sim, slot, ln, mover, n):
        super().__init__(sim, slot, ln, mover, n)
        self.oz = slot * LOT

    def make(self):
        f = self.fill
        f(f"{X1} {LOW} 0 {X2} -1 {Z2} stone")
        for box in (f"{X1} 0 0 {X2} 9 0", f"{X1} 0 {Z2} {X2} 9 {Z2}", f"{X1} 0 0 {X1} 9 {Z2}", f"{X2} 0 0 {X2} 9 {Z2}"):
            f(box + " barrier")
        for line in self.ln["blocks"]:
            f(line)
        self.rcon_clone(0, COPY)

    def rcon_clone(self, a, b):
        x1, y1, z1 = self.w(X1 + a, LOW, 0)
        x2, y2, z2 = self.w(X2 + a, HIGH, Z2)
        x3, _, _ = self.w(X1 + b, 0, 0)
        out = self.sim.rcon(f"clone {x1} {y1} {z1} {x2} {y2} {z2} {x3} {y1} {z1}")
        if "Successfully" not in out and "No blocks" not in out:
            self.sim.check(f"clone:{self.ln['name']}", False, out)

    def enlist(self):
        if self.kind != "R":
            return super().enlist()
        # A wayfarer whose home is on the surface, and who is down here now
        g, s = self.ln["goal"], self.ln["start"]
        r, n = self.sim.rcon, self.name
        r(f"tag {n} add mv")
        r(f"tp {n} {self.xyz(g[0] + .5, g[1], g[2] + 2.5)}")
        r(f"humanai attach {n} KNIGHT PATROL")
        r(f"tp {n} {self.xyz(s[0] + .5, s[1], s[2] + .5)}")

    def restore(self):
        self.rcon_clone(COPY, 0)
        g = self.ln["goal"]
        self.sim.rcon(f"tp {self.goal_name} {self.xyz(g[0] + .5, g[1], g[2] + .5)}")

    def changed(self, cap=10):
        """Blocks that are not as before (local coordinates)."""
        found, todo = [], [((X1, LOW, 0), (X2, HIGH, Z2))]
        while todo and len(found) < cap:
            a, b = todo.pop()
            size = (b[0] - a[0] + 1) * (b[1] - a[1] + 1) * (b[2] - a[2] + 1)
            if size <= 32000 and "passed" in self.sim.rcon(f"execute if blocks {self.xyz(*a)} {self.xyz(*b)} {self.xyz(a[0] + COPY, a[1], a[2])} all"):
                continue
            if size == 1:
                found.append(a)
                continue
            k = max(range(3), key=lambda i: b[i] - a[i])
            m = (a[k] + b[k]) // 2
            todo.append((a, tuple(m if i == k else b[i] for i in range(3))))
            todo.append((tuple(m + 1 if i == k else a[i] for i in range(3)), b))
        return found


def bram_job(sim, q):
    """A pile of dirt at the goal and a chest for it; q arrives when the pile is gone."""
    r, (gx, gy, gz) = sim.rcon, q.ln["goal"]
    q.fill(f"{gx} {gy} {gz} {gx + 1} {gy + 1} {gz + 1} dirt")
    q.fill(f"{gx} {gy} {gz + 4} {gx} {gy} {gz + 4} chest")
    for x, y, z, which in ((gx + .5, gy - 1, gz + .5, "pos1"), (gx + 1.5, gy + 1, gz + 1.5, "pos2")):
        r(f"tp {q.goal_name} {q.xyz(x, y, z)}")
        r(f"humanai builder marker {q.goal_name} {which}")
    r(f"tp {q.goal_name} {q.xyz(gx + .5, gy, gz - 5 + .5)}")
    q.state["start"] = r(f"humanai builder start {q.name} {q.goal_name} flatten grandmaster none north")[:90]


def cleared(sim, q):
    gx, gy, gz = q.ln["goal"]
    return "passed" in sim.rcon("execute " + " ".join(f"unless block {q.xyz(gx + a, gy + b, gz + c)} dirt" for a in (0, 1) for b in (0, 1) for c in (0, 1)))


def tick99(sim):
    out = sim.rcon("tick query")
    got = [re.search(p, out) for p in (r"Average time per tick: ([\d.]+)", r"P99: ([\d.]+)")]
    return [float(m[1]) if m else None for m in got]


def finish(sim, q, mover):
    if mover in ("B1", "B2"):
        sim.rcon(f"humanai builder cancel {q.name}")
        sim.rcon(f"player {q.name} kill")
    else:
        dismiss(sim, q.name, mover)


def batch(sim, lots, mover, serial, table):
    bram = mover in ("B1", "B2")
    runs = [Lot(sim, i, ln, mover, serial + i) for i, ln in enumerate(lots)]
    for q in runs:
        q.restore()
    for kind in ("item", "oak_boat", "horse"):
        sim.rcon(f"kill @e[type={kind}]")
    if bram:
        sim.rcon(f"humanai builder flag {'true' if mover == 'B2' else 'false'}")
    for q in runs:
        q.spawn()
    sim.wait(lambda: all(q.name in sim.rcon("list") for q in runs), 10)
    time.sleep(1)
    mark, idle = sim.log_mark(), sim.mspt()
    for q in runs:
        if bram:
            sim.rcon(f"tag {q.name} add mv")
            bram_job(sim, q)
        else:
            q.enlist()
    t0, last, busy = time.time(), 0.0, []
    while True:
        now = poll(sim, runs, t0)
        for q in runs:
            if bram:
                if q.arrived is not None and not q.state.get("dug"):
                    q.arrived = None                # near the pile is not enough
                if q.arrived is None and q.track and q.track[-1][1][1] > -4 and cleared(sim, q):
                    q.arrived, q.state["dug"] = now, True
            if mover == "R" and q.arrived is None and now > 3 and q.track and q.track[-1][1][1] > -1:
                q.arrived = now                     # up again is all he wants
            if q.ln["do"] and q.track and q.arrived is None and q.gone is None:
                q.ln["do"](q, now, q.track[-1][1])
        if now - last > 2:
            last = now
            busy.append(tick99(sim))
            for q in runs:
                if q.arrived is None and q.gone is None and now - q.state.get("asked", 0) > 14:
                    q.state["asked"] = now
                    q.order()
        if all(q.arrived is not None or q.gone is not None or now > q.ln["limit"] for q in runs):
            break
        time.sleep(0.1)
    log = sim.log_lines("[MC1-HUMAN-AI]", mark)
    ends = {q.name: sim.pos(q.name) for q in runs}
    for q in runs:
        finish(sim, q, mover)
    time.sleep(14)          # temporary blocks go away by themselves
    for q in runs:
        res = q.result(log)
        res["from_y"], res["way"] = q.ln["start"][1], [ln.split("[MC1-HUMAN-AI] ")[1][:90] for ln in log if "NAV_WAY" in ln and f" {q.name} " in ln][:12]
        if q.ln["do"]:
            res["fell"] = q.state.get("fell", False)
        if bram:
            gx, _, gz = q.ln["goal"]
            q.fill(f"{gx} 0 {gz} {gx + 1} 1 {gz + 4} air")
            res["start"] = q.state["start"]
        if not q.ln["do"]:
            res["left_behind"] = q.changed()
        res["trail"] = [[t, *(round(v) for v in p)] for t, p in q.track[::max(1, len(q.track) // 24)]]
        res["end"] = ends[q.name] and [round(ends[q.name][0], 1), round(ends[q.name][1], 1), round(ends[q.name][2] - q.oz, 1)]
        ok = res["t"] is not None and not res["died"]
        moved = [m for m in res["tp"] if m != "VAULT"]
        sim.check(f"{mover}:{q.ln['name']}{'(weak)' if ok and (moved or res['hops']) else ''}", ok, res)
        table.setdefault(q.ln["name"], {})[mover] = res
    avg, p99 = [b[0] for b in busy if b[0]], [b[1] for b in busy if b[1]]
    sim.check(f"mspt:{mover}", None, dict(npcs=len(runs), idle=idle, busy_max=max(avg, default=None), p99_max=max(p99, default=None), busy=busy[:25]))


def show(table, movers):
    print("\n== seconds, teleports in brackets (T blink, V vault, R rescue, h warp seen from outside), hp lost; STUCK, DEAD")
    for name, row in table.items():
        cells = []
        for m in movers:
            r = row.get(m)
            if r:
                t = "DEAD" if r["died"] else ("STUCK" if r["t"] is None else f"{r['t']:.0f}s")
                tp = "".join("R" if x == "RESCUE" else "V" if x == "VAULT" else "T" for x in r["tp"][:12]) or "h" * min(4, r["hops"])
                cells.append(f"{m} {t}[{tp}] -{r['hp']:.0f}")
        print(f"{name:18s} | " + " | ".join(f"{c:20s}" for c in cells), flush=True)


def crowd(sim, n=12):
    """A dozen at once, all of them down in caves with and without a way out."""
    lots = [ln for ln in CAVES if not ln["do"]]
    runs = [Lot(sim, i % len(lots), lots[i % len(lots)], "W", 900 + i) for i in range(n)]
    for q in runs[:len(lots)]:
        q.restore()
    for i, q in enumerate(runs):
        q.spawn()
    sim.wait(lambda: all(q.name in sim.rcon("list") for q in runs), 10)
    time.sleep(8)
    idle = tick99(sim)
    for q in runs:
        q.enlist()
    busy = []
    for _ in range(28):
        time.sleep(1)
        busy.append(tick99(sim))
    sim.check("crowd-mspt", max(b[0] for b in busy) < idle[0] + 8, dict(npcs=n, idle=idle, avg_max=max(b[0] for b in busy), p99_max=max(b[1] or 0 for b in busy), busy=busy))
    for q in runs:
        dismiss(sim, q.name, "W")


def run(sim, movers=("W", "R", "C2", "C1", "H", "B2", "B1")):
    n = len(CAVES)
    setup(sim, ((X1, X2 + COPY, 0, n * LOT),))
    for i, ln in enumerate(CAVES):
        q = Lot(sim, i, ln, "W", 0)
        q.make()
        sim.rcon(f"player {q.goal_name} spawn at {q.xyz(8, 0, 8)} facing 90 0 in minecraft:overworld in creative")
    time.sleep(3)
    for i in range(n):
        g = who(f"Goal{i}")
        sim.rcon(f"gamemode survival {g}")
        toughen(sim, g)
    serial, table = 0, {}
    for mover in movers:
        sim.rcon(f"humanai companionv2 flag {'false' if mover == 'C1' else 'true'}")
        sim.case(batch, [ln for ln in CAVES if mover != "R" or not ln["do"]], mover, serial, table)
        serial += n
        show(table, movers)
    sim.case(crowd)
