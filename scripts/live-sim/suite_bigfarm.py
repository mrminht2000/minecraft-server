"""The largest field Tomas may tend, 256x256: who gets it, how much he harvests, the far corner, and what it costs the server."""

import time

from worklib import G, calm, contract, corners, fill, ground, hire, kv, look_at_chest, merchants, put, stand, talk

PAY, OUT = (-6, G, 20), (-4, G, 20)
CID = "tomas-simanna"
X1, Z1, X2, Z2 = -120, 24, 135, 279


def status(sim):
    return kv(sim.rcon(f"humanai tomas status {CID}"))


def wheat(sim, x1, z1, x2, z2, age):
    """Rows of wheat between the water channels."""
    for x in range(X1, X2 + 1, 9):
        a, b = max(x, x1), min(x + 7, x2)
        if a <= b:
            fill(sim, a, G, z1, b, G, z2, f"wheat[age={age}]")


def empty(sim):
    sim.rcon(f"data remove block {OUT[0]} {OUT[1]} {OUT[2]} Items")


def run(sim):
    calm(sim)
    ground(sim, X1 - 8, -40, X2 + 8, Z2 + 8)
    sim.check("ground-is-there", all(sim.is_block(x, G - 1, z, "grass_block") for x in (X1, X2) for z in (-40, Z2)), None)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, OUT):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    sim.rcon("gamerule random_tick_speed 0")
    fill(sim, X1, G - 1, Z1, X2, G - 1, Z2, "farmland[moisture=7]")
    for x in range(X1 + 8, X2 + 1, 9):
        fill(sim, x, G - 1, Z1, x, G - 1, Z2, "water")
    wheat(sim, X1, Z1, X2, Z2, 0)
    base = sim.mspt()
    hire(sim, p, "tomas", "freya", "tomas")
    corners(sim, p, (X1, G - 1, Z1), (X1 + 99, G - 1, Z1 + 99))
    talk(sim, p, "stranger-too-large", "@tomas start", "64x16x64 blocks at most for now")
    corners(sim, p, (X1, G - 1, Z1), (X1 + 63, G - 1, Z1 + 63))
    stand(sim, p, -5.5, G, 22.5)
    talk(sim, p, "start", "@tomas start", "chest")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "@tomas this one", "-6, 64, 20")
    look_at_chest(sim, p, OUT)
    talk(sim, p, "out", "@tomas this one", "-4, 64, 20")
    put(sim, PAY, ("emerald_block", 512))
    small = status(sim)
    sim.check("charged", "PAID" in sim.rcon(f"humanai worker charge {CID} 1024"), sim.rcon("humanai worker bond tomas SimAnna"))
    talk(sim, p, "close", "@tomas how close are we?", "up to 256x256 blocks")
    corners(sim, p, (X1, G - 1, Z1), (X2, G - 1, Z2))
    stand(sim, p, 0.5, G, -30.5)
    sim.rcon("forceload remove all")
    time.sleep(25)  # the land is unloaded now, as when its owner lives somewhere else
    t = time.time()
    r = sim.rcon(f"humanai tomas addfield {CID} {X1} {G - 1} {Z1} {X2} {G} {Z2}")
    sim.check("loading-the-land-sec", time.time() - t < 3, [round(time.time() - t, 2), r])
    talk(sim, p, "largest-field", "@tomas add this field", "this field too")
    stand(sim, p, 0.5, G, 20.5)
    time.sleep(3)
    big = status(sim)
    sim.check("one-field-all-chunks", big.get("fields") == "1" and int(big.get("forced", 0)) >= 256, [small, big])
    idle = sim.mspt()

    # Everything ripe at once: the longest list of work there can be
    wheat(sim, X1, Z1, X2, Z2, 7)
    talk(sim, p, "go", "@tomas start")
    sim.wait(lambda: int(contract(sim, CID).get("units", 0)) > 0, 90, 1)
    u, g, load = int(contract(sim, CID)["units"]), sim.game_sec(), []
    for _ in range(12):
        time.sleep(2)
        load.append(sim.mspt())
    with sim.fast(4):
        end = time.time() + 60
        while time.time() < end:
            empty(sim)
            time.sleep(1)
    done, sec = int(contract(sim, CID)["units"]) - u, sim.game_sec() - g
    sim.check("pace", done > 500, {"crops": done, "game_sec": round(sec), "minutes_for_all": round(58_000 / max(1, done) * sec / 60), "st": status(sim)})
    sim.check("server-load-ms", max(load) < 40, {"empty": base, "idle": idle, "working": load})

    # Only the far corner is ripe, more than 300 blocks away
    wheat(sim, X1, Z1, X2, Z2, 0)
    sim.rcon(f"tp Tomas {X1} {G} {Z1}")
    empty(sim)
    wheat(sim, X2 - 12, Z2 - 12, X2, Z2, 7)
    talk(sim, p, "go-far", "@tomas start")
    u, g = int(contract(sim, CID)["units"]), sim.game_sec()
    with sim.fast(4):
        sim.wait(lambda: int(contract(sim, CID)["units"]) >= u + 80, 150, 1)
    sim.check("far-corner", int(contract(sim, CID)["units"]) >= u + 80, {"game_sec": round(sim.game_sec() - g), "pos": sim.pos("Tomas"), "st": status(sim)})
    talk(sim, p, "fire", "@tomas nghỉ việc", "End our contract")
    talk(sim, p, "fire-yes", "@tomas vâng", "over")
    sim.check("chunks-released", "0" in sim.rcon("humanai tomas forcedcount"), sim.rcon("humanai tomas forcedcount"))
