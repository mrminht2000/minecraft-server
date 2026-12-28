"""Wandering traders and patrols choose a random player: do NPCs take them away from the only real one?"""

import re
import time

from fighter import Fighter


def run(sim):
    rc = sim.rcon
    rc("gamerule spawn_mobs true")
    rc("difficulty normal")
    p = Fighter("Solo", sim.packets).join()
    sim.players.append(p)
    rc("tp Solo 0 -60 0")
    rc("effect give Solo minecraft:resistance infinite 255 true")
    rc("effect give Solo minecraft:saturation infinite 1 true")
    for i in range(4):
        sim.npc(f"Np{i:02d}", 700 * (i + 1), -60, 0)
        rc(f"effect give Np{i:02d} minecraft:resistance infinite 255 true")
        rc(f"humanai attach Np{i:02d} swordsman patrol")
    seen: dict[str, tuple] = {}
    t0, ticks = time.time(), 0
    while time.time() - t0 < 24 * 60:
        rc("time add 0")
        rc("tick sprint 6000")
        ticks += 6000
        while "sprint" in rc("tick query").lower():
            time.sleep(0.3)
        for kind in ("wandering_trader", "pillager"):
            for u, x in re.findall(r"\[I; (-?\d+, -?\d+, -?\d+, -?\d+)\]()", rc(f"execute as @e[type={kind}] run data get entity @s UUID")):
                if u not in seen:
                    ids = u.split(", ")
                    pos = re.search(r"\[(-?[\d.]+)d", rc(f"data get entity {uid(ids)} Pos"))
                    seen[u] = (kind, float(pos[1]) if pos else None, ticks)
                    rc(f"kill {uid(ids)}")
        rc("kill @e[type=!player]")
    out = {}
    for kind, x, _ in seen.values():
        who = "gone" if x is None else "Solo" if abs(x) < 300 else "NPC"
        out[f"{kind} near {who}"] = out.get(f"{kind} near {who}", 0) + 1
    sim.check("who counts as away from the keyboard", None, [rc("list"), sim.log_lines("AFK")[-6:]])
    sim.check("events", None, {"days": ticks / 24000, **out})


def uid(ids):
    import struct
    import uuid
    return uuid.UUID(bytes=struct.pack(">4i", *map(int, ids)))
