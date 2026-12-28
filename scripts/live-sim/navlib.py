"""Movement lanes: one start, one goal, one obstacle each; many lanes at the same time, once per kind of mover.

Local coordinates: x along the way (start 0), y=0 is feet level on the floor, z across (-3..11, the direct line is z=0).
Movers: W merchant asked with `humanai walkto` (NpcNavigator), C2 companion v2 (NpcNavigator + controller),
C1 companion v1 and H hostile PvP NPC (both HumanPathfinder).
The walls between lanes are barriers, the goal is a fake player that nothing hurts or pushes.
"""

import re
import time

from sim import NUM

Y0, PITCH, SLOTS = 0, 20, 14

POS = re.compile(rf"(\w+) has the following entity data: \[({NUM})d, ({NUM})d, ({NUM})d\]")
HP = re.compile(rf"(\w+) has the following entity data: ({NUM})f")


def lane(name, *blocks, goal=(20, 0, 0), start=(0, 0, 0), limit=35.0, do=None, note="", cells=(), floor="stone"):
    """blocks: "x1 y1 z1 x2 y2 z2 block [mode]" in local coordinates."""
    return dict(name=name, blocks=blocks, goal=goal, start=start, limit=limit, do=do, note=note, cells=cells, floor=floor)


def who(tag):
    """Carpet spells a name like the real account that owns it: only names nobody has keep their spelling."""
    return f"{tag}_zq7x"


class Run:
    """One mover in one slot."""

    REF = (-5, -7, -3, 8, 11)   # x1 y1 z1 y2 z2 of the region that is compared afterwards

    def __init__(self, sim, slot, ln, mover, n):
        self.sim, self.slot, self.ln, self.kind = sim, slot, ln, mover
        self.name, self.goal_name = who(f"{mover}n{n}"), who(f"Goal{slot}")
        self.oz = slot * PITCH
        self.length = max(ln["goal"][0], ln["start"][0]) + 5
        self.track, self.hp_lost, self.hp, self.gone, self.arrived, self.state = [], 0.0, None, None, None, {}

    def w(self, x, y, z):
        return x, y + Y0, z + self.oz

    def xyz(self, x, y, z):
        return "{} {} {}".format(*self.w(x, y, z))

    def fill(self, line):
        p = line.split(" ", 6)
        out = self.sim.rcon(f"fill {self.xyz(*map(int, p[:3]))} {self.xyz(*map(int, p[3:6]))} minecraft:{p[6]}")
        if "Successfully" not in out and "No blocks" not in out:
            self.sim.check(f"build:{self.ln['name']}", False, line + " -> " + out)

    def build(self):
        L, f = self.length, self.fill
        for y in (-24, -10, 4):
            f(f"-7 {y} -4 60 {y + 13} 15 air")
        for box in (f"-6 -23 -4 {L + 1} 12 -4", f"-6 -23 12 {L + 1} 12 15", "-6 -23 -4 -6 12 12",
                    f"{L + 1} -23 -4 {L + 1} 12 12", f"-6 13 -4 {L + 1} 13 12"):
            f(box + " barrier")
        f(f"-5 -23 -3 {L} -1 11 {self.ln['floor']}")
        for line in self.ln["blocks"]:
            f(line)
        g = self.ln["goal"]
        self.sim.rcon(f"tp {self.goal_name} {self.xyz(g[0] + .5, g[1], g[2] + .5)}")

    def snapshot(self):
        x1, y1, z1, y2, z2 = self.REF
        self.sim.rcon(f"clone {self.xyz(x1, y1, z1)} {self.xyz(self.length, y2, z2)} {self.xyz(x1, y1 + 70, z1)}")

    def diff(self, cap=14):
        """Blocks that differ from the state before the run (local coordinates)."""
        x1, y1, z1, y2, z2 = self.REF
        found, todo = [], [((x1, y1, z1), (self.length, y2, z2))]
        while todo and len(found) < cap:
            a, b = todo.pop()
            if "passed" in self.sim.rcon(f"execute if blocks {self.xyz(*a)} {self.xyz(*b)} {self.xyz(a[0], a[1] + 70, a[2])} all"):
                continue
            k = max(range(3), key=lambda i: b[i] - a[i])
            if b[k] == a[k]:
                found.append(a)
                continue
            m = (a[k] + b[k]) // 2
            todo.append((a, tuple(m if i == k else b[i] for i in range(3))))
            todo.append((tuple(m + 1 if i == k else a[i] for i in range(3)), b))
        return found

    def spawn(self):
        s = self.ln["start"]
        self.sim.rcon(f"player {self.name} spawn at {self.xyz(s[0] + .5, s[1], s[2] + .5)} facing -90 0 in minecraft:overworld in survival")

    def enlist(self):
        r, n = self.sim.rcon, self.name
        r(f"tag {n} add mv")
        if self.kind == "W":
            r(f"humanai merchant {n} sim_{n}")
        elif self.kind in ("C1", "C2"):
            r(f"humanai attach {n} KNIGHT COMPANION_FOLLOW")
            r(f"humanai companion {n} {self.goal_name} follow")
        elif self.kind == "H":
            r(f"item replace entity {n} hotbar.0 with iron_sword")
            r(f"humanai attach {n} KNIGHT HOSTILE")
            r(f"humanai testtarget {n} {self.goal_name}")
        self.order()

    def order(self):
        if self.kind == "W":
            self.sim.rcon(f"humanai walkto {self.name} {self.goal_name}")

    def result(self, log):
        a, b = self.ln["start"], self.ln["goal"]
        hops, best, anchor, prev = 0, 0.0, None, None
        for t, p in self.track:
            if self.arrived is not None and t > self.arrived:
                break
            if prev and ((p[0] - prev[1][0]) ** 2 + (p[2] - prev[1][2]) ** 2) ** .5 > 2.2 + 9 * (t - prev[0]):
                hops += 1
            prev = (t, p)
            if anchor is None or max(abs(p[i] - anchor[1][i]) for i in range(3)) > 0.8:
                anchor = (t, p)
            best = max(best, t - anchor[0])
        moves = [m.group(1) for m in (re.search(rf"TELEPORT {self.name} move=(\w+)", ln) for ln in log) if m]
        moves += ["RESCUE" for ln in log if f"NAV_RESCUE {self.name} " in ln]
        return dict(lane=self.ln["name"], mover=self.kind, t=self.arrived, line=round(((b[0] - a[0]) ** 2 + (b[2] - a[2]) ** 2) ** .5, 1),
                    still=round(best, 1), hp=round(self.hp_lost, 1), hops=hops, tp=moves, died=self.gone is not None,
                    end=[round(v, 1) for v in self.track[-1][1]] if self.track else None)


