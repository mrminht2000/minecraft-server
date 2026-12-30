"""At the end of the paid time: he asks, a yes is paid from the pay chest, "always" needs no question. The director's clock runs eight times as fast."""

import time

from worklib import G, bag, calm, chest, coins, ground, look_at_chest, merchants, put, talk

PAY = (6, G, 6)
TURN = 1200 / 8


def funds(sim):
    return coins(chest(sim, *PAY))


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 40, 40, 2)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    merchants(sim)
    sim.rcon("give SimAnna emerald 16")
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    put(sim, PAY, ("emerald_block", 6))
    sim.rcon("tp SimAnna Thorne")
    time.sleep(1)
    talk(sim, p, "hire", "@thorne hire Finn", "Finn")
    t0 = time.time()
    sim.check("came", bool(sim.wait(lambda: sim.pos("Finn"), 20)))
    look_at_chest(sim, p, PAY)
    talk(sim, p, "set", "@finn đây là rương lương của bạn", "I take my pay from the chest.*54 Emeralds")
    asked = sim.wait(lambda: [m for m in p.heard_since(t0) if "Shall I stay with you" in m], TURN + 20, 0.5)
    sim.check("asks-before-the-end", bool(asked) and time.time() - t0 < TURN, {"after": round(time.time() - t0), "of": TURN, "said": asked})
    sim.check("asking-takes-nothing", funds(sim) == 54, funds(sim))
    talk(sim, p, "yes", "yes", "from your pay chest.*stay|stay.*from your pay chest")
    sim.check("paid", funds(sim) == 54 - 16 and coins(bag(sim, "SimAnna")) == 0, [funds(sim), dict(chest(sim, *PAY))])
    time.sleep(max(0.0, TURN - (time.time() - t0)) + 12)
    sim.check("still-here", bool(sim.pos("Finn")), sim.rcon("list"))
    talk(sim, p, "always", "@finn always extend, don't ask", "I stay on and take my pay")
    t1 = time.time()
    gone = sim.wait(lambda: funds(sim) < 38, TURN + 25, 1)
    time.sleep(4)
    sim.check("goes-on-by-himself", bool(gone) and funds(sim) == 22 and bool(sim.pos("Finn")), {"after": round(time.time() - t1), "left": funds(sim)})
    sim.check("not-asked-again", not any("Shall I stay" in m for m in p.heard_since(t1)), [m for m in p.heard_since(t1)][-5:])
    sim.rcon(f"data merge block {PAY[0]} {PAY[1]} {PAY[2]} {{Items:[]}}")
    left = sim.wait(lambda: not sim.pos("Finn"), TURN + 25, 1)
    sim.check("empty-chest-ends-it", bool(left), p.heard_since(t1)[-5:])
    put(sim, PAY, ("emerald", 20))
    talk(sim, p, "yes-later", "@finn yes", "from your pay chest")
    sim.check("comes-back", bool(sim.wait(lambda: sim.pos("Finn"), 40)), [funds(sim), p.heard_since(time.time() - 30)[-4:]])
