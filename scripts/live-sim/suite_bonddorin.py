"""Dorin and a loyal employer: levels by wages, what he says and asks for, the pickaxe, caving refunds, Fortune by its own count."""

import time

from worklib import G, beside, calm, chest, coins, contract, fill, ground, hire, kv, lines, look_at_chest, merchants, put, stand, talk

PAY, OUT, SUP = (84, G, 6), (86, G, 6), (88, G, 6)
CID = "dorin-simanna"


def bond(sim):
    def ask():
        got = kv(sim.rcon("humanai worker bond dorin SimAnna"))
        return got if "points" in got else None  # replies of two RCON clients mix now and then
    return sim.wait(ask, 5, 0.1) or {}


def points(sim):
    return int(bond(sim)["points"])


def fortune(sim):
    return int(kv(sim.rcon(f"humanai dorin cave status {CID}"))["bond"])


def money(sim):
    return coins(chest(sim, *PAY)) + int(contract(sim, CID).get("credit", 0))


def wages(sim, upto):
    """Real wages, one Emerald at a time from the pay chest."""
    with sim.fast(4):
        while points(sim) < upto:
            before = points(sim)
            for _ in range(min(50, upto - before)):
                sim.rcon(f"humanai worker paytick {CID} 1")
                time.sleep(0.02)
            if points(sim) == before:
                sim.check("wages-stop", False, contract(sim, CID))
                return


def pace(sim, sec=60):
    """Blocks dug in a minute of world time."""
    u, g = int(contract(sim, CID)["units"]), sim.game_sec()
    with sim.fast(4):
        sim.wait(lambda: sim.game_sec() - g >= sec, 60, 0.2)
        g1, c = sim.game_sec(), contract(sim, CID)
    return round((int(c["units"]) - u) * 60 / (g1 - g))


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 110, 40)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for cz in range(-260, 0, 32):
        sim.rcon(f"forceload add 60 {cz} 100 {cz + 31}")
    time.sleep(2)
    fill(sim, 70, 56, -250, 90, 74, -1, "stone")
    for c in (PAY, OUT, SUP):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    hire(sim, p, "dorin", "orin", "dorin")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "84, 64, 6")
    look_at_chest(sim, p, OUT)
    talk(sim, p, "out", "@dorin this one", "86, 64, 6")
    look_at_chest(sim, p, SUP)
    talk(sim, p, "supply", "@dorin this is the supply chest", "88, 64, 6")
    put(sim, PAY, ("emerald_block", 192))
    put(sim, SUP, ("torch", 64), ("cobblestone", 192))
    talk(sim, p, "price-0", "@dorin how much do you cost?", "128 blocks per Emerald")
    fortune(sim)  # as the director asks before each trip: his other count starts here
    wages(sim, 20)

    # A trip that is paid and given back brings no closeness, also not for a moment
    t, m0, p0 = time.time(), money(sim), points(sim)
    for i in range(4):
        got = sim.rcon(f"humanai dorin cave start {CID} 180 54 false")
        sim.check(f"cave-{i}", "CAVE_STARTED" in got and points(sim) == p0 + m0 - 54 - money(sim), [got, bond(sim), money(sim)])
        sim.rcon(f"humanai dorin cave do {CID} end")
        sim.check(f"cave-{i}-back", points(sim) - p0 == m0 - money(sim) <= 2 * (i + 1), [bond(sim), m0, money(sim)])
        time.sleep(1)
    sim.check("no-level-from-refunds", not any("acquainted" in m for m in lines(p, t)), lines(p, t))

    # The level comes while he digs
    wages(sim, 31)
    stand(sim, p, 80.5, G, 0.5)
    talk(sim, p, "plan-0", "@dorin dig north 100 blocks", "600 blocks, 5 Emeralds")
    t = time.time()
    talk(sim, p, "plan-0-yes", "@dorin yes", "digging|Dig")
    stand(sim, p, 86.5, G, 8.5)
    sim.wait(lambda: any("acquainted" in m for m in lines(p, t)), 60)
    said = " ".join(lines(p, t))
    sim.check("told-1", "acquainted now" in said and "5% less" in said and "iron with Efficiency III" in said, said)
    sim.check("level-1", bond(sim)["level"] == "1", bond(sim))
    slow = pace(sim)
    f0, paid0 = fortune(sim), points(sim)
    talk(sim, p, "price-1", "@dorin how much do you cost?", "134 blocks per Emerald")

    t = time.time()
    wages(sim, 1024)
    time.sleep(3)
    said = " ".join(lines(p, t))
    counts = [said.count(w) for w in ("partners now", "trusted friends now", "sworn friends now")]
    sim.check("told-the-level-once", max(counts) == counts[-1] == 1, [counts, said])  # so fast that he may skip one
    sim.check("level-4", bond(sim)["level"] == "4", bond(sim))
    sim.check("fortune-keeps-its-own-count", fortune(sim) - f0 < 15, {"fortune": [f0, fortune(sim)], "paid": [paid0, points(sim)]})
    talk(sim, p, "price-4", "@dorin how much do you cost?", "160 blocks per Emerald")
    beside(sim, p, "Orin")
    talk(sim, p, "orin-price-4", "@orin how much does a miner cost?", "160")
    talk(sim, p, "plan-4", "@dorin dig north 100 more blocks", "600 blocks, 4 Emeralds")
    talk(sim, p, "plan-4-yes", "@dorin yes", r"\w")
    time.sleep(3)
    quick = pace(sim, 30)
    sim.check("faster", quick > 1.4 * slow, {"acquainted": slow, "sworn": quick})
    talk(sim, p, "status-4", "@dorin status", "sworn friends")
    sim.wait(lambda: int(contract(sim, CID)["units"]) >= 1100, 120, 1)
    out = chest(sim, *OUT)
    sim.check("plain-stone-no-silk", out["cobblestone"] > 0 and not out["stone"] and not any("pickaxe" in k for k in out + chest(sim, *SUP)), dict(out))
    sim.check("money", 9 * 192 - money(sim) == int(contract(sim, CID)["wages"]), [money(sim), contract(sim, CID).get("wages"), bond(sim)])
