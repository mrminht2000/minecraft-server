"""An NPC on fire puts it out with a bucket. The water is only shown: nothing in the world may change, on foot or on a horse."""

import re
import time

from duel import Lane, call_npc, enter, prepare, rcon
from fighter import Eyes, LogTail, dress

THINGS = ("water", "oak_planks", "cobweb", "powder_snow", "fire", "lava", "snow")


def real(rc, lane) -> dict:
    """Blocks that are really there, four high around the lane. Counted on a copy deep in the stone: nothing here is touched."""
    out, here = {}, f"execute in minecraft:{lane.dim} run "
    x, y, z = lane.x - 14, lane.y, lane.z - 14
    for what in THINGS:
        rc(f"{here}fill {x} 20 {z} {x + 28} 23 {z + 28} minecraft:stone")
        m = re.search(r"cloned (\d+)", rc(f"{here}clone {x} {y} {z} {x + 28} {y + 3} {z + 28} {x} 20 {z} filtered minecraft:{what}"))
        if m:
            out[what] = int(m[1])
    return out


def ride(sim, rc, eyes, log, i: int, npc: str, burn: bool, bucket: bool) -> None:
    lane, me = Lane(i, "overworld"), f"Rw{i}{int(burn)}"
    lane.build(rc)
    p = enter(sim, rc, lane, me)
    dress(rc, me, "netherite")
    rc(f"effect give {me} resistance infinite 4 true")
    bot = call_npc(sim, rc, eyes, p, npc, lane)
    if not bot:
        sim.check(f"{npc}", False, "no spawn")
        return
    time.sleep(1)
    rc(f"clear {bot} minecraft:water_bucket")
    if bucket:
        rc(f"item replace entity {bot} hotbar.7 with minecraft:water_bucket")
    rc(f"humanai stance {bot} hostile {me}")
    t0, falls, saw, burnt, burning = time.time(), [], [], 0, []
    while time.time() - t0 < 40:
        time.sleep(0.5)
        rc(f"effect give {bot} minecraft:instant_health 1 3 true")
        m = re.search(r"data: (-?[\d.]+(?:E-?\d+)?)", rc(f"data get entity {bot} fall_distance"))
        riding = "[" in rc(f"execute as {bot} on vehicle run data get entity @s Pos")
        fire = re.search(r"data: (-?\d+)s", rc(f"data get entity {bot} Fire"))
        burning.append(bool(fire and int(fire[1]) > 0))
        falls.append((round(float(m[1]), 1) if m else None, riding))
        if burn and time.time() - t0 > 10 + 12 * burnt:
            burnt += 1
            rc(f"execute at {bot} run summon minecraft:small_fireball ~ ~2.5 ~ {{Motion:[0.0,-1.0,0.0]}}")
        found = real(rc, lane)
        if found:
            saw.append((round(time.time() - t0, 1), found))
    rc(f"humanai detach {bot}")
    rc(f"player {bot} kill")
    time.sleep(16)
    left = real(rc, lane)
    high = max((f for f, r in falls if f is not None and r), default=None)
    sim.check(f"{npc} burn={burn}: nothing stays", not left, left)
    sim.check(f"{npc} burn={burn}: no real water", not any("water" in found for _, found in saw), saw[:3])
    if burn:
        sim.check("the-fire-goes-out" if bucket else "without-a-bucket-he-burns", sum(burning) <= 2 if bucket else sum(burning) > 5, sum(burning))
    sim.check(f"{npc} burn={burn}: seen", None, {"fall_distance_in_the_saddle": high, "riding": sum(r for _, r in falls), "of": len(falls),
                                                 "times_with_blocks": len(saw), "first": saw[:6], "last": saw[-1:]})
    p.leave()


def run(sim):
    prepare(sim)
    rc, eyes, log = rcon(), Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    for i, (npc, burn) in enumerate((("bjorn", False), ("bjorn", True), ("kaelen", False), ("bjorn", True)), 1):
        sim.case(lambda s, *a: ride(s, *a), rc, eyes, log, i, npc, burn, i != 4)
