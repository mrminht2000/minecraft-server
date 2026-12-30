"""The list of an NPC's chests: every click by a player without rights, the numbers above the chests, and questions in plain words."""

import re
import time

from worklib import G, calm, corners, fill, ground, hire, lines, look_at_chest, merchants, put, stand, talk

A, B, C, D, FREE, WOOD = (0, G, 20), (3, G, 20), (6, G, 20), (9, G, 20), (12, G, 20), (3, G, 34)
TOMAS = "tomas-simanna"


def click(sim, p, text, want="", cid="", wait=1.2):
    t = time.time()
    p.command(text)
    time.sleep(wait)
    got = lines(p, t)
    if cid:
        sim.check(cid, bool(re.search(want, " | ".join(got), re.S)) if want else None, {"click": "/" + text, "read": got})
    return got


def pick(sim, p, at, want, cid):
    """Right-click a chest, as asked."""
    stand(sim, p, at[0] + 0.5, G, at[2] + 2.5, at)
    p.screen, t = None, time.time()
    p.click_block(*at)
    time.sleep(1.2)
    got = lines(p, t)
    sim.check(cid, bool(re.search(want, " | ".join(got), re.S)) and p.screen is None, {"read": got, "window": p.screen})


def xyz(at):
    return " ".join(str(v) for v in at)


