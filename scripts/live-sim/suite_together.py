"""Play together: Anna hires, Binh gives the orders. Then an operator turns it off and each has his own again."""

import time

from suite_bram import job
from suite_opfree import hired
from suite_villagers import at, summon
from worklib import G, bag, calm, chest, coins, contract, corners, fill, ground, look_at_chest, merchants, put, rejoin, restart, stand, talk

PAY = (10, G, 4)
ODETTE, DORIN = "odette-simanna", "dorin-simanna"


def paid(sim, since):
    return since - coins(chest(sim, *PAY))


def wand(sim, p):
    """In his hand, seen by the server: with anything else a click on a villager opens his trades."""
    for slot in [*range(9), *range(9)]:
        p.hotbar(slot)
        time.sleep(0.3)
        if "urveyor" in sim.rcon(f"data get entity {p.name} SelectedItem"):
            return
    sim.check("wand-in-hand", False, sim.rcon(f"data get entity {p.name} Inventory")[:400])


def move(sim, p, cid, n, block):
    """Binh points at a villager and at the ground where it shall stand."""
    talk(sim, p, f"{cid}-begin", "@odette di chuyển villager giúp tôi", "Right-click each villager")
    wand(sim, p)
    pos = at(sim, n)
    stand(sim, p, pos[0], pos[1], pos[2] - 2.0)
    t = time.time()
    p.interact(sim.uuid(f"@e[type=villager,tag=v{n},limit=1]"))
    time.sleep(1)
    stand(sim, p, block[0] + 0.5, block[1] + 1, block[2] - 1.5)
    p.click_block(*block, face=1)
    time.sleep(1)
    return " ".join(m for m in p.heard_since(t))


