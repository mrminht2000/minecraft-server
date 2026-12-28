"""Hired fighters: price, following, wait, fights, status, extend, level, fall and rest, return, Nether, dismiss with refund."""

import time

from worklib import G, bag, beside, calm, coins, ground, lines, merchants, rejoin, stand, talk


def near(sim, who="Sera"):
    return round(sim.dist(sim.pos(who), sim.pos("SimAnna")), 1)


def run(sim):
    calm(sim)
    ground(sim, -80, -80, 80, 80, 2)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    op = merchants(sim)
    for slot, item in (("head", "iron_helmet"), ("chest", "iron_chestplate"), ("legs", "iron_leggings"), ("feet", "iron_boots"), ("mainhand", "iron_sword")):
        sim.rcon(f"item replace entity SimAnna {'armor' if slot != 'mainhand' else 'weapon'}.{slot} with {item}")
    talk(sim, p, "who", "@thorne who can fight at my side?", "Sera|Finn")
    talk(sim, p, "offer", "@thorne I need a healer", "Elara.*Emeralds")
    talk(sim, p, "offer-no", "@thorne no")
    talk(sim, p, "poor", "@thorne hire Sera", r"Emeralds")
    sim.rcon("give SimAnna emerald 64")
    m0 = coins(bag(sim, "SimAnna"))
    talk(sim, p, "hire", "@thorne thuê Sera", "Sera")
    sim.wait(lambda: sim.pos("Sera"), 15)
    cost = m0 - coins(bag(sim, "SimAnna"))
    sim.check("hired", bool(sim.pos("Sera")), {"cost": cost, "near": near(sim)})
    talk(sim, p, "status", "@sera status", "Level 1")
    talk(sim, p, "ask-extend", "@sera how much to extend 1 hour?", r"\d+")
    sim.check("asking-is-free", m0 - coins(bag(sim, "SimAnna")) == cost, coins(bag(sim, "SimAnna")))
    talk(sim, p, "extend", "@sera gia hạn 1 tiếng", "prepaid|paid")
    paid = m0 - coins(bag(sim, "SimAnna")) - cost
    sim.check("extend-cost", paid == 3 * cost, [paid, cost])
    gaps = []
    for i in range(60):
        sim.rcon(f"tp SimAnna {0.5 + i * 0.9:.1f} {G} {1.5 + (i % 20) * 0.3:.1f}")
        time.sleep(0.2)
        if i % 5 == 4:
            gaps.append(near(sim))
    time.sleep(4)
    sim.check("follows", near(sim) < 7, [gaps, near(sim)])
    talk(sim, p, "wait-here", "@sera wait here", r"guards|here|\w")
    stand(sim, p, 20.5, G, 1.5)
    time.sleep(6)
    sim.check("waits", near(sim) > 18, near(sim))
    talk(sim, p, "follow-far", "@sera follow me")
    sim.wait(lambda: near(sim) < 6, 20)
    sim.check("follows-again", near(sim) < 7, near(sim))

    # Fights: zombies attack the player
    t, kills, hurt = time.time(), 0, []
    for wave in range(8):
        sim.rcon("effect give SimAnna instant_health 1 4 true")
        for dx, dz in ((6, 0), (-6, 0), (0, 6)):
            sim.rcon(f"execute at SimAnna run summon zombie ~{dx} ~ ~{dz} {{PersistenceRequired:1b,Tags:[\"foe\"]}}")
        w = time.time()
        sim.wait(lambda: sim.count("@e[tag=foe]") == 0, 45, 0.5)
        kills += 3 - sim.count("@e[tag=foe]")
        hurt.append([round(time.time() - w, 1), sim.num("Sera", "Health"), sim.num("SimAnna", "Health"), "Sera" in sim.rcon("list")])
        sim.rcon("kill @e[tag=foe]")
    sim.check("survives-24-zombies", hurt[-1][3], hurt)
    if not hurt[-1][3]:
        sim.wait(lambda: "Sera" in sim.rcon("list"), 640, 3)
    sim.check("guards", kills >= 20, {"kills": kills, "of": 24, "waves": hurt, "said": lines(p, t)})
    sim.rcon("execute at SimAnna run summon enderman ~5 ~ ~ {PersistenceRequired:1b,Tags:[\"calm\"]}")
    sim.rcon("execute at SimAnna run summon zombified_piglin ~-5 ~ ~ {PersistenceRequired:1b,Tags:[\"calm\"]}")
    seen, end = [], time.time() + 20
    while time.time() < end:
        row = [round(sim.num(f"@e[type={k},tag=calm,limit=1]", "Health") or 0, 1) for k in ("enderman", "zombified_piglin")]
        row += [sim.rcon(f"data get entity @e[type={k},tag=calm,limit=1] angry_at")[-60:] for k in ("enderman", "zombified_piglin")]
        if not seen or seen[-1][1:] != row:
            seen.append([round(20 - (end - time.time()), 1), *row])
        time.sleep(0.3)
    sim.check("calm-mobs-track", None, seen)
    sim.check("leaves-calm-mobs", sim.num("@e[type=enderman,tag=calm,limit=1]", "Health") == 40.0 and sim.num("@e[type=zombified_piglin,tag=calm,limit=1]", "Health") == 20.0,
              [sim.num("@e[type=enderman,tag=calm,limit=1]", "Health"), sim.num("@e[type=zombified_piglin,tag=calm,limit=1]", "Health"), near(sim)])
    sim.rcon("kill @e[tag=calm]")
    talk(sim, p, "status-after", "@sera how are you?")
    talk(sim, p, "time-left", "@sera còn bao lâu", r"minutes|hour")
    # owner leaves and returns, another world
    p.leave()
    time.sleep(12)
    gone = "Sera" not in sim.rcon("list")
    t = time.time()
    rejoin(sim, p)
    ok = sim.wait(lambda: "Sera" in sim.rcon("list"), 60, 1)
    sim.check("owner-away-and-back", bool(ok), {"left_with_owner": gone, "sec": round(time.time() - t), "said": lines(p, t)})
    # In the field and while waiting (somebody else hired her meanwhile): "go home" asks before paid time is lost
    talk(sim, p, "field-go-home", "@sera về nhà đi", "Shall .* leave for good")
    talk(sim, p, "field-no", "@sera no", r"\w")
    p.leave()
    time.sleep(12)
    sim.rcon("give SimOp emerald 32")
    beside(sim, op, "Thorne")
    talk(sim, op, "other-hires-her", "@thorne hire Sera", "Sera")
    rejoin(sim, p)
    time.sleep(12)
    sim.check("told-she-is-taken", any("when free" in m for m in p.heard_since(time.time() - 14)), p.heard_since(time.time() - 14)[-4:])
    talk(sim, p, "waiting-go-home", "@sera về nhà đi", "Shall .* leave for good")
    talk(sim, p, "waiting-no", "@sera không", r"\w")
    talk(sim, p, "waiting-kept", "@sera status", "Paid for")
    talk(sim, op, "other-dismisses", "@sera dismiss", wait=8)
    stand(sim, p, 0.5, G, 1.5)
    sim.wait(lambda: "Sera" in sim.rcon("list"), 90, 1)
    sim.rcon("execute in the_nether run forceload add 0 0 15 15")
    time.sleep(5)
    sim.rcon("execute in the_nether run fill 0 60 0 15 60 15 netherrack")
    sim.rcon("execute in the_nether run fill 0 61 0 15 66 15 air")
    sim.rcon("execute in the_nether run tp SimAnna 8.5 61 8.5")
    ok = sim.wait(lambda: "nether" in sim.rcon("data get entity Sera Dimension"), 60, 1)
    sim.check("nether", bool(ok), [sim.rcon("data get entity Sera Dimension"), lines(p, t)[-3:]])
    sim.rcon("execute in overworld run tp SimAnna 0.5 64 1.5")
    time.sleep(10)
    m = coins(bag(sim, "SimAnna"))
    talk(sim, p, "dont-leave", "@sera don't leave me", ban="returned to the guildhall")
    talk(sim, p, "dismiss", "@sera dismiss", r"\w", wait=20)
    time.sleep(4)
    r1 = coins(bag(sim, "SimAnna")) - m
    talk(sim, p, "dismiss-again", "@sera dismiss", r"\w")
    time.sleep(3)
    sim.check("refund-once", r1 > 0 and coins(bag(sim, "SimAnna")) - m == r1, {"refund": r1, "prepaid": paid, "after_second": coins(bag(sim, "SimAnna")) - m})
    sim.check("gone", "Sera" not in sim.rcon("list"), sim.rcon("list"))
