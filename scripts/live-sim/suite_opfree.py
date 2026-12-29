"""An operator hears price and materials, pays nothing, and Bram uses what is there and builds on without the rest."""

import time

from suite_bram import job, wait_done
from worklib import G, bag, beside, calm, chest, coins, corners, fill, ground, merchants, put, rejoin, restart, stand, talk


def finished(sim, who, design):
    return "nothing_to_do" in sim.rcon(f"humanai builder estimate {who} blueprint {design} north")


def hired(sim, p, cid):
    beside(sim, p, "Cedric")
    got = talk(sim, p, f"{cid}-ask", "@cedric I would like to hire Bram", "Bram")
    if not any("arrived" in m for m in got):  # he may ask first
        talk(sim, p, f"{cid}-hire", "@cedric yes", "Bram|service|way")
    time.sleep(4)


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 140, 60, 4)
    op = merchants(sim)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    hired(sim, op, "op")
    sim.rcon("give SimOp emerald 20")

    # a hill beside a pit, no chest: he digs, fills and never stops
    fill(sim, 100, G, 0, 104, G + 2, 9, "dirt")
    fill(sim, 105, G - 1, 0, 109, G - 1, 9, "air")
    corners(sim, op, (99, G - 1, 0), (110, G - 1, 9))
    talk(sim, op, "flatten", "@bram flatten", r"[1-9]\d* Emeralds.*what I dig up is lost.*You are an operator|You are an operator.*what I dig up is lost")
    talk(sim, op, "flatten-yes", "@bram yes", "No charge")
    sec, seen = wait_done(sim, 420)
    sim.check("levelled", all(sim.is_block(x, G, 5, "air") for x in (100, 104)) and not any(sim.is_block(x, G - 1, 5, "air") for x in (105, 109)),
              {"sec": sec, "track": seen[-5:]})
    sim.check("still-no-emerald-gone", coins(bag(sim, "SimOp")) == 20, dict(bag(sim, "SimOp")))

    # with a chest what he digs up is kept
    fill(sim, 100, G, 20, 103, G, 23, "dirt")
    sim.rcon(f"setblock 98 {G} 21 barrel")
    corners(sim, op, (99, G - 1, 20), (104, G - 1, 23))
    talk(sim, op, "flatten-chest", "@bram flatten", "You are an operator")
    talk(sim, op, "flatten-chest-yes", "@bram yes", "No charge")
    wait_done(sim, 200)
    sim.check("dirt-kept", chest(sim, 98, G, 21)["dirt"] == 16, dict(chest(sim, 98, G, 21)))

    # a cottage, with a hard restart in the middle
    stand(sim, op, 44.5, G, 14.5)
    sim.rcon(f"setblock 42 {G} 12 chest")
    put(sim, (42, G, 12), ("cobblestone", 5), ("oak_planks", 7), ("diamond", 3))
    got = talk(sim, op, "quote", "@bram build cottage here", "You are an operator")
    said = " ".join(got)
    sim.check("hears-it-all", all(w in said for w in ("8 Emeralds", "Materials: 55 oak planks", "Still missing", "48 oak planks")), said[:600])
    talk(sim, op, "yes", "@bram yes", "hammer|Agreed")
    stand(sim, op, 52.5, G, 20.5)  # out of the walls
    time.sleep(12)
    sim.rcon("save-all flush")
    restart(sim, "mc", hard=True)
    rejoin(sim, op)
    rejoin(sim, p)
    time.sleep(15)
    if "PAUSED" in job(sim):
        talk(sim, op, "resume", "@bram resume", r"\w", wait=20)
    sec, seen = wait_done(sim, 600)
    stand(sim, op, 44.5, G, 14.5)
    sim.check("cottage-stands", finished(sim, "SimOp", "cottage"), {"sec": sec, "track": seen[-5:]})
    left = chest(sim, 42, G, 12)
    sim.check("what-was-there-is-used", not left["cobblestone"] and not left["oak_planks"] and left["diamond"] == 3, dict(left))
    sim.check("never-asked-for-more", not sim.log_lines("BUILDER_PAUSED"), sim.log_lines("BUILDER_PAUSED")[-3:])
    sim.check("no-emerald-gone", coins(bag(sim, "SimOp")) == 20, dict(bag(sim, "SimOp")))

    # the switch
    stand(sim, op, 70.5, G, 40.5)
    sim.check("off", "BRAM_OP_FREE=false" in sim.rcon("humanai builder opfree false"))
    talk(sim, op, "off-quote", "@bram build cottage here", r"for [1-9]\d* Emeralds", ban="operator")
    talk(sim, op, "off-no", "@bram no")
    sim.check("on", "BRAM_OP_FREE=true" in sim.rcon("humanai builder opfree true"))
    talk(sim, op, "on-quote", "@bram build cottage here", "You are an operator")
    talk(sim, op, "on-no", "@bram no")
    talk(sim, op, "fire", "@bram you are dismissed", r"\w")

    # everybody else pays
    op.say("!npc spawn_traders")
    sim.wait(lambda: sim.pos("Cedric"), 60, 1)
    time.sleep(3)
    hired(sim, p, "anna")
    stand(sim, p, 70.5, G, 40.5)
    talk(sim, p, "anna-quote", "@bram build cottage here", r"for [1-9]\d* Emeralds", ban="operator")
    talk(sim, p, "anna-yes", "@bram yes", r"takes [1-9]\d* Emeralds", ban="hammer at once")
    sim.check("anna-did-not-start", "WORKING" not in job(sim), job(sim))
