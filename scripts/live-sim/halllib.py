"""Bram builds the Old Trading Hall as an operator's free job; where he stands still is written down."""

import re
import time

from suite_opfree import hired
from worklib import G, calm, ground, merchants, stand


def progress(sim):
    m = re.search(r" (\d+)/(\d+)", sim.rcon("humanai builder status Bram"))
    return (int(m[1]), int(m[2])) if m else None


def build(sim, rot, hill=False, limit=1500):
    calm(sim)
    ground(sim, -40, -40, 120, 120, 4)
    op = merchants(sim)
    hired(sim, op, "op")
    if hill:  # uneven ground with trees in the way
        for i in range(6):
            sim.rcon(f"fill {34 + i * 9} {G} {30 + i * 3} {40 + i * 9} {G + i % 3} {40 + i * 2} grass_block")
            sim.rcon(f"place feature minecraft:oak {38 + i * 9} {G + i % 3 + 1} {36 + i * 2}")
    stand(sim, op, 30.5, G, 28.5)
    sim.rcon("humanai builder marker SimOp floor1")
    stand(sim, op, 22.5, G, 20.5)
    got = sim.rcon(f"humanai builder start Bram SimOp blueprint grandmaster old_trading_hall {rot} free 0")
    sim.check("started", "STARTED" in got, got)
    end, last, since, track = time.time() + limit, None, time.time(), []
    with sim.fast(4):
        while time.time() < end:
            now = progress(sim)
            if now is None and sim.log_lines("BUILDER_DONE"):  # an answer may be garbled: the log decides
                break
            if now and now != last:
                last, since = now, time.time()
            elif time.time() - since > 60:  # four minutes of the game
                track.append([now, sim.pos("Bram")])
                break
            time.sleep(1)
    left = sim.count("@e[type=item,nbt={Item:{id:\"minecraft:scaffolding\"}}]")
    sim.check("no-scaffold-items", left == 0, left)
    log = {k: len(sim.log_lines(k)) for k in ("BUILDER_PERCH", "BUILDER_REACHED_OVER", "BUILDER_SCAFFOLD", "NAV_BLINK")}
    sim.check("how", None, [log, sim.log_lines("BUILDER_REACHED_OVER")[:5]])
    again = sim.rcon(f"humanai builder estimate SimOp blueprint old_trading_hall {rot}")
    m = re.search(r"ops=(\d+)", again)  # vines and grass grow, water dries: a handful may differ
    sim.check("complete", "nothing_to_do" in again or bool(m and int(m[1]) < 150), again[:300])
    stalls = [ln.split("BUILDER_STALLED")[1] for ln in sim.log_lines("BUILDER_STALLED")]
    sim.check("built", bool(sim.log_lines("BUILDER_DONE")), {"last": last, "stands": track, "stalls": stalls[-6:], "count": len(stalls)})
    sim.check("no-long-stop", not any(int(re.search(r"sec=(\d+)", s)[1]) >= 59 for s in stalls), stalls[:12])
