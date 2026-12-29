"""Odette with real villagers: she comes by herself, sells, fee, daily cap, reserve, no buyer, errands, report, refund."""

import re
import time

from worklib import (G, bag, calm, chest, coins, contract, dropped, fill, ground, kv, lines, look_at_chest, put, rejoin, stand, talk)

PAY, STOCK = (10, G, -6), (12, G, -6)
CID = "odette-simanna"
BUYS = {"farmer": (("wheat", 20), ("carrot", 22)), "librarian": (("paper", 24),), "fletcher": (("stick", 32),), "cleric": (("rotten_flesh", 32),)}
JOBS = ("farmer", "farmer", "farmer", "librarian", "fletcher", "cleric")


def status(sim):
    return kv(sim.rcon(f"humanai odette status {CID}"))


def run(sim):
    calm(sim)
    ground(sim, -60, -60, 60, 60)
    fill(sim, 0, G, 0, 16, G, 8, "oak_fence outline")
    sim.rcon(f"fill 1 {G} 1 15 {G} 7 air")
    for i, job in enumerate(JOBS):
        deals = ",".join(f'{{buy:{{id:"minecraft:{item}",count:{n}}},sell:{{id:"minecraft:emerald",count:1}},maxUses:16,xp:2,priceMultiplier:0.05f}}'
                         for item, n in BUYS[job])
        sim.rcon(f'summon villager {2 + 2 * i} {G} 4 {{PersistenceRequired:1b,Xp:80,VillagerData:{{level:3,profession:"minecraft:{job}",type:"minecraft:plains"}},Offers:{{Recipes:[{deals}]}}}}')
        sim.rcon(f"setblock {2 + 2 * i} {G} 7 {dict(farmer='composter', librarian='lectern', fletcher='fletching_table', cleric='brewing_stand')[job]}")
    p = sim.player("SimAnna", 8.5, G, -3.5)
    for c in (PAY, STOCK):
        sim.rcon(f"setblock {c[0]} {c[1]} {c[2]} chest[facing=south]")
    talk(sim, p, "too-early", "@odette hello", "Trade with a real villager")
    # Sell to a villager once, with a real trade window
    sim.rcon("give SimAnna wheat 64")
    sim.rcon("give SimAnna potato 64")
    sim.rcon("give SimAnna carrot 64")
    vil = sim.uuid("@e[type=villager,limit=1,sort=nearest,x=2,y=64,z=4]")
    vpos = sim.pos("@e[type=villager,limit=1,sort=nearest,x=2,y=64,z=4]")
    stand(sim, p, vpos[0], G, vpos[2] - 1.2)
    sent = p.interact(vil)
    time.sleep(1)
    window = p.screen
    offers = sim.rcon("data get entity @e[type=villager,limit=1,sort=nearest,x=2,y=64,z=4] Offers.Recipes")
    for i in range(4):
        p.trade(i)
        time.sleep(0.5)
    p.close_window()
    time.sleep(0.5)
    sim.check("trade-window", bool(window) and coins(bag(sim, "SimAnna")) > 0, {"sent": sent, "window": window, "why": p.why, "bag": dict(bag(sim, "SimAnna")), "offers": offers[:500]})
    if p.closed:
        rejoin(sim, p)
    if not coins(bag(sim, "SimAnna")):  # the window did not work: let the villager remember a trade anyway
        u = re.search(r"\[I;[^\]]+\]", sim.rcon("data get entity SimAnna UUID"))[0]
        sim.rcon(f'data modify entity @e[type=villager,limit=1,sort=nearest,x=2,y=64,z=4] Gossips append value {{Type:"trading",Value:2,Target:{u}}}')
    stand(sim, p, 8.5, G, -3.5)
    enc = ""
    t = time.time()
    for _ in range(40):
        enc = sim.rcon("humanai odette checkencounter SimAnna true")
        if enc.startswith("ENCOUNTER") or "busy" in enc:
            break
        time.sleep(1)
    sim.check("encounter", enc.startswith("ENCOUNTER") or "busy" in enc, enc)
    sim.wait(lambda: any("My cut is" in m for m in lines(p, t)), 20, 0.5)
    time.sleep(2)
    sim.check("pitch", any("My cut is" in m for m in lines(p, t)), [lines(p, t), sim.pos("Odette"), sim.pos("SimAnna"), sim.rcon("list")])
    talk(sim, p, "explain", "@odette what do you want from me?", "30%")
    talk(sim, p, "yes", "@odette yes", "pay")
    look_at_chest(sim, p, PAY)
    talk(sim, p, "pay", "@odette this one", "10, 64, -6")
    look_at_chest(sim, p, STOCK)
    talk(sim, p, "stock", "@odette this one", "12, 64, -6")
    put(sim, STOCK, ("wheat", 896), ("paper", 192), ("stick", 256), ("cobblestone", 64), ("rotten_flesh", 128))
    talk(sim, p, "ask-sell", "@odette can you sell cobblestone?")
    talk(sim, p, "sell", "@odette sell wheat, keep 2 stacks", "wheat and keep 128")
    talk(sim, p, "sell-vi", "@odette bán giấy và que đi", "paper")
    t0, before = time.time(), chest(sim, *STOCK) + chest(sim, *PAY)
    sim.wait(lambda: coins(chest(sim, *PAY)) > 0, 60, 0.5)
    sim.check("first-sale-sec", coins(chest(sim, *PAY)) > 0, round(time.time() - t0, 1))
    talk(sim, p, "status", "@odette hôm nay bán được bao nhiêu?", r"[Ss]old .*wheat|Sold for")
    marks = []
    while time.time() - t0 < 300:
        s = status(sim)
        marks.append([round(time.time() - t0), s.get("earnedToday"), s.get("done"), chest(sim, *STOCK)["wheat"]])
        if s.get("done") not in (None, "none"):
            break
        time.sleep(10)
    s = status(sim)
    stock, pay = chest(sim, *STOCK), chest(sim, *PAY)
    sim.check("sales", int(s.get("earnedToday", 0)) > 0, {"sec": round(time.time() - t0), "status": s, "track": marks, "stock": dict(stock), "pay": dict(pay), "said": lines(p, t0)})
    sim.check("reserve-kept", stock["wheat"] >= 128, stock["wheat"])
    sold = {k: n - stock[k] for k, n in (("wheat", 896), ("paper", 192), ("stick", 256))}
    worth = sold["wheat"] // 20 + sold["paper"] // 24 + sold["stick"] // 32
    sim.check("money-adds-up", worth >= coins(pay) > 0 and coins(pay) >= int(worth * 0.7) - 2, {"sold": sold, "worth": worth, "paid": coins(pay), "fee_pct": s.get("fee")})
    sim.check("cobble-untouched", stock["cobblestone"] == 64, dict(stock))
    sim.check("fee", None, {"net": s.get("net"), "pay": coins(pay), "contract": contract(sim, CID), "vil": sim.rcon("humanai odette villagers " + CID)[:600]})
    talk(sim, p, "status-2", "@odette status", r"\w")
    talk(sim, p, "nobody-buys", "@odette sell cobblestone", r"no villager who buys")
    time.sleep(20)
    talk(sim, p, "nobody-buys-status", "@odette status")
    talk(sim, p, "revoke", "@odette stop selling sticks", "not sell stick")
    talk(sim, p, "errand", "@odette hôm nay có việc gì không?", "errand")
    talk(sim, p, "errand-other", "@odette change quest", "instead")
    talk(sim, p, "errand-again", "@odette change quest", "already changed")
    st = sim.rcon("humanai odette queststatus SimAnna")
    sim.check("errand-state", None, st)
    talk(sim, p, "hand-in", "@odette turn in", r"\w")
    # New day: cap and stock again; owner offline at the end of the order
    put(sim, STOCK, ("wheat", 256))
    p.leave()
    time.sleep(60)
    t = time.time()
    rejoin(sim, p)
    time.sleep(12)
    sim.check("news-after-return", None, [lines(p, t), status(sim)])
    talk(sim, p, "fire", "@odette you're fired", "End our contract")
    talk(sim, p, "fire-yes", "@odette yes", "over")
    time.sleep(3)
    sim.check("end", None, [dict(bag(sim, "SimAnna")), dict(chest(sim, *STOCK)), dict(chest(sim, *PAY)), dict(dropped(sim)), sim.mspt()])