def run(sim):
    calm(sim)
    ground(sim, -60, -60, 160, 80, 4)
    op = merchants(sim)
    anna, binh = sim.player("SimAnna", 0.5, G, 1.5), sim.player("SimBinh", 3.5, G, 1.5)
    talk(sim, op, "how-it-stands", "!npc together", "is ON")
    talk(sim, binh, "not-for-players", "!npc together off", "Only an operator")
    sim.check("mod-agrees", "TOGETHER true" in sim.rcon("humanai together"), sim.rcon("humanai together"))
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    hired(sim, anna, "anna")
    look_at_chest(sim, anna, PAY)
    talk(sim, anna, "bram-pay", "@bram this is the pay chest", "10, 64, 4")
    put(sim, PAY, ("emerald", 64), ("emerald", 64))
    for wtype in ("odette", "dorin"):
        got = sim.rcon(f"humanai worker create {wtype} {wtype} SimAnna")
        sim.check(f"{wtype}-hired", got.startswith("CREATED"), got)
    sim.rcon(f'humanai worker setzone {ODETTE} "minecraft:overworld" -5 {G - 1} 20 20 {G + 5} 40')

    # Binh shows a chest that Anna uses, for Anna's Dorin
    look_at_chest(sim, binh, PAY)
    talk(sim, binh, "binh-shows-chest", "@dorin this is the pay chest", "10, 64, 4")
    talk(sim, binh, "for-all", "@odette this is the pay chest for everyone", "10, 64, 4")
    sim.check("one-chest-for-all", all("pay" in contract(sim, c).get("has", "") for c in (ODETTE, DORIN)), [contract(sim, c) for c in (ODETTE, DORIN)])
    talk(sim, binh, "dorin-status", "@dorin status", "Emerald", ban=r"\bOrin\b")
    talk(sim, binh, "not-his-to-fire", "@dorin you're fired", "Only SimAnna")
    talk(sim, binh, "not-his-bram", "@bram you are dismissed", "Only SimAnna")
    sim.check("still-hired", contract(sim, DORIN).get("closing") == "false" and "bram-simanna" in sim.rcon("humanai worker list"))

    talk(sim, binh, "a-kind-of-goods", "@odette sell all crop", "wheat, carrot, potato.*nether wart", ban="no villager")
    talk(sim, binh, "all-but-one", "@odette bán hết trừ kim cương", "everything villagers buy except diamond")
    talk(sim, binh, "all-but-one-no", "@odette no")
    talk(sim, binh, "unknown-goods", "@odette sell all my swords", "no villager who buys")
    # Binh has a villager of Anna's market moved, from the one pay chest
    for n in range(2):
        summon(sim, n, 80)
        sim.rcon(f"fill {3 + 4 * n} {G} 29 {5 + 4 * n} {G} 31 oak_fence outline")  # or he strolls out of the market
        sim.rcon(f"tp @e[type=villager,tag=v{n}] {4 + 4 * n}.5 {G} 30.5")
    before = coins(chest(sim, *PAY))
    said = move(sim, binh, "odette", 0, (30, G - 1, 10))
    sim.check("no-refusal", "trades for" not in said, said[:300])
    talk(sim, binh, "odette-ready", "@odette ready", "1 villager|for 5 Emeralds")
    talk(sim, binh, "odette-yes", "@odette yes", r"\w")
    there = sim.wait(lambda: abs(at(sim, 0)[0] - 30.5) < 5 and abs(at(sim, 0)[2] - 10.5) < 5, 90, 0.5)  # he walks about at once
    sim.check("villager-moved", bool(there), at(sim, 0))
    sim.check("odette-paid-from-the-chest", paid(sim, before) == 5, paid(sim, before))

    # Binh has Bram build; Anna halts it, Binh goes on, Anna gives it up: the rest of the fee is hers, she paid
    corners(sim, binh, (60, G - 1, 0), (79, G - 1, 19))
    stand(sim, binh, 56.5, G, -3.5)  # not where the hill comes
    fill(sim, 60, G, 0, 79, G + 2, 19, "dirt")
    sim.rcon(f"setblock 58 {G} 1 chest")
    before = coins(chest(sim, *PAY))
    talk(sim, binh, "flatten", "@bram flatten", "Emeralds")
    talk(sim, binh, "flatten-yes", "@bram yes", "hammer|Agreed")
    time.sleep(12)
    fee = paid(sim, before)
    sim.check("fee-from-the-chest", fee > 20, fee)
    sim.check("binh's-job", "owner=SimBinh" in sim.rcon("humanai builder audit Bram"), sim.rcon("humanai builder audit Bram")[:200])
    talk(sim, anna, "anna-halts", "@bram pause the work", r"\w")
    sim.check("halted", "PAUSED" in job(sim), job(sim))
    talk(sim, binh, "binh-resumes", "@bram resume", r"\w")
    sim.check("goes-on", bool(sim.wait(lambda: "PAUSED" not in job(sim), 15, 1)), job(sim))
    hers, his = coins(bag(sim, "SimAnna")), coins(bag(sim, "SimBinh"))
    talk(sim, anna, "anna-cancels", "@bram cancel the job", "yes|sure|give|Shall I")
    talk(sim, anna, "anna-yes", "@bram yes", r"\w")
    time.sleep(2)
    back = coins(bag(sim, "SimAnna")) - hers
    sim.check("refund-to-the-employer", 0 < back < fee and coins(bag(sim, "SimBinh")) == his, [fee, back, coins(bag(sim, "SimBinh")) - his])

    # a design of Anna's, thrown away by Binh, after a yes
    fill(sim, -30, G, 40, -27, G + 2, 43, "bricks")
    corners(sim, anna, (-30, G - 1, 40), (-27, G + 2, 43))
    sim.check("saved", "SAVED" in sim.rcon("humanai builder save SimAnna brick_shed"))
    talk(sim, binh, "delete", "@bram delete blueprint brick_shed", "brick shed")
    talk(sim, binh, "delete-yes", "@bram yes", r"\w")
    sim.check("design-gone", "brick_shed" not in sim.rcon("humanai builder list"), sim.rcon("humanai builder list"))

    # Dorin follows Binh, who is far from Anna
    stand(sim, binh, 140.5, G, 60.5)
    stand(sim, anna, -40.5, G, -40.5)
    talk(sim, binh, "cave", "@dorin come caving with me", "20 minutes for 6 Emeralds")
    talk(sim, binh, "cave-yes", "@dorin yes", r"\w")
    near = sim.wait(lambda: (d := sim.pos("Dorin")) and abs(d[0] - 140) < 14 and abs(d[2] - 60) < 14, 60, 2)
    sim.check("dorin-with-binh", bool(near), sim.pos("Dorin"))
    talk(sim, anna, "busy-with-binh", "@dorin follow me", "caving with SimBinh")
    talk(sim, binh, "cave-over", "@dorin that's enough", r"\w")

    # apart: an operator turns it, and it outlasts a restart of both sides
    talk(sim, op, "off", "!npc together off", "is OFF")
    talk(sim, binh, "no-dorin-of-his-own", "@dorin status", "Orin")
    talk(sim, binh, "no-bram-of-his-own", "@bram status", "Cedric")
    talk(sim, anna, "anna-keeps-hers", "@dorin status", "Emerald", ban=r"\bOrin\b")
    got = sim.rcon("humanai worker create odette lucan SimBinh")
    refused = sim.rcon(f"humanai worker setchest odette-simbinh pay {PAY[0]} {PAY[1]} {PAY[2]}")
    sim.check("anna's-chest-is-hers", "claimed_by:SimAnna" in refused, [got, refused])
    pos = at(sim, 1)
    sim.check("still-in-anna's-market", -5 <= pos[0] <= 21 and 20 <= pos[2] <= 41, pos)
    said = move(sim, binh, "lucan", 1, (34, G - 1, 10))
    sim.check("anna's-villager-is-hers", "trades for SimAnna" in said, said[:400])
    restart(sim, "ai-director")
    restart(sim, "mc")
    rejoin(sim, op)
    rejoin(sim, binh)
    sim.check("off-after-restart", bool(sim.wait(lambda: "TOGETHER false" in sim.rcon("humanai together"), 90, 3)), sim.rcon("humanai together"))
    talk(sim, op, "on", "!npc together on", "is ON")
    talk(sim, binh, "dorin-again", "@dorin status", "Emerald", ban=r"\bOrin\b")