def setup(sim, spots=((-16, 110, 0, SLOTS * PITCH + 32),)):
    r = sim.rcon
    for g in ("spawn_mobs", "advance_time", "advance_weather", "spawn_phantoms", "spawn_wandering_traders", "spawn_patrols"):
        r(f"gamerule {g} false")
    sim.check("gamerules", None, [r("gamerule max_block_modifications 200000"), r("gamerule spawn_mobs")])
    r("time set day")
    r("weather clear")
    r("difficulty easy")
    for x1, x2, z1, z2 in spots:
        for z in range(z1, z2, 128):
            out = r(f"forceload add {x1} {z} {x2} {min(z + 127, z2)}")
    sim.check("forceload", None, out)
    time.sleep(4)


def toughen(sim, g):
    for e in ("resistance", "fire_resistance", "water_breathing"):
        sim.rcon(f"effect give {g} minecraft:{e} infinite 4 true")
    sim.rcon(f"attribute {g} minecraft:knockback_resistance base set 1")


def goals(sim, n):
    for i in range(n):
        sim.rcon(f"player {who(f'Goal{i}')} spawn at 0.5 {Y0 + 1} {i * PITCH + .5} facing 90 0 in minecraft:overworld in creative")
    time.sleep(3)
    for i in range(n):
        sim.rcon(f"gamemode survival {who(f'Goal{i}')}")
        toughen(sim, who(f"Goal{i}"))
    sim.check("goals", None, sim.rcon("list"))


