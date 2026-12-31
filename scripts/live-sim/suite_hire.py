"""Hiring like a person: price, yes, which chest, refusals, two owners, Vietnamese, restarts, firing, refunds."""

import time

from worklib import (G, bag, beside, calm, chest, coins, contract, corners, dropped, ground, hire, lines, look_at_chest, merchants, put,
                     rejoin, restart, stand, talk)

PAY, GOODS, FAR, BINH = (20, G, 0), (22, G, 0), (150, G, 0), (20, G, 20)


def money(sim, *chests):
    held = sum(int(contract(sim, c).get("credit", 0)) for c in ("dorin-simanna", "mira-simanna", "tomas-simanna", "dorin-simbinh"))
    return {"bags": coins(bag(sim, "SimAnna")) + coins(bag(sim, "SimBinh")), "chests": sum(coins(chest(sim, *c)) for c in chests),
            "credit": held, "ground": coins(dropped(sim))}


def run(sim):
    calm(sim)
    ground(sim, -60, -60, 170, 60)
    for c in (PAY, GOODS, FAR, BINH):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest")
    sim.rcon(f"fill 34 {G} 6 46 {G + 6} 29 stone")  # something to dig
    a = sim.player("SimAnna", 0.5, G, 1.5)
    b = sim.player("SimBinh", 1.5, G, 2.5)
    merchants(sim)

    talk(sim, a, "who", "@barnaby who can dig tunnels for me?", "Orin")
    beside(sim, a, "Orin")
    talk(sim, a, "price", "@orin how much does a miner cost?", "128")
    talk(sim, a, "no", "@orin no thanks", ban="hired|service")
    sim.check("no-contract-yet", "not_found" in sim.rcon("humanai worker status dorin-simanna"), sim.rcon("humanai worker status dorin-simanna"))
    hire(sim, a, "dorin", "orin", "dorin")
    c = contract(sim, "dorin-simanna")
    sim.check("dorin-hired", c.get("worker") == "dorin" and c.get("has") in ("none", ""), c)
    sim.check("dorin-here", sim.wait(lambda: sim.dist(sim.pos("Dorin"), sim.pos("SimAnna")) < 8, 10), [sim.pos("Dorin"), sim.pos("SimAnna")])
    stand(sim, a, 10.5, G, 10.5, (10.5, 90.0, 11.0))
    talk(sim, a, "sky", "@dorin this one", "Look straight")
    look_at_chest(sim, a, PAY)
    talk(sim, a, "is-it-ok", "@dorin is this chest ok?")
    sim.check("question-takes-nothing", contract(sim, "dorin-simanna").get("has") in ("none", ""), contract(sim, "dorin-simanna"))
    talk(sim, a, "this-one-untagged", "this one", r"pay from the chest at 20, 64, 0")
    talk(sim, a, "same-chest", "@dorin the same chest", r"chest at 20, 64, 0|I dig goes")
    talk(sim, a, "status-no-plan", "@dorin status", r"tunnel should begin|dig north")

    # Vietnamese, second owner at the same time
    beside(sim, b, "Orin")
    talk(sim, b, "vi-price", "@orin thuê Dorin bao nhiêu tiền?", "128")
    talk(sim, b, "vi-yes", "@orin đồng ý", r"line|chest|employer")
    look_at_chest(sim, b, PAY)
    talk(sim, b, "vi-other-chest", "@dorin rương này", "someone else")
    look_at_chest(sim, b, BINH)
    talk(sim, b, "vi-this", "@dorin rương này", r"20, 64, 20")
    stand(sim, b, 30.5, G, 22.5, (30, G - 1, 20))
    talk(sim, b, "vi-place", "@dorin đặt rương ở đây", r"30, 64, 20")
    sim.check("vi-placed", sim.is_block(30, G, 20, "chest") and sim.is_block(30, G + 1, 20, "oak_sign"), sim.rcon("data get block 30 65 20"))
    talk(sim, b, "vi-status", "@dorin tới đâu rồi", r"line|employer|tunnel")

    # Mira: zone with the wand, then chests
    hire(sim, a, "mira", "barnaby", "mira")
    sel = corners(sim, a, (14, G - 1, -6), (34, G - 1, 12))
    sim.check("wand", sel.get("pos1") == "14,63,-6" and sel.get("pos2") == "34,63,12", sel)
    talk(sim, a, "mira-start", "@mira start", r"the same as Dorin")
    talk(sim, a, "mira-same", "@mira the same as Dorin", r"20, 64, 0.*Dorin")
    stand(sim, a, 26.5, G, 4.5, (26, G - 1, 2))
    talk(sim, a, "mira-place", "@mira place a chest here", r"26, 64, 2")
    talk(sim, a, "mira-away-look", "@mira take your chest away", ban="did not work")
    look_at_chest(sim, a, (26, G, 2))
    talk(sim, a, "mira-away", "@mira take your chest away", r"gone again")
    sim.check("mira-chest-gone", sim.is_block(26, G, 2, "air") and sim.is_block(26, G + 1, 2, "air"))
    look_at_chest(sim, a, PAY)
    talk(sim, a, "mira-drop-is-pay", "@mira this one", r"pay chest|sorted away|Mira empties")
    look_at_chest(sim, a, GOODS)
    talk(sim, a, "mira-drop", "@mira this one", r"22, 64, 0")

    # Tomas: the owner does not answer; far chest; empty pay chest
    hire(sim, a, "tomas", "freya", "tomas")
    corners(sim, a, (-20, G - 1, 20), (-10, G - 1, 30))
    talk(sim, a, "tomas-start", "@tomas start", r"chest")
    t = time.time()
    time.sleep(25)
    sim.check("tomas-patience", None, {"said while waiting 25 s": lines(a, t), "online": sim.rcon("list")})
    talk(sim, a, "tomas-asks-again", "@tomas status", r"[Ww]hich chest")
    look_at_chest(sim, a, FAR)
    talk(sim, a, "far-chest", "@tomas this one", r"150, 64, 0")     # a pay chest may stand anywhere
    talk(sim, a, "same-as-mira", "@tomas use the same chest as Mira", r"22, 64, 0")     # for the harvest: the one she empties
    talk(sim, a, "tomas-status", "@tomas status")

    # No money: dig order, nothing happens until he is paid
    stand(sim, a, 40.5, G, 30.5)
    talk(sim, a, "plan", "@dorin dig north 20 blocks", r"120 blocks, 1 Emerald")
    talk(sim, a, "plan-yes", "@dorin yes", ban="did not work")
    time.sleep(12)
    talk(sim, a, "unpaid", "@dorin status", r"[Ee]merald|empty")
    put(sim, PAY, ("emerald", 10))
    t = time.time()
    sim.wait(lambda: int(contract(sim, "dorin-simanna").get("units", 0)) > 0, 60, 1)
    sim.check("starts-after-pay", int(contract(sim, "dorin-simanna").get("units", 0)) > 0, [round(time.time() - t, 1), contract(sim, "dorin-simanna")])
    talk(sim, a, "stop", "@dorin stop", r"rest until")
    u = contract(sim, "dorin-simanna").get("units")
    time.sleep(10)
    sim.check("stopped", contract(sim, "dorin-simanna").get("units") == u, [u, contract(sim, "dorin-simanna")])
    talk(sim, a, "stop-status", "@dorin status", r"told me to rest")
    talk(sim, a, "continue", "@dorin continue", r"Back to work|line")

    # Break the pay chest
    before = money(sim, PAY, BINH)
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} air destroy")
    t = time.time()
    with sim.fast(4):
        time.sleep(10)
    sim.check("pay-chest-broken", None, lines(a, t))
    talk(sim, a, "pay-chest-broken-status", "@mira status", r"[Ww]hich chest|cannot find my pay")
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest")
    look_at_chest(sim, a, PAY)
    talk(sim, a, "for-everyone", "@dorin this is the pay chest for everyone", r"pays .*(Mira|Tomas)")
    talk(sim, a, "money-status", "@mira status")
    sim.check("money-1", None, [before, money(sim, PAY, BINH)])
    put(sim, PAY, ("emerald", 6))

    # Leave, come back, restarts of both sides
    a.leave()
    time.sleep(8)
    sim.check("offline-works-on", None, [sim.rcon("list"), contract(sim, "dorin-simanna")])
    time.sleep(8)
    t = time.time()
    rejoin(sim, a)
    time.sleep(10)
    sim.check("welcome-back", None, lines(a, t))
    restart(sim, "ai-director")
    sim.check("npcs-stay-over-director-restart", all(n in sim.rcon("list") for n in ("Barnaby", "Orin", "Freya")), sim.rcon("list"))
    talk(sim, a, "after-director-restart", "@tomas status", r"[Ww]hich chest|field|harvest", wait=40)
    restart(sim, "mc")
    rejoin(sim, a)
    rejoin(sim, b)
    time.sleep(25)
    for w in ("dorin", "mira", "tomas"):
        talk(sim, a, f"after-server-restart-{w}", f"@{w} status", r"\w", wait=30)
        sim.check(f"contract-after-restart-{w}", contract(sim, f"{w}-simanna").get("id") == f"{w}-simanna", contract(sim, f"{w}-simanna"))
    sim.check("who-is-here", None, sim.rcon("list"))

    # A friend beside: "ok" may be meant for him
    look_at_chest(sim, a, PAY)
    stand(sim, b, PAY[0] + 2.5, G, PAY[2] + 4.5)
    time.sleep(6)
    talk(sim, a, "friend-ask", "@dorin you're fired", r"End our contract")
    b.say("SimAnna, shall we go?")
    time.sleep(1)
    talk(sim, a, "friend-ok", "ok", ban="over", wait=6)
    sim.check("friend-ok-ends-nothing", contract(sim, "dorin-simanna").get("id") == "dorin-simanna", contract(sim, "dorin-simanna"))
    talk(sim, a, "friend-tagged-no", "@dorin no", "nothing changes")
    stand(sim, b, 1.5, G, 40.5)
    time.sleep(6)
    # Fire all, money back
    before = money(sim, PAY, BINH)
    for w in ("dorin", "mira", "tomas"):
        talk(sim, a, f"fire-{w}", f"@{w} you're fired", r"End our contract")
        talk(sim, a, f"fire-{w}-yes", "yes", r"over")
        sim.check(f"fired-{w}", "not_found" in sim.rcon(f"humanai worker status {w}-simanna"), sim.rcon(f"humanai worker status {w}-simanna"))
    time.sleep(3)
    after = money(sim, PAY, BINH)
    sim.check("refund", sum(before.values()) - sum(after.values()) in (0, 1), [before, after])
    talk(sim, a, "after-fire", "@dorin hello", r"no contract")
    talk(sim, b, "vi-turn", "@dorin status")
    talk(sim, b, "vi-fire", "@dorin cho anh nghỉ việc", r"End our contract")
    talk(sim, b, "vi-fire-yes", "@dorin ừ", r"over")
    time.sleep(5)
    sim.check("nobody-left", all(w not in sim.rcon("list") for w in ("Dorin", "Mira", "Tomas")), sim.rcon("list"))
