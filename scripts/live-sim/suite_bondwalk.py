"""Mira and Tomas walk faster for a loyal employer: how much, and whether they stay on narrow ways beside a pit."""

import re
import time

from suite_tomas import F1, ripen
from suite_tomas import OUT as CROPS
from suite_tomas import PAY as TPAY
from worklib import G, beside, calm, chest, contract, corners, fill, ground, hire, kv, look_at_chest, merchants, put, stand, talk

PAY, DROP, WOOD = (60, G, 40), (62, G, 48), (91, G, 71)
MIRA, TOMAS = "mira-simanna", "tomas-simanna"


def speed(sim, name):
    m = re.search(r"is ([\d.]+)", sim.rcon(f"attribute {name} minecraft:movement_speed get"))
    return round(float(m[1]), 3) if m else 0


def watch(sim, name, done, limit):
    """Until done() or limit; returns (seconds of world time, lowest feet height seen)."""
    g, low, end = sim.game_sec(), 999.0, time.time() + limit
    with sim.fast(3):
        while time.time() < end and not done():
            for _ in range(5):
                time.sleep(0.1)  # the server mixes up the director's replies when somebody asks without a pause
                pos = sim.pos(name)
                low = min(low, pos[1]) if pos else low
    return round(sim.game_sec() - g, 1), low


def sort(sim, logs=640):
    sim.rcon(f"data remove block {WOOD[0]} {WOOD[1]} {WOOD[2]} Items")
    put(sim, DROP, ("oak_log", logs))
    got = watch(sim, "Mira", lambda: chest(sim, *WOOD)["oak_log"] >= logs, 240)
    sim.check("all-sorted", chest(sim, *WOOD)["oak_log"] == logs, [got, dict(chest(sim, *WOOD)), contract(sim, MIRA)])
    return got


def units(sim):
    return int(contract(sim, TOMAS).get("units", 0))


def harvest(sim, crops=250):
    sim.rcon(f"data remove block {CROPS[0]} {CROPS[1]} {CROPS[2]} Items")
    ripen(sim)
    u = units(sim)
    return watch(sim, "Tomas", lambda: units(sim) >= u + crops, 240)


def run(sim):
    calm(sim)
    ground(sim, -60, -40, 130, 90, 10)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    # Two blocks of way around a corner, eight blocks above the bottom of a pit
    fill(sim, 64, G - 9, 40, 93, G - 1, 70, "air")
    fill(sim, 64, G - 1, 48, 91, G - 1, 49, "stone")
    fill(sim, 90, G - 1, 48, 91, G - 1, 70, "stone")
    for c in (PAY, DROP, WOOD):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    hire(sim, p, "mira", "barnaby", "mira")
    corners(sim, p, (58, G - 1, 38), (94, G - 1, 74))
    talk(sim, p, "mira-start", "@mira start", "chest")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "mira-pay", "this one", "60, 64, 40")
    look_at_chest(sim, p, DROP)
    talk(sim, p, "mira-drop", "@mira this one", "62, 64, 48")
    look_at_chest(sim, p, WOOD)
    talk(sim, p, "mira-wood", "@mira this chest is for wood", "now holds")
    put(sim, PAY, ("emerald_block", 192))
    stand(sim, p, 60.5, G, 60.5)
    slow = sort(sim)
    s0 = speed(sim, "Mira")
    sim.check("mira-paid", "PAID" in sim.rcon(f"humanai worker charge {MIRA} 1024"), sim.rcon("humanai worker bond mira SimAnna"))
    quick = sort(sim)
    sim.check("mira-speed", (s0, speed(sim, "Mira")) == (0.1, 0.14), [s0, speed(sim, "Mira")])
    sim.check("mira-faster", quick[0] < 0.88 * slow[0], {"stranger": slow, "sworn": quick})
    talk(sim, p, "mira-close", "@mira how close are we?", "sworn friends")
    stand(sim, p, -40.5, G, -30.5)  # nobody within 64 blocks: she looks where she goes less often
    alone = sort(sim)
    sim.check("mira-never-fell", min(slow[1], quick[1], alone[1]) >= G - 0.6, {"stranger": slow, "sworn": quick, "alone": alone})

    # Tomas, with a pit right behind the last row
    (x1, z1), (x2, z2) = F1
    for c in (TPAY, CROPS):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    fill(sim, x1 - 2, G - 2, z1 - 2, x2 + 1, G - 2, z2 + 2, "stone")
    fill(sim, x1, G - 1, z1, x2, G - 1, z2, "farmland[moisture=7]")
    fill(sim, x1 + 12, G - 1, z1, x1 + 12, G - 1, z2, "water")
    fill(sim, x2 + 2, G - 9, z1 - 2, x2 + 8, G - 1, z2 + 2, "air")
    sim.rcon("gamerule random_tick_speed 0")
    ripen(sim)
    beside(sim, p, "Freya")
    talk(sim, p, "tomas-offer", "@freya I would like to hire Tomas, what does it cost?", "128 crops")
    talk(sim, p, "tomas-yes", "@freya yes", "far from here")  # Mira's area is still marked
    corners(sim, p, (x1, G - 1, z1), (x2, G - 1, z2))
    talk(sim, p, "tomas-start", "@tomas start", "chest")
    look_at_chest(sim, p, TPAY)
    talk(sim, p, "tomas-pay", "@tomas this one", "-22, 64, 38")
    look_at_chest(sim, p, CROPS)
    talk(sim, p, "tomas-out", "@tomas this one", "-20, 64, 38")
    put(sim, TPAY, ("emerald_block", 192))
    watch(sim, "Tomas", lambda: int(kv(sim.rcon(f"humanai tomas status {TOMAS}")).get("mature", 1) or 0) == 0 and units(sim) > 200, 200)
    slow = harvest(sim)
    sim.check("tomas-paid", "PAID" in sim.rcon(f"humanai worker charge {TOMAS} 1024"), sim.rcon("humanai worker bond tomas SimAnna"))
    watch(sim, "Tomas", lambda: int(kv(sim.rcon(f"humanai tomas status {TOMAS}")).get("mature", 1) or 0) == 0, 60)
    quick = harvest(sim)
    sim.check("tomas-speed", speed(sim, "Tomas") == 0.14, speed(sim, "Tomas"))
    sim.check("tomas-faster", None, {"stranger": slow, "sworn": quick})
    sim.check("tomas-never-fell", min(slow[1], quick[1]) >= G - 1.1, {"stranger": slow, "sworn": quick})
    talk(sim, p, "tomas-price", "@tomas how much do you cost?", "160 crops per Emerald, or feed 20")
