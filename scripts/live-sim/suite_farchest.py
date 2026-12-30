"""Chests far from the work: a pay chest 900 blocks away, a goods chest at the limit of 128, and Mira who carries beyond it."""

import time

from worklib import (G, bag, calm, chest, coins, contract, corners, dropped, fill, ground, hire, kv, look_at_chest, merchants, put,
                     stand, talk)

PAY, OUT, BEYOND, WOOD, MISC = (900, G, 0), (135, G, 30), (150, G, 30), (460, G, 30), (4, G, 46)
FX1, FZ1, FX2, FZ2 = 0, 24, 15, 39
TOMAS, MIRA = "tomas-simanna", "mira-simanna"


def far(sim, *at):
    """What is in a chest that may not be loaded now. A chunk Mira holds is left to her."""
    if "passed" in sim.rcon(f"execute if loaded {at[0]} {at[1]} {at[2]}"):
        return chest(sim, *at)
    sim.rcon(f"forceload add {at[0]} {at[2]}")
    sim.wait(lambda: "passed" in sim.rcon(f"execute if loaded {at[0]} {at[1]} {at[2]}"), 10)
    out = chest(sim, *at)
    sim.rcon(f"forceload remove {at[0]} {at[2]}")
    return out


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 60, 100)
    ground(sim, 61, 24, 470, 36)
    ground(sim, 892, -8, 908, 8)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, OUT, BEYOND, WOOD, MISC):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    fill(sim, FX1, G - 1, FZ1, FX2, G - 1, FZ2, "farmland[moisture=7]")
    fill(sim, FX1, G, FZ1, FX2, G, FZ2, "wheat[age=0]")
    sim.rcon("gamerule random_tick_speed 0")

    hire(sim, p, "tomas", "freya", "tomas")
    corners(sim, p, (FX1, G - 1, FZ1), (FX2, G - 1, FZ2))
    talk(sim, p, "tomas-start", "@tomas start", "hold my pay")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "far-pay-chest", "@tomas this one", "900, 64, 0")
    put(sim, PAY, ("emerald_block", 6))
    look_at_chest(sim, p, BEYOND)
    talk(sim, p, "beyond-his-reach", "@tomas this one", "too far from the work site.*Mira can carry")
    look_at_chest(sim, p, OUT)
    talk(sim, p, "within-his-reach", "@tomas this one", "135, 64, 30")
    stand(sim, p, 8.5, G, 20.5)

    def ring():
        return [s for s in list(p.sparks) if min(abs(s[0] - FX1), abs(s[0] - FX2 - 1), abs(s[2] - FZ1), abs(s[2] - FZ2 - 1)) < 0.01]

    p.sparks.clear()
    talk(sim, p, "show-area", "@tomas cho tôi xem khu vực làm việc", "edges glow for you")
    sim.check("edges-seen", len(ring()) > 50, [len(ring()), len(p.sparks), ring()[:4]])
    time.sleep(22)
    p.sparks.clear()
    time.sleep(3)
    sim.check("edges-gone-after-20s", not ring(), [ring()[:4], p.sparks[:6]])

    sim.rcon("forceload remove all")
    talk(sim, p, "tomas-goes-on", "@tomas start")
    time.sleep(12)
    sim.check("far-pay-chest-sleeps", "passed" in sim.rcon("execute unless loaded 940 64 0"), contract(sim, TOMAS))
    fill(sim, FX1, G, FZ1, FX2, G, FZ2, "wheat[age=7]")
    with sim.fast(4):
        sim.wait(lambda: int(contract(sim, TOMAS).get("units", 0)) >= 200, 120, 1)
    c = contract(sim, TOMAS)
    left = far(sim, *PAY)
    sim.check("paid-from-far", int(c.get("wages", 0)) >= 1 and coins(left) + int(c["credit"]) + int(c["wages"]) == 54, [c, dict(left)])
    sim.check("funds-known", int(c.get("funds", 0)) == coins(left) + int(c["credit"]), c.get("funds"))

    corners(sim, p, (0, G - 1, 42), (24, G - 1, 50))
    hire(sim, p, "mira", "barnaby", "mira")
    talk(sim, p, "mira-start", "@mira start", "hold my pay")
    talk(sim, p, "mira-same-pay", "@mira the same as Tomas", "900, 64, 0")
    look_at_chest(sim, p, OUT)
    talk(sim, p, "shared-chest-outside", "@mira this one", "135, 64, 30")
    look_at_chest(sim, p, WOOD)
    talk(sim, p, "label-far", "@mira this chest is for wood", "now holds")
    look_at_chest(sim, p, MISC)
    talk(sim, p, "label-near", "@mira this chest is for everything else", "now holds")
    talk(sim, p, "mira-area", "@mira show me your area", "work area at 12, .*edges glow for you")
    talk(sim, p, "mira-chests", "@mira list my chests", r"1 . Pay.*2 . Shared.*3 . Wood")
    put(sim, OUT, ("oak_log", 192), ("cobblestone", 128))
    stand(sim, p, 8.5, G, 75.5)
    mark, g, seen = sim.log_mark(), sim.game_sec(), []
    with sim.fast(4):
        end = time.time() + 240
        while time.time() < end and far(sim, *WOOD)["oak_log"] < 192:
            seen.append(sim.pos("Mira"))
            time.sleep(2)
        sim.wait(lambda: chest(sim, *MISC)["cobblestone"] >= 128, 120, 1)
    wood, misc = far(sim, *WOOD), chest(sim, *MISC)
    sim.check("carried-far", wood["oak_log"] == 192 and misc["cobblestone"] == 128,
              {"game_sec": round(sim.game_sec() - g), "wood": dict(wood), "misc": dict(misc), "at": [q and [round(v) for v in q] for q in seen[::4]]})
    sim.check("nothing-lost", sum(far(sim, *OUT)[i] + wood[i] + misc[i] + bag(sim, "Mira")[i] + dropped(sim)[i] for i in ("oak_log", "cobblestone")) == 320,
              [dict(far(sim, *OUT)), contract(sim, MIRA)])
    sim.check("walked-in-one-go", not sim.log_lines("WORKER_IDLE_LOGOUT mira", mark), sim.log_lines("WORKER_", mark)[-8:])
    look_at_chest(sim, p, WOOD)
    talk(sim, p, "let-go", "@mira remove this chest", "no longer use")
    sim.check("let-go-known", "far@" not in sim.rcon(f"humanai worker places {MIRA} SimAnna"), sim.rcon(f"humanai worker places {MIRA} SimAnna"))
    for who in ("tomas", "mira"):
        talk(sim, p, f"fire-{who}", f"@{who} nghỉ việc", "End our contract")
        talk(sim, p, f"fire-{who}-yes", f"@{who} vâng", "over")
    time.sleep(3)
    sim.check("chunks-released", "No force loaded" in (r := sim.rcon("forceload query")), r[:300])
    sim.check("log-clean", not sim.log_lines("Worker contract", 0), sim.log_lines("Worker contract", 0)[:3])
    sim.check("kv", None, kv(sim.rcon("humanai worker status")))
