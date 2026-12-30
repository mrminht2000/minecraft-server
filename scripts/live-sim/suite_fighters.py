"""Captain Thorne's fighters: what he says about them, their pay chest, tactics, and Elara's potions on a running employer."""

import math
import time

from fighter import Fighter
from worklib import G, bag, calm, chest, coins, ground, lines, merchants, put, stand, talk

PAY = (30, G, 30)


def join(sim, name, x, z):
    p = Fighter(name, sim.packets).join()
    sim.players.append(p)
    sim.rcon(f"gamemode survival {name}")
    sim.rcon(f"tp {name} {x} {G} {z}")
    time.sleep(1)
    p.floor = float(G)
    return p


class Runs:
    """Runs in a wide circle, and now and then turns."""

    def __init__(self, cx, cz, r):
        self.cx, self.cz, self.r, self.n, self.way = cx, cz, r, 0, 1

    def __call__(self, me):
        self.n += 1
        if self.n % 130 == 0:
            self.way = -self.way
        a = math.atan2(me.pos[2] - self.cz, me.pos[0] - self.cx) + self.way * 0.25
        me.look_at(self.cx + self.r * math.cos(a), me.pos[1] + 1.6, self.cz + self.r * math.sin(a))
        me.move = (1.0, 0.0, self.n % 40 == 0, True)


def hire(sim, p, name, tier="elite"):
    sim.rcon(f"give {p.name} emerald_block 8")
    sim.rcon(f"tp {p.name} Thorne")
    time.sleep(0.6)
    talk(sim, p, f"hire-{name}", f"@thorne hire {tier} {name}", name)
    return bool(sim.wait(lambda: sim.pos(name), 20))


def hp(sim, who):
    return sim.num(who, "Health") or 0.0


def run(sim):
    calm(sim)
    ground(sim, -60, -60, 100, 60, 2)
    p, q = join(sim, "SimAnna", 0.5, 1.5), join(sim, "SimBert", 4.5, 1.5)
    merchants(sim)
    sim.rcon("tp SimAnna Thorne")
    time.sleep(1)
    # --- what Thorne says
    talk(sim, p, "all", "@thorne thông tin các NPC có thể thuê", "Sera.*Finn.*Elara.*Garrick.*Recruit 8")
    talk(sim, p, "one", "@thorne tell me about Elara", "Healing and speed potions.*Level 1.*Free now", ban="Garrick|Finn")
    talk(sim, p, "one-vi", "@thorne Finn làm được gì?", "Bow, arrows", ban="Garrick|Elara")
    talk(sim, p, "other-merchant", "@barnaby who is Garrick?", "Thorne.*warhorse|warhorse.*Thorne")
    books = p.books
    talk(sim, p, "book", "@thorne catalogue", "Take this book")
    held = next((s for s in range(9) if "mc1_catalog" in sim.rcon(f"data get entity SimAnna Inventory[{{Slot:{s}b}}]")), None)
    text = sim.rcon(f"data get entity SimAnna Inventory[{{Slot:{held}b}}]") if held is not None else ""
    sim.check("book-pages", all(w in text for w in ("Garrick", "Elara", "Tomas", "Hire through Freya", "Free now")), text[:1500])
    if held is not None:
        p.hotbar(held)
        time.sleep(0.4)
        p.use()
        sim.wait(lambda: p.books > books, 6)
    sim.check("book-opens-again", p.books > books, p.books - books)
    # --- the pay chest
    sim.check("hired-elara", hire(sim, p, "Elara"), sim.rcon("list"))
    sim.rcon("clear SimAnna")
    sim.rcon(f"setblock {PAY[0]} {PAY[1]} {PAY[2]} chest[facing=south]")
    stand(sim, p, PAY[0] + 0.5, G, PAY[2] + 2.5)
    p.rot = (180.0, 30.0)
    talk(sim, p, "where-none", "@elara where is your pay chest?", "no such chest|no chest yet")
    talk(sim, p, "extend-poor", "@elara extend 1 turn", "need 32 Emeralds")
    put(sim, PAY, ("emerald", 5), ("emerald_block", 12))
    p.look_at(PAY[0] + 0.5, G + 0.5, PAY[2] + 0.5)
    time.sleep(0.5)
    talk(sim, p, "set", "@elara this is your pay chest", "take my pay from the chest at 30, 64, 30.*113 Emeralds")
    talk(sim, p, "is-it", "@elara is this your pay chest?", "Yes, that is the pay chest")
    talk(sim, p, "extend", "@elara gia hạn 1 lượt", "from your pay chest.*32E")
    left = coins(chest(sim, *PAY))
    sim.check("exactly-paid", left == 81 and coins(bag(sim, "SimAnna")) == 0, {"left": left, "chest": dict(chest(sim, *PAY))})
    talk(sim, p, "status", "@elara status", "pay chest holds 81")
    t = time.time()
    p.command("chests elara")
    time.sleep(1)
    sim.check("panel", any("Pay" in m and "[Find]" in m for m in lines(p, t)), lines(p, t))
    t = time.time()
    q.command("ally elara evade")
    time.sleep(1)
    sim.check("a-friend-may-click", any("Avoid" in m for m in lines(q, t)), lines(q, t))
    # --- Elara's potions on a runner, enemies close by
    talk(sim, p, "defend", "@elara be defensive", "I guard you")
    potions(sim, p)
    sim.rcon("kill @e[tag=foe]")
    # --- tactics, with somebody who fights
    sim.check("hired-sera", hire(sim, q, "Sera"), sim.rcon("list"))
    tactics(sim, q)
    talk(sim, q, "ask-tactic", "@sera chiến thuật hiện tại là gì?", "strike back only|I only strike back.*Avoid.*Defend.*Aggressive.*Counter")
    sim.check("errors", not sim.log_lines("Tick error"), sim.log_lines("Tick error")[:3])
    for who in ("Elara", "Sera"):
        (p if who == "Elara" else q).say(f"@{who.lower()} dismiss")
        time.sleep(4)


