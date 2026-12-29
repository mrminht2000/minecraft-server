"""Bram builds a whole design as an operator's free job. It has to be complete, and he may stand still nowhere."""

import re
import time

from suite_opfree import hired
from worklib import G, calm, ground, merchants, stand


def status(sim):
    m = re.search(r" (\d+)/(\d+)", sim.rcon("humanai builder status Bram"))
    return (int(m[1]), int(m[2])) if m else None


def build(sim, design, rot="north", *, size=(60, 60), hill=False, limit=2400, times=10, first=True):
    if first:
        calm(sim)
        ground(sim, -40, -40, 50 + size[0], 50 + size[1], 4)
        op = merchants(sim)
        hired(sim, op, "op")
    else:
        op = next(p for p in sim.players if p.name == "SimOp")
    if hill:  # uneven ground with trees in the way
        for i in range(6):
            sim.rcon(f"fill {34 + i * 9} {G} {30 + i * 3} {40 + i * 9} {G + i % 3} {40 + i * 2} grass_block")
            sim.rcon(f"place feature minecraft:oak {38 + i * 9} {G + i % 3 + 1} {36 + i * 2}")
    stand(sim, op, 30.5, G, 28.5)
    sim.rcon("humanai builder marker SimOp floor1")
    stand(sim, op, 22.5, G, 20.5)
    mark, done0 = len(sim.log_lines("BUILDER_STALLED")), len(sim.log_lines("BUILDER_DONE"))
    got = sim.rcon(f"humanai builder start Bram SimOp blueprint grandmaster {design} {rot} free 0")
    sim.check(f"{design}-started", "STARTED" in got, got)
    end, g, last, track = time.time() + limit, sim.game_sec(), None, []
    with sim.fast(times):
        while time.time() < end and len(sim.log_lines("BUILDER_DONE")) == done0:
            now = status(sim)
            if now and now != last:
                last, since = now, sim.game_sec()
            elif last and sim.game_sec() - since > 400:
                track.append([now, sim.pos("Bram")])
                break
            time.sleep(1.5)
    sec = round(sim.game_sec() - g)
    done = sim.log_lines("BUILDER_DONE")[done0:]
    stalls = [ln.split("BUILDER_STALLED")[1] for ln in sim.log_lines("BUILDER_STALLED")[mark:]]
    sim.check(f"{design}-built", bool(done), {"last": last, "stands": track, "game_sec": sec, "stalls": stalls[-3:]})
    how = {k: len(sim.log_lines(k)) for k in ("BUILDER_PERCH", "BUILDER_REACHED_OVER", "BUILDER_STALLED", "BUILDER_NAV_BLINK")}
    sim.check(f"{design}-how", None, [how, {"game_sec": sec, "blocks": last and last[1]}, sim.log_lines("BUILDER_REACHED_OVER")[:4]])
    sim.check(f"{design}-never-stands-long", len(stalls) <= 3 and how["BUILDER_REACHED_OVER"] <= 3, stalls[:8])
    left = sim.count("@e[type=item,nbt={Item:{id:\"minecraft:scaffolding\"}}]")
    sim.check(f"{design}-no-scaffold-items", left == 0, left)
    again = sim.rcon(f"humanai builder estimate SimOp blueprint {design} {rot}")
    m = re.search(r"ops=(\d+)", again)  # leaves fall, vines and grass grow, water runs, fences join: a few may differ
    sim.check(f"{design}-complete", "nothing_to_do" in again or bool(m and last and int(m[1]) <= max(20, last[1] * 0.03)), again[:400])
