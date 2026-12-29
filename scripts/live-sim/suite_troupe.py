"""What the new NPCs do besides fighting: greet, duel by agreement, give up and leave, travel in pairs. One real client."""

import time

from novicelib import arena, call, db, gone, heard, provoke, reset, slay, strike
from worklib import bag, talk


def dressed(sim, p, kit="iron"):
    for slot, piece in (("head", "helmet"), ("chest", "chestplate"), ("legs", "leggings"), ("feet", "boots")):
        sim.rcon(f"item replace entity {p.name} armor.{slot} with minecraft:{kit}_{piece}")
    sim.rcon(f"item replace entity {p.name} hotbar.0 with minecraft:{kit}_sword")
    p.hotbar(0)


def pip(sim, p):
    for n in (1, 2):
        reset(sim, p)
        dressed(sim, p)
        mark, t = sim.log_mark(), time.time()
        if not call(sim, p, "pip"):
            return
        sim.rcon(f"effect give {p.name} minecraft:strength 60 3 true")
        sim.rcon(f"effect give {p.name} minecraft:resistance 60 4 true")
        for _ in range(30):
            if sim.log_lines("SURRENDERED Pip TO", mark):
                break
            strike(sim, p, "pip")
            time.sleep(0.7)
        time.sleep(1)
        alive = sim.pos("Pip") is not None
        h = sim.num("Pip", "Health")
        strike(sim, p, "pip")
        sim.check(f"pip-gives-up-{n}", bool(sim.log_lines("SURRENDERED Pip TO", mark)) and alive and not sim.log_lines("KILLED Pip", mark), heard(p, t)[-5:])
        sim.check(f"nobody-hurts-him-then-{n}", h == sim.num("Pip", "Health") or sim.pos("Pip") is None, [h, sim.num("Pip", "Health")])
        sim.check(f"pip-walks-off-{n}", gone(sim, "pip", 30), sim.log_lines("DISENGAGE_NEUTRAL Pip", mark)[-1:])
        said = " ".join(heard(p, t))
        sim.check(f"pip-pays-{n}", ("Spoils from" in said) if n == 1 else ("nothing more to give today" in said and "Spoils from" not in said), heard(p, t)[-4:])
    sim.check("bounties", None, db("SELECT * FROM bandit_kills") if "bandit_kills" in db("SELECT name FROM sqlite_master") else "")
    talk(sim, p, "rank", "!rep", "Warrior")


def rosalind(sim, p):
    reset(sim, p)
    mark, t = sim.log_mark(), time.time()
    if call(sim, p, "rosalind"):
        pos = sim.pos("Rosalind")
        sim.rcon(f"tp {p.name} {pos[0] + 4:.1f} {pos[1]:.1f} {pos[2]:.1f}")
        ok = sim.wait(lambda: any("offers a duel" in m for m in heard(p, t)), 20)
        sim.check("rosalind-asks", bool(ok), heard(p, t)[-3:])
        p.say("no")
        sim.check("a-no-is-free", gone(sim, "rosalind", 15) and not sim.log_lines("SPAR_START", mark) and p.health > 19, heard(p, t)[-2:])
    for how in ("yes", "blow"):
        reset(sim, p)
        dressed(sim, p)
        mark, t, deaths = sim.log_mark(), time.time(), p.deaths
        if not call(sim, p, "rosalind"):
            return
        strike_first = how == "blow"
        pos = sim.pos("Rosalind")
        sim.rcon(f"tp {p.name} {pos[0] + 4:.1f} {pos[1]:.1f} {pos[2]:.1f}")
        sim.wait(lambda: any("offers a duel" in m for m in heard(p, t)), 20)
        h = sim.num("Rosalind", "Health")
        strike(sim, p, "rosalind") if strike_first else p.say("yes")
        ok = sim.wait(lambda: sim.log_lines("SPAR_START Rosalind", mark), 10)
        sim.check(f"duel-starts-by-{how}", bool(ok), [h, sim.num("Rosalind", "Health"), heard(p, t)[-3:]])
        if strike_first:        # he stands and loses
            end = sim.wait(lambda: sim.log_lines("SPAR_END Rosalind", mark), 90)
            sim.check("losing-kills-nobody", bool(end) and "LOST" in end[-1] and p.deaths == deaths, [end[-1:] if end else "", p.deaths, heard(p, t)[-3:]])
        else:
            sim.rcon(f"effect give {p.name} minecraft:strength 60 20 true")
            for _ in range(20):
                if sim.log_lines("SPAR_END Rosalind", mark):
                    break
                strike(sim, p, "rosalind")
                time.sleep(0.7)
            time.sleep(3)
            sim.check("winning-pays-the-first-time", any("Spoils from" in m for m in heard(p, t)), [heard(p, t)[-4:], dict(bag(sim, p.name))])
        sim.check(f"rosalind-leaves-{how}", gone(sim, "rosalind", 20), sim.log_lines("SPAR_END", mark)[-1:])


