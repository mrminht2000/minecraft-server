"""Bram and the chest the player names for the materials, far from the start; corners clicked on grass; other workers' chests."""

import re
import time

from suite_bram import supply, wait_done
from worklib import G, beside, calm, chest, corners, ground, hire, look_at_chest, merchants, put, stand, talk

PAY, FAR = (10, G, 4), (10, G, 40)  # the house starts 36 blocks from its materials


def run(sim):
    calm(sim)
    ground(sim, -20, -20, 90, 60, 4)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (PAY, FAR):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    beside(sim, p, "Cedric")
    talk(sim, p, "ask", "@cedric ai có thể xây nhà giúp tôi?", "Bram")
    talk(sim, p, "hire", "@cedric yes", "Bram|way")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "this one", "10, 64, 4")
    put(sim, PAY, ("emerald", 64))
    # a farmer changes his chest by plain words
    at = sim.pos("Freya")
    x, z = int(at[0]) + 6, int(at[2]) + 6
    corners(sim, p, (x, G - 1, z), (x + 4, G - 1, z + 4))  # his field; without one he is not hired
    hire(sim, p, "tomas", "freya", "tomas")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "tomas-pay", "this one", "10, 64, 4")
    look_at_chest(sim, p, FAR)
    talk(sim, p, "tomas-change", "@tomas rương này là rương làm việc", "10, 64, 40")
    talk(sim, p, "tomas-where", "@tomas bạn đang dùng rương nào?", "10, 64, 40")
    talk(sim, p, "tomas-which", "@tomas đổi rương này", "pay chest' or 'this is the harvest chest")
    talk(sim, p, "tomas-answer", "@tomas rương lương", "10, 64, 40")
    # a chest full of goods where he does not look: he says so; the farmer's corner is no place for a house
    stand(sim, p, 44.5, G, 14.5)
    talk(sim, p, "far-corner", "@bram build cottage", r"marked corner \d+ 63 \d+, \d+ blocks west")
    got = talk(sim, p, "quote", "@bram build cottage here", "no chest within 12 blocks of 44 63 14|looked into 0", ban="marked corner")
    supply(sim, got, FAR)
    talk(sim, p, "still-missing", "@bram còn thiếu gì?", "Still missing.*no chest within 12 blocks of 44 63 14, \\d+ block")
    talk(sim, p, "looked-where", "@bram bạn đã tìm ở đâu?", "no chest within 12 blocks of 44 63 14")
    look_at_chest(sim, p, FAR)
    talk(sim, p, "name-it", "@bram rương này là rương vật liệu", "10, 64, 40")
    stand(sim, p, 44.5, G, 14.5)
    got = talk(sim, p, "quote-2", "@bram build cottage", "Emeralds")
    for _ in range(3):  # the quote shows twelve kinds at a time
        got = talk(sim, p, "missing", "@bram còn thiếu gì?", r"\w")
        if not supply(sim, [m for m in got if "Still missing" in m], FAR):
            break
    before = sum(chest(sim, *FAR).values())
    sim.check("all-there", any("here already" in m for m in got), got)
    talk(sim, p, "half", "@bram how much is still missing?", "here already")
    talk(sim, p, "yes", "@bram yes", "hammer|Agreed")
    sec, seen = wait_done(sim, 420)
    after = sum(chest(sim, *FAR).values())
    sim.check("built-from-the-far-chest", sec < 420 and before - after > 100, {"sec": sec, "before": before, "after": after, "track": seen[-3:]})
    # some of the goods taken away: only the gap is missing
    # corners on grass
    for x, z in ((60, 0), (70, 10)):
        sim.rcon(f"setblock {x} {G} {z} short_grass")
    sim.rcon(f"setblock 65 {G} 5 dirt")
    talk(sim, p, "wand", "@bram I lost my wand", "Wand")
    sel = corners(sim, p, (60, G, 0), (70, G, 10))
    sim.check("corners-on-the-ground", sel.get("pos1") == f"60,{G - 1},0" and sel.get("pos2") == f"70,{G - 1},10", sel)
    talk(sim, p, "flatten", "@bram san phẳng khu này", "Levelling 11 by 9 by 11", ban="Still missing")
    talk(sim, p, "flatten-no", "@bram no")
    # he lets chests go, one or all of them, and never takes that for a design
    designs = sim.rcon("humanai builder list")
    places = lambda: re.findall(r"(\w+)@([-\d,]+)", sim.rcon("humanai worker places bram-simanna SimAnna"))  # noqa: E731
    look_at_chest(sim, p, PAY)
    talk(sim, p, "too", "@bram this chest too", "10, 64, 4 too")
    sim.check("three-roles", len(places()) == 3, places())
    look_at_chest(sim, p, FAR)
    talk(sim, p, "one-goes", "@bram bỏ rương này đi", "I no longer use the supply chest")
    sim.check("one-less", ("supply", "10,64,40") not in places() and len(places()) == 2, places())
    talk(sim, p, "all-ask", "@bram remove all chests", "10, 64, 4.*let go of all 1|let go of all")
    sim.check("not-before-the-yes", len(places()) == 2, places())
    talk(sim, p, "all-go", "@bram yes", "I let go of")
    sim.check("none-left", not places(), places())
    talk(sim, p, "tomas-all", "@tomas bỏ hết rương đi", "let go of all")
    talk(sim, p, "tomas-all-yes", "@tomas yes", "I let go of")
    sim.check("designs-untouched", sim.rcon("humanai builder list") == designs and not sim.log_lines("DELETED"), designs[:200])
    # nobody answers three questions with the same words
    beside(sim, p, "Orin")
    heard = [" ".join(talk(sim, p, f"orin-{i}", f"@orin {q}")) for i, q in enumerate(("chào bạn", "bạn bán giáp gì vậy?", "tôi đang xây nhà", "tell me more", "bạn không hiểu ý tôi à?"))]
    sim.check("no-line-twice", len(set(heard)) == len(heard), heard)
