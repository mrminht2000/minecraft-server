"""Mercy live: spared at two hearts, paying, refusing, silence, treachery, no mercy from a boss, rank shown."""

import time

from novicelib import arena, beaten, call, db, gone, heard, provoke, reset, slay, strike
from worklib import bag, coins, dropped, rejoin, talk


def lost(sim, p, npc, emeralds):
    """Start a fight as a beginner and lose it. Returns (how it ended, health then, log mark, time)."""
    reset(sim, p)
    sim.rcon(f"clear {p.name}")
    if emeralds:
        sim.rcon(f"give {p.name} minecraft:emerald {emeralds}")
    mark, t = sim.log_mark(), time.time()
    if not call(sim, p, npc):
        return "", None, mark, t
    provoke(sim, p, npc)
    end = beaten(sim, p, npc, mark)
    return end, sim.num(p.name, "Health"), mark, t


def pays(sim, p):
    end, health, mark, t = lost(sim, p, "garrett", 12)
    sim.check("spared", end == "spared" and health and 3.0 <= health <= 8.0, {"end": end, "health": health, "said": heard(p, t)[-5:]})
    time.sleep(2.0)
    h = sim.num(p.name, "Health")
    sim.check("asks", any("Emerald" in m for m in heard(p, t)), heard(p, t)[-4:])
    p.say("give")
    sim.wait(lambda: coins(bag(sim, p.name)) == 4, 8)
    sim.check("pays-8-of-12", coins(bag(sim, p.name)) == 4, coins(bag(sim, p.name)))
    sim.check("npc-holds-still", h == sim.num(p.name, "Health") or (sim.num(p.name, "Health") or 0) >= h, [h, sim.num(p.name, "Health")])
    sim.check("npc-leaves", gone(sim, "garrett"), sim.log_lines("DISENGAGE_NEUTRAL Garrett", mark)[-1:])
    sim.check("nobody-died", p.deaths == 0 and not sim.log_lines("NPC_VICTORY Garrett", mark), p.deaths)
    talk(sim, p, "rank", "!rep", "PvP Rank .*Recruit")


def silent(sim, p):
    end, _, mark, t = lost(sim, p, "riven", 3)
    since = time.time()
    sim.wait(lambda: coins(bag(sim, p.name)) == 0, 25)
    sec = time.time() - since
    sim.check("silence-takes-emeralds", end == "spared" and coins(bag(sim, p.name)) == 0 and 13 <= sec <= 19, {"end": end, "sec": round(sec, 1), "said": heard(p, t)[-3:]})
    sim.check("silence-npc-leaves", gone(sim, "riven"), p.deaths)


def empty(sim, p):
    end, _, _, t = lost(sim, p, "corvus", 0)
    sim.check("nothing-to-give", end == "spared" and gone(sim, "corvus"), heard(p, t)[-3:])


def refuses(sim, p):
    end, _, mark, t = lost(sim, p, "bjorn", 5)
    deaths = p.deaths
    time.sleep(1.5)
    p.say("refuse")
    sim.wait(lambda: p.deaths > deaths, 60)
    sim.check("refusing-means-fighting", end == "spared" and p.deaths > deaths, {"end": end, "said": heard(p, t)[-4:]})
    sim.check("no-second-mercy", len(sim.log_lines("MERCY Bjorn SPARES", mark)) == 1, sim.log_lines("NPC_VICTORY Bjorn", mark)[-1:])
    gone(sim, "bjorn")
    time.sleep(3)


def refuses_with_the_sword(sim, p):
    end, _, mark, t = lost(sim, p, "zahir", 5)
    time.sleep(2)
    strike(sim, p, "zahir")
    got = sim.wait(lambda: sim.log_lines(f"MERCY_REFUSED Zahir BY {p.name}", mark), 5)
    sim.check("a-blow-is-a-refusal", end == "spared" and bool(got), {"end": end, "said": heard(p, t)[-3:]})
    sim.rcon("kill @e[type=item]")
    line = slay(sim, p, "zahir", mark)
    time.sleep(3)
    left = dropped(sim)
    sim.check("spared-then-won-pays-nothing", bool(line) and not left and sim.count("@e[type=experience_orb]") == 0,
              {"line": line, "left": dict(left), "said": heard(p, t)[-3:]})