def potions(sim, p):
    sim.rcon("tp SimAnna 0.5 64 1.5")
    sim.rcon("tp Elara 3.5 64 1.5")
    time.sleep(2)
    sim.rcon("humanai companionv2 gear Elara elite 4")
    sim.rcon("effect give SimAnna minecraft:resistance infinite 2 true")
    p.brain = Runs(0.5, 0.5, 12)
    rows, t_end, mark = [], time.time() + 100, sim.log_mark()
    for k in range(4):      # living enemies at his heels: they must not be healed or hastened
        sim.rcon(f"summon vindicator {6 + 2 * k} {G} {6 - 3 * k} {{PersistenceRequired:1b,Tags:[\"foe\"],Health:12.0f}}")
    n, foes_healed, foes_fast = 0, 0, 0
    while time.time() < t_end and n < 8:
        if hp(sim, "SimAnna") > 11:
            sim.rcon("damage SimAnna 9 minecraft:out_of_world")
        before, t0 = hp(sim, "SimAnna"), time.time()
        got = sim.wait(lambda: len(sim.log_lines("ALLY_POTION Elara", mark)) > n, 25, 0.05)
        if not got:
            sim.rcon("humanai companionv2 gear Elara elite 4")      # fresh potions
            continue
        n = len(sim.log_lines("ALLY_POTION Elara", mark))
        line, best, fast = sim.log_lines("ALLY_POTION Elara", mark)[-1], before, False
        end = time.time() + 1.4
        while time.time() < end:
            best = max(best, hp(sim, "SimAnna"))
            fast = fast or "speed" in sim.rcon("data get entity SimAnna active_effects")
            time.sleep(0.05)
        rows.append({"after": round(time.time() - t0, 1), "dist": line.rsplit("dist=", 1)[-1], "from": round(before, 1), "to": round(best, 1), "speed": fast})
        foes_fast += sim.count("@e[tag=foe,nbt={active_effects:[{id:\"minecraft:speed\"}]}]")
        foes_healed += sim.count("@e[tag=foe,nbt={Health:24.0f}]")
        sim.rcon("humanai companionv2 gear Elara elite 4")
    p.brain, p.move = None, (0.0, 0.0, False, False)
    good = [r for r in rows if r["to"] >= r["from"] + 3 or r["speed"]]
    sim.check("potions-find-the-runner", len(rows) >= 5 and len(good) >= 0.85 * len(rows), rows)
    sim.check("enemies-get-nothing", foes_healed == 0 and foes_fast == 0, [foes_healed, foes_fast])


def tactics(sim, q):
    def foes(*at, extra=""):
        sim.rcon("kill @e[tag=foe]")
        for x, z in at:
            sim.rcon(f"summon zombie {x} {G} {z} {{PersistenceRequired:1b,Tags:[\"foe\"],equipment:{{head:{{id:\"stone_button\",count:1}}}}{extra}}}")

    def ready():
        sim.rcon("effect give SimBert instant_health 1 4 true")
        sim.rcon("tp SimBert 60.5 64 0.5")
        time.sleep(0.3)
        sim.rcon("tp Sera 61.5 64 1.5")
        time.sleep(1.5)

    def alive():
        return sim.count("@e[tag=foe]")

    talk(sim, q, "t-aggressive", "@sera attack everything", "attack every monster")
    ready()
    foes((71.5, 0.5), extra=",NoAI:1b")
    sim.check("aggressive-goes-for-it", bool(sim.wait(lambda: alive() == 0, 20)), alive())
    talk(sim, q, "t-defend", "@sera phòng thủ", "I guard you")
    ready()
    foes((71.5, 0.5), extra=",NoAI:1b")
    time.sleep(8)
    sim.check("defend-leaves-the-far-one", alive() == 1 and sim.dist(sim.pos("Sera"), sim.pos("SimBert")) < 8, [alive(), sim.pos("Sera")])
    foes((65.5, 0.5), extra=",NoAI:1b")
    sim.check("defend-takes-the-near-one", bool(sim.wait(lambda: alive() == 0, 20)), alive())
    talk(sim, q, "t-counter", "@sera chỉ phản công", "struck us first")
    ready()
    foes((64.5, 0.5), extra=",NoAI:1b")
    time.sleep(7)
    sim.check("counter-waits", alive() == 1, alive())
    foes((64.5, 0.5))
    sim.rcon("effect give SimBert minecraft:resistance 60 2 true")
    sim.check("counter-strikes-back", bool(sim.wait(lambda: alive() == 0, 30)), alive())
    talk(sim, q, "t-evade", "@sera avoid fights", "keep out of every fight")
    ready()
    foes((66.5, 0.5), (66.5, 3.5))
    life, least = hp(sim, "Sera"), 99.0
    end = time.time() + 14
    while time.time() < end:
        near = [sim.dist(sim.pos("Sera"), sim.pos("@e[tag=foe,limit=1,sort=arbitrary]"))]
        least = min(least, *near)
        time.sleep(0.3)
    sim.check("evade-fights-nobody", alive() == 2, alive())
    sim.check("evade-keeps-away", None, {"closest": round(least, 1), "life": [life, hp(sim, "Sera")]})
    sim.rcon("kill @e[tag=foe]")
    talk(sim, q, "t-back", "@sera counter", "struck us first")
    sim.rcon("effect clear SimBert")