def places(sim, npc="tomas", who="SimAnna"):
    raw = sim.rcon(f"humanai worker chests {who} {npc} report")
    return [(roles, tuple(int(v) for v in at.split(","))) for roles, at in re.findall(r" c\d+=([\w+]+)@([-\d,]+)", raw)]


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 60, 60)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    for c in (A, B, C, D, FREE, WOOD):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    fill(sim, 0, G - 1, 24, 9, G - 1, 29, "farmland[moisture=7]")
    click(sim, p, "chests tomas", "Nobody of that name", "nobody-hired")
    hire(sim, p, "tomas", "freya", "tomas")
    corners(sim, p, (0, G - 1, 24), (9, G - 1, 29))
    talk(sim, p, "start", "@tomas start", "hold my pay")

    click(sim, p, "chests", r"Tomas 0", "overview")
    click(sim, p, "chests tomas", r"Pay: none yet \[Choose\].*Harvest: none yet \[Choose\].*Add:", "empty-list")
    click(sim, p, "chests tomas add pay", "right-click the chest", "choose-pay")
    stand(sim, p, 1.5, G, 18.5)
    t = time.time()
    p.click_block(1, G - 1, 18)
    time.sleep(1)
    sim.check("not-a-chest", "Only a chest" in " ".join(lines(p, t)), lines(p, t))
    pick(sim, p, A, r"Done.*1 . Pay", "pay-chosen")
    for at, cid in ((B, "harvest-chosen"), (C, "second-harvest")):
        click(sim, p, "chests tomas add produce")
        pick(sim, p, at, "Done.*Harvest", cid)
    sim.check("as-chosen", places(sim) == [("pay", A), ("produce", B), ("produce", C)], places(sim))
    put(sim, C, ("wheat", 128))
    labels = len(p.seen)
    stand(sim, p, 4.5, G, 16.5)
    n = len(p.sparks)
    got = click(sim, p, "chests tomas", r"1 . Pay.*2 . Harvest, 1st.*3 . Harvest, 2nd", "list", 2.5)
    sim.check("up-only-for-later-ones", sum("[Up]" in g for g in got) == 1 and "[Up]" in next(g for g in got if "2nd" in g), got)
    fresh = list(p.seen)[labels:]
    near = [sum(all(-0.05 <= v - q <= 1.05 for v, q in zip(s, c)) for s in p.sparks[n:]) for c in (A, B, C, D)]
    sim.check("numbers-and-boxes", len(fresh) >= 3 and min(near[:3]) >= 30 and not near[3], {"signs": len(fresh), "sparks": near})
    click(sim, p, f"chests tomas up {xyz(C)}", r"2 . Harvest, 1st.*3 . Harvest, 2nd", "up")
    sim.check("order-changed", places(sim) == [("pay", A), ("produce", C), ("produce", B)], places(sim))
    n = len(p.sparks)
    click(sim, p, f"chests tomas find {xyz(B)}", r"Harvest, 2nd: 3, 64, 20", "find", 2.5)
    beam = [s for s in p.sparks[n:] if s[1] > G + 8 and abs(s[0] - 3.5) < 0.1]
    sim.check("beam", len(beam) > 10, len(beam))
    click(sim, p, f"chests tomas change {xyz(C)}", "right-click the chest", "change")
    pick(sim, p, D, "Done", "changed")
    sim.check("same-turn", places(sim) == [("pay", A), ("produce", D), ("produce", B)], places(sim))
    click(sim, p, f"chests tomas change {xyz(D)}")
    click(sim, p, "chests cancel", "No chest was chosen", "cancel")
    stand(sim, p, FREE[0] + 0.5, G, FREE[2] + 2.5, FREE)
    p.hotbar(8)  # the wand would mark a corner
    p.click_block(*FREE)
    time.sleep(1)
    sim.check("then-a-chest-opens-again", p.screen is not None and len(places(sim)) == 3, [p.screen, places(sim)])
    p.close_window()
    click(sim, p, f"chests tomas remove {xyz(D)}", "no longer uses that chest", "remove-one-of-two")
    click(sim, p, f"chests tomas remove {xyz(D)}", "no longer on the list", "an-old-list")
    click(sim, p, f"chests tomas remove {xyz(B)}", r"no other chest.*Harvest.*\[Remove it\]", "remove-the-last-asks")
    sim.check("still-there", ("produce", B) in places(sim), places(sim))

    # In plain words
    talk(sim, p, "chat-all", "@tomas show me your chest", "same numbers glow")
    talk(sim, p, "chat-harvest", "@tomas where are your harvest chest", r"harvest chest, 3, 64, 20\..*beam of light")
    look_at_chest(sim, p, A)
    talk(sim, p, "chat-is-this-pay", "@tomas is this your pay chest", "Yes, that is the pay chest")
    look_at_chest(sim, p, B)
    talk(sim, p, "chat-is-that-pay", "@tomas is this your pay chest?", "No. That is the harvest chest")
    look_at_chest(sim, p, FREE)
    talk(sim, p, "chat-not-his", "@tomas rương này là rương gì?", "do not use that chest")
    talk(sim, p, "chat-seed", "@tomas where is the seed chest?", "no such chest")
    sim.check("words-changed-nothing", places(sim) == [("pay", A), ("produce", B)], places(sim))

    # Somebody else's
    q = sim.player("SimBob", 4.5, G, 16.5)
    click(sim, q, "chests tomas", "1 . Pay", "friend-sees-it")
    before = sim.rcon("humanai together")
    sim.rcon("humanai together false")
    click(sim, q, "chests tomas", "Nobody of that name", "stranger-sees-nothing")
    click(sim, q, f"chests tomas sure {xyz(A)}", "no longer on the list", "stranger-removes-nothing")
    click(sim, q, "chests tomas add pay", "no such chest", "stranger-adds-nothing")
    sim.check("untouched", places(sim) == [("pay", A), ("produce", B)], [places(sim), before])
    sim.rcon("humanai together true")

    # Bram's materials need no contract, Mira's labels are on the list as well
    for at in (C, D):
        click(sim, p, "chests bram add supply")
        pick(sim, p, at, "Done.*Materials", f"bram-{at[0]}")
    click(sim, p, f"chests bram up {xyz(D)}")
    sim.check("bram-order", places(sim, "bram") == [("supply", D), ("supply", C)], places(sim, "bram"))
    corners(sim, p, (0, G - 1, 32), (12, G - 1, 38))
    hire(sim, p, "mira", "barnaby", "mira")
    for role, at in (("pay", A), ("drop", FREE)):
        click(sim, p, f"chests mira add {role}")
        pick(sim, p, at, "Done", f"mira-{role}")
    look_at_chest(sim, p, WOOD)
    talk(sim, p, "mira-label", "@mira this chest is for wood", "now holds")
    time.sleep(3)
    click(sim, p, "chests mira", r"1 . Pay.*2 . Shared.*3 . Wood", "mira-list")
    click(sim, p, f"chests mira remove {xyz(WOOD)}", "no longer uses", "mira-label-off")
    time.sleep(2)
    sim.check("mira-forgot", all(at != WOOD for _, at in places(sim, "mira")), places(sim, "mira"))
    click(sim, p, f"chests tomas sure {xyz(B)}", r"no longer uses.*Harvest: none yet", "sure")
    time.sleep(62)
    signs = [k for k in list(p.seen)[labels:] if p.seen[k] == p.seen[fresh[0]]]
    sim.check("numbers-go-after-a-minute", bool(signs) and set(signs) <= set(p.gone), [len(signs), len(set(signs) - set(p.gone))])
    sim.check("no-errors", not sim.log_lines("ChestDesk"), sim.log_lines("ChestDesk")[:4])