def betrays(sim, p):
    end, _, mark, t = lost(sim, p, "vexia", 9)
    time.sleep(1.5)
    p.say("give")
    sim.wait(lambda: coins(bag(sim, p.name)) == 1, 8)
    time.sleep(1.3)
    for _ in range(4):
        strike(sim, p, "vexia")
        if sim.log_lines("MERCY_BETRAYED Vexia", mark):
            break
        time.sleep(0.5)
    sim.check("betrayed", end == "spared" and bool(sim.log_lines("MERCY_BETRAYED Vexia", mark)), {"end": end, "said": heard(p, t)[-4:]})
    h = sim.num(p.name, "Health")
    back = sim.wait(lambda: (sim.num(p.name, "Health") or 0) < (h or 0) or p.deaths > 0 and sim.log_lines("NPC_VICTORY Vexia", mark), 40)
    sim.check("she-comes-back", bool(back), [h, sim.num(p.name, "Health"), p.deaths])
    sim.check("never-again-for-days", "vexia" in db("SELECT npc_id, never_until FROM pvp_mercy WHERE never_until > 0"), db("SELECT npc_id, never_until FROM pvp_mercy WHERE never_until > 0"))
    sim.wait(lambda: not sim.pos("Vexia"), 60, 1)
    end, _, _, t = lost(sim, p, "vexia", 9)
    sim.check("no-mercy-after-treachery", end == "killed", {"end": end, "said": heard(p, t)[-3:]})
    gone(sim, "vexia")


def boss(sim, p):
    end, _, _, t = lost(sim, p, "kaelen", 9)
    sim.check("a-boss-never-spares", end == "killed", {"end": end, "coins": coins(bag(sim, p.name)), "said": heard(p, t)[-3:]})
    gone(sim, "kaelen")


def dies_or_leaves_during_the_talk(sim, p):
    for npc, how in (("sylas", "dies"), ("kiana", "leaves")):
        end, _, _, t = lost(sim, p, npc, 5)
        time.sleep(2)
        if how == "dies":
            sim.rcon(f"damage {p.name} 1000 minecraft:lava")
        else:
            p.leave()
        time.sleep(17)
        if how == "leaves":
            rejoin(sim, p)
        time.sleep(2)
        sim.check(f"who-{how}-pays-nothing", end == "spared" and coins(bag(sim, p.name)) == 5, {"end": end, "coins": coins(bag(sim, p.name)), "said": heard(p, t)[-4:]})
        sim.check(f"npc-goes-when-he-{how}", gone(sim, npc, 40), sim.log_lines("DISENGAGE_NEUTRAL", 0)[-1:])


def hidden_kit(sim, p):
    """Called naked, then netherite for the fight."""
    db("DELETE FROM pvp_mercy")
    reset(sim, p)
    sim.rcon(f"clear {p.name}")
    before = db("SELECT level, progress FROM pvp_ranks WHERE player = 'simop'")
    mark, t = sim.log_mark(), time.time()
    if not call(sim, p, "garrett"):
        return
    for slot, piece in (("head", "helmet"), ("chest", "chestplate"), ("legs", "leggings"), ("feet", "boots")):
        sim.rcon(f"item replace entity {p.name} armor.{slot} with minecraft:netherite_{piece}")
    sim.rcon(f"item replace entity {p.name} weapon.mainhand with minecraft:netherite_sword")
    line = slay(sim, p, "garrett", mark)
    time.sleep(3)
    after = db("SELECT level, progress FROM pvp_ranks WHERE player = 'simop'")
    sim.check("hidden-kit-wins-no-credit", bool(line) and before == after and any("far weaker fighter" in m for m in heard(p, t)), [before, after, heard(p, t)[-4:]])


def wins(sim, p):
    db("DELETE FROM pvp_mercy")
    db("DELETE FROM match_history")  # after all those defeats the foes would ease off, and count for less
    for n in (1, 2):
        reset(sim, p)
        mark, t = sim.log_mark(), time.time()
        if call(sim, p, "garrett"):
            line = slay(sim, p, "garrett", mark)
            time.sleep(3)
            sim.check(f"win-{n}", bool(line), {"line": line, "shares": sim.log_lines("FIGHT_SHARES", mark)[-1:], "said": heard(p, t)[-4:]})
    sim.check("rank-announced", any("Warrior now" in m for m in heard(p, t)), heard(p, t)[-5:])
    talk(sim, p, "rank-after", "!rep", "PvP Rank .*Warrior")


def run(sim):
    p = arena(sim)
    for part in (pays, silent, empty, refuses, refuses_with_the_sword, betrays, boss, dies_or_leaves_during_the_talk, hidden_kit, wins):
        sim.case(part, p)
