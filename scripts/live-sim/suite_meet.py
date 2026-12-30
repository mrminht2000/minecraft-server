"""Do outlaws who appear by themselves really meet the player? One walks across the land, one stays at a place, one glides.
The wait is one minute instead of twenty; nobody calls an NPC."""

import json
import math
import re
import time

from fighter import Eyes, LogTail
from duel import FLOOR, enter, prepare, rcon


class Lane:
    dim = "overworld"

    def __init__(self, x, z):
        self.x, self.y, self.z = x, FLOOR, z


class Walks:
    """Straight on, with a turn now and then; stops for whoever speaks to him or fights him."""

    def __init__(self, eyes):
        self.n, self.yaw, self.eyes, self.stop = 0, 0.0, eyes, False

    def __call__(self, me):
        self.n += 1
        if self.n % 700 == 0:
            self.yaw += 0.7
        me.look_at(me.pos[0] + 9 * math.cos(self.yaw), me.pos[1] + 1.6, me.pos[2] + 9 * math.sin(self.yaw))
        me.move = (0.0, 0.0, False, False) if self.stop else (1.0, 0.0, False, self.n % 400 < 200)


def run(sim):
    prepare(sim)
    rc, eyes, log = rcon(), Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    people = {}
    for name, x, z in (("Wanda", 0, 0), ("Stan", 0, 3000), ("Gil", 6000, 0)):
        rc(f"forceload add {x - 32} {z - 32} {x + 32} {z + 32}")
        time.sleep(1.5)
        p = enter(sim, rc, Lane(x, z), name)
        rc(f"effect give {name} resistance infinite 4 true")
        rc(f"effect give {name} regeneration infinite 2 true")
        people[name] = p
    rc(f"spawnpoint Stan 5 {FLOOR} 3005")
    bed = rc("data get entity Stan respawn")
    sim.check("bed-is-read", bool(re.search(r"pos: \[I; 5, \d+, 3005\]", bed)) and 'dimension: "minecraft:overworld"' in bed, bed)
    people["Wanda"].brain = Walks(eyes)
    people["Gil"].floor = None
    seen, t0, gx, asked, track = {}, time.time(), 6000.0, 0.0, []
    while time.time() - t0 < 640:
        time.sleep(0.5)
        now = time.time()
        gx += 10.0          # twenty blocks a second
        if now - asked > 40:
            asked = now
            people["Wanda"].say("!npc pvp")
            track.append([round(now - t0), [round(v) for v in people["Wanda"].pos], sim.pos("Wanda"), rc("humanai activity Wanda")])
        if int(now) % 2 == 0:
            rc(f"tp Gil {gx:.0f} 150 0")
        people["Stan"].look_at(people["Stan"].pos[0] + 5 * math.cos(now / 20), FLOOR + 1.6, 3000 + 5 * math.sin(now / 20))   # not AFK
        people["Stan"].move = (0.6, 0.0, False, False) if int(now) % 9 == 0 else (0.0, 0.0, False, False)
        for ts, ln in list(log.lines):
            if m := re.search(r"QUARRY|ATTACHED (\w+) style=\w+ stance=WARNING", ln):
                if m[1]:
                    seen.setdefault((m[1], round(ts)), {"at": ts})
        for name, p in people.items():
            for ts, line in list(p.heard):
                m = re.match(r"\[\S+ ([^\]]+?) \u2192 @" + name + r"\]", line)
                if not m:
                    continue
                for (bot, _), row in seen.items():
                    if bot in m[1] and row["at"] <= ts < row["at"] + 200 and "met" not in row:
                        row.update(met=name, after=round(ts - row["at"], 1), said=line[-90:])
        for (bot, _), row in list(seen.items()):
            if "met" in row and "end" not in row:
                if row["met"] == "Wanda":
                    people["Wanda"].brain.stop = now - row["at"] - row["after"] < 45
                if log.since(row["at"], f"STANCE {bot} -> HOSTILE"):
                    row["fight"] = True
                if row.get("fight") or now - row["at"] - row["after"] > 60:
                    row["end"] = True
                    people["Wanda"].brain.stop = False if row["met"] == "Wanda" else people["Wanda"].brain.stop
                    rc(f"humanai detach {bot}")
                    rc(f"player {bot} kill")
    rows = [{"bot": b, **{k: v for k, v in r.items() if k != "at"}, "t": round(r["at"] - t0)} for (b, _), r in sorted(seen.items(), key=lambda kv: kv[1]["at"])]
    (sim.out / "meet.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    old = [r for r in rows if r["t"] < 560 and r["bot"] != "Rowan"]
    met = [r for r in old if "met" in r]
    sim.check("walker", None, {"track": track, "told": [m for _, m in people["Wanda"].heard if "outlaw" in m or "lone" in m or "prowl" in m]})
    sim.check("outlaws-came", len(old) >= 4, rows)
    sim.check("nearly-all-meet-somebody", len(met) >= 0.7 * len(old), {"came": len(old), "met": len(met), "seconds": [r["after"] for r in met]})
    sim.check("the-walker-meets-some", sum(r.get("met") == "Wanda" for r in met) >= 2, [r.get("met") for r in met])
    sim.check("the-one-who-stays-too", sum(r.get("met") == "Stan" for r in met) >= 2, [r.get("met") for r in met])
    sim.check("nobody-comes-for-the-glider", not any(r.get("met") == "Gil" for r in rows), [r.get("met") for r in rows])
    sim.check("who-stays-close-is-fought", sum(bool(r.get("fight")) for r in met) >= 2, [(r["bot"], r.get("fight")) for r in met])
    sim.check("errors", not sim.log_lines("Tick error"), sim.log_lines("Tick error")[:3])