def poll(sim, runs, t0):
    now = round(time.time() - t0, 2)
    pos = {m[0]: tuple(map(float, m[1:])) for m in POS.findall(sim.rcon("execute as @a[tag=mv] run data get entity @s Pos"))}
    hp = {m[0]: float(m[1]) for m in HP.findall(sim.rcon("execute as @a[tag=mv] run data get entity @s Health"))}
    for q in runs:
        if q.name not in pos:
            if q.track and q.gone is None and q.arrived is None:
                q.gone = now
            continue
        x, y, z = pos[q.name]
        p = (x, y - Y0, z - q.oz)
        q.track.append((now, p))
        h = hp.get(q.name)
        if h is not None:
            if q.hp is not None and h < q.hp and q.arrived is None:
                q.hp_lost += q.hp - h
            q.hp = h
        g = q.ln["goal"]
        if q.arrived is None and ((p[0] - g[0] - .5) ** 2 + (p[2] - g[2] - .5) ** 2) ** .5 <= 4.6 and abs(p[1] - g[1]) <= 1.7:
            q.arrived = now
    return now


def dismiss(sim, name, mover):
    sim.rcon(f"humanai unmerchant {name}" if mover == "W" else f"humanai detach {name}")
    sim.rcon(f"player {name} kill")


def run_batch(sim, batch, mover, serial):
    runs = [Run(sim, i, ln, mover, serial + i) for i, ln in enumerate(batch)]
    for q in runs:
        q.build()
    for kind in ("item", "oak_boat", "minecart"):
        sim.rcon(f"kill @e[type={kind}]")
    for q in runs:
        q.snapshot()
    for q in runs:
        q.spawn()
    sim.wait(lambda: all(q.name in sim.rcon("list") for q in runs), 10)
    time.sleep(0.7)
    mark = sim.log_mark()
    for q in runs:
        q.enlist()
    t0, last, mspt = time.time(), 0.0, []
    limit = max(q.ln["limit"] for q in runs)
    while True:
        now = poll(sim, runs, t0)
        for q in runs:
            if q.ln["do"] and q.track and q.arrived is None and q.gone is None:
                q.ln["do"](q, now, q.track[-1][1])
        if now - last > 4:
            last = now
            mspt.append(sim.mspt())
            for q in runs:   # a request lives 15 s; asking earlier would restart its stuck counters
                if q.arrived is None and q.gone is None and now - q.state.get("asked", 0) > 14:
                    q.state["asked"] = now
                    q.order()
        if now > limit or all(q.arrived is not None or q.gone is not None for q in runs):
            break
        time.sleep(0.12)
    log = sim.log_lines("[MC1-HUMAN-AI]", mark)
    out = []
    for q in runs:
        res = q.result(log)
        if q.ln["cells"]:
            res["cells"] = [f"{c}={'kept' if sim.is_block(*q.w(*c[:3]), c[3]) else 'GONE'}" for c in q.ln["cells"]]
        if q.ln["cells"] or q.ln["do"] or res["t"] is None:
            res["diff"] = q.diff()
        if res["t"] is None:
            res["last"] = [[t, *(round(v, 1) for v in p)] for t, p in q.track[::2][:30] + q.track[60::max(1, len(q.track) // 12)]]
        out.append(res)
        ok = res["t"] is not None and not res["died"]
        sim.check(f"{mover}:{q.ln['name']}{'(weak)' if ok and (res['tp'] or res['hops']) else ''}", ok, res)
        if q.gone is None:
            dismiss(sim, q.name, mover)
    sim.check(f"mspt:{mover}:{serial}", None, mspt)
    time.sleep(0.8)
    return out


def run_lanes(sim, lanes, movers=("W", "C2", "C1", "H")):
    setup(sim)
    goals(sim, SLOTS)
    serial, table = 0, {}
    for mover in movers:
        sim.rcon(f"humanai companionv2 flag {'false' if mover == 'C1' else 'true'}")
        todo = sorted(lanes, key=lambda ln: ln["limit"])
        for i in range(0, len(todo), SLOTS):
            for res in run_batch(sim, todo[i:i + SLOTS], mover, serial):
                table.setdefault(res["lane"], {})[mover] = res
            serial += SLOTS
    print("\n== table: seconds (longest standstill) hp lost, * = blink/vault/rescue, STUCK, DEAD")
    for name, row in table.items():
        cells = []
        for m, r in row.items():
            t = "DEAD" if r["died"] else ("STUCK" if r["t"] is None else f"{r['t']:.0f}s")
            star = "*" * min(3, len(r["tp"]) or r["hops"])
            cells.append(f"{m} {t}{star} ({r['still']:.0f}) -{r['hp']:.0f}hp")
        print(f"{name:22s} | " + " | ".join(f"{c:24s}" for c in cells), flush=True)