def practice_pair(sim, p):
    time.sleep(12)      # the last duel is a fight for ten seconds more
    reset(sim, p)
    dressed(sim, p)
    mark, t, deaths = sim.log_mark(), time.time(), p.deaths
    p.say("!npc spawn_roaming rosalind pip")
    if not sim.wait(lambda: sim.pos("Rosalind") and sim.pos("Pip"), 40, 0.5):
        sim.check("pair-came", False, sim.rcon("list"))
        return
    time.sleep(4)
    pos = sim.pos("Rosalind")
    sim.rcon(f"tp {p.name} {pos[0] + 4:.1f} {pos[1]:.1f} {pos[2]:.1f}")
    ok = sim.wait(lambda: any("practice fight" in m for m in heard(p, t)), 20)
    sim.check("pair-asks", bool(ok), heard(p, t)[-3:])
    p.say("@rosalind yes")
    time.sleep(2)
    sim.check("both-duel", len(sim.log_lines("SPAR_START", mark)) == 2, sim.log_lines("SPAR_START", mark))
    sim.rcon(f"effect give {p.name} minecraft:strength 60 20 true")
    sim.rcon(f"effect give {p.name} minecraft:resistance 60 3 true")
    for i in range(40):
        if sim.log_lines("SPAR_END", mark):
            break
        strike(sim, p, "pip" if not sim.log_lines("SPAR_OUT Pip", mark) else "rosalind")
        time.sleep(0.7)
    time.sleep(2)
    sim.check("one-after-the-other", bool(sim.log_lines("SPAR_OUT Pip", mark)) and "WON" in " ".join(sim.log_lines("SPAR_END", mark)) and p.deaths == deaths,
              [sim.log_lines("SPAR_", mark)[-3:], heard(p, t)[-3:]])
    sim.check("both-leave", gone(sim, "rosalind", 20) and gone(sim, "pip", 20), sim.rcon("list"))


def brute_and_doc(sim, p):
    reset(sim, p)
    dressed(sim, p, "diamond")
    mark, t = sim.log_mark(), time.time()
    if not call(sim, p, "brute"):
        return
    sim.check("doc-is-there", sim.wait(lambda: sim.pos("Doc"), 15) is not None, sim.rcon("list"))
    provoke(sim, p, "brute")
    line = slay(sim, p, "brute", mark)
    got = sim.wait(lambda: sim.log_lines("SURRENDERED Doc TO", mark), 10)
    sim.check("doc-surrenders-when-brute-falls", bool(line) and bool(got), [line, (got or [""])[-1][-90:], heard(p, t)[-5:]])
    sim.check("doc-walks-off", gone(sim, "doc", 30), sim.log_lines("DISENGAGE_NEUTRAL Doc", mark)[-1:])
    sim.check("paid-once", sum("Spoils from" in m for m in heard(p, t)) == 1, heard(p, t)[-6:])


def smash(sim, p):
    """In plain iron, at full health, standing still: a smash hurts and does not kill."""
    worst = []
    reset(sim, p)
    dressed(sim, p)
    mark = sim.log_mark()
    if not call(sim, p, "talon"):
        return
    provoke(sim, p, "talon")
    for _ in range(12):
        sim.rcon(f"effect give {p.name} minecraft:instant_health 1 4 true")
        n = len(sim.log_lines("PVP_SKILL Talon MACE_SMASH", mark))
        pos = sim.pos("Talon")
        if pos:
            sim.rcon(f"tp {p.name} {pos[0] + 5:.1f} {pos[1]:.1f} {pos[2]:.1f}")
        seen, end = [p.health], time.time() + 14        # his plain blows before the smash are not part of it
        while time.time() < end and len(sim.log_lines("PVP_SKILL Talon MACE_SMASH", mark)) == n:
            seen.append(p.health)
            time.sleep(0.05)
        if len(sim.log_lines("PVP_SKILL Talon MACE_SMASH", mark)) > n:
            time.sleep(0.15)
            worst.append(round(max(seen[-10:]) - p.health, 1))      # the log has the blow before the armour
        if len(worst) >= 4:
            break
    sim.check("a-smash-is-survived-in-iron", len(worst) >= 1 and max(worst) < 19, worst)
    sim.check("announced", len(sim.log_lines("BIG_MOVE Talon smash WARN", mark)) >= len(worst), [len(sim.log_lines("BIG_MOVE Talon smash WARN", mark)), len(sim.log_lines("SMASH_MISSED", mark))])
    slay(sim, p, "talon", mark)
    time.sleep(3)
    sim.check("no-mace-on-the-ground", "mace" not in sim.rcon("execute as @e[type=item] run data get entity @s Item.id"), sim.rcon("execute as @e[type=item] run data get entity @s Item.id")[-300:])


def skins(sim, p):
    """The address of the branch: the one of main answers only after the merge."""
    sim.npc("Pip", 8.5, 64, 8.5)
    mark = sim.log_mark()
    for name in ("pip", "talon"):
        sim.rcon(f'skin set web classic "https://raw.githubusercontent.com/mrminht2000/minecraft-server/sim/pvp-cast/ai-director/skins/{name}.png" Pip')
        time.sleep(12)
    props = sim.rcon("data get entity Pip profile")[:200]
    sim.check("own-skins-are-signed", not sim.log_lines("Failed to set skin", mark), [sim.log_lines("skin", mark)[-3:], props])
    sim.rcon("player Pip kill")
    time.sleep(3)


def run(sim):
    p = arena(sim)
    sim.case(skins, p)
    for part in (pip, rosalind, practice_pair, brute_and_doc, smash):
        sim.case(part, p)
