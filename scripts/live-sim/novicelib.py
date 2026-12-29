"""Helpers of the suites about mercy, ransom, ranks and shares: a player beside a PvP NPC that fights him."""

from __future__ import annotations

import re
import subprocess
import time

from worklib import G, calm, container, ground, lines, stand

PICK = 'minecraft:diamond_pickaxe[minecraft:enchantments={"minecraft:efficiency":4,"minecraft:unbreaking":3},minecraft:damage=120]'
PICK_DATA = ('"minecraft:efficiency": 4', '"minecraft:unbreaking": 3', '"minecraft:damage": 120')


def arena(sim, name: str = "SimOp"):
    calm(sim)
    ground(sim, -80, -80, 80, 80, 2)
    sim.rcon("gamerule keep_inventory true")
    p = sim.player(name, 0.5, G, 0.5)
    time.sleep(3)
    return p


def db(sql: str) -> str:
    """One statement on the director's memory, as if days had passed."""
    code = "import sqlite3,sys;c=sqlite3.connect('/data/ai-director/memory.db',timeout=20);r=c.execute(sys.argv[1]).fetchall();c.commit();print(r)"
    out = subprocess.run(["docker", "exec", container("ai-director"), "python", "-c", code, sql], capture_output=True, text=True)
    return (out.stdout + out.stderr[-300:]).strip()


def reset(sim, p) -> None:
    """Whole and fed, nobody else around, and the last fights are more than a day ago."""
    sim.rcon("effect clear " + p.name)
    sim.rcon(f"effect give {p.name} minecraft:instant_health 1 6 true")
    sim.rcon(f"effect give {p.name} minecraft:saturation 5 5 true")
    sim.rcon("kill @e[type=item]")
    sim.rcon("kill @e[type=experience_orb]")
    db("UPDATE pvp_mercy SET spared_at = spared_at - 90000")
    stand(sim, p, 0.5, G, 0.5)


def call(sim, p, npc: str) -> bool:
    """The operator calls this NPC, walks up to it and strikes first."""
    name = npc.capitalize()
    p.say(f"!npc spawn_roaming {npc}")
    if not sim.wait(lambda: sim.pos(name), 25, 0.5):
        sim.check(f"{npc}-came", False, sim.rcon("list"))
        return False
    time.sleep(4)
    return True


def strike(sim, p, npc: str) -> None:
    name = npc.capitalize()
    pos = sim.pos(name)
    if not pos:
        return
    sim.rcon(f"tp {p.name} {pos[0] + 1.5:.2f} {pos[1]:.2f} {pos[2]:.2f} facing entity {name}")
    time.sleep(0.5)
    p.look_at(pos[0], pos[1] + 1.2, pos[2])
    p.attack(sim.uuid(name))
    time.sleep(0.2)


def provoke(sim, p, npc: str) -> None:
    for _ in range(4):
        strike(sim, p, npc)
        if sim.log_lines(f"PROVOKED {npc.capitalize()} BY {p.name}"):
            return
        time.sleep(0.6)


def beaten(sim, p, npc: str, mark: int, sec: float = 90) -> str:
    """Stand there until the NPC spares or kills him: "spared", "killed" or ""."""
    name, end, said = npc.capitalize(), time.time() + sec, time.time()
    while time.time() < end:
        if sim.log_lines(f"MERCY {name} SPARES {p.name}", mark):
            return "spared"
        if sim.log_lines(f"NPC_VICTORY {name} OVER {p.name}", mark) or sim.log_lines(f"NPC_VICTORY_AFK {name}", mark):
            return "killed"
        if time.time() - said > 12:  # he is at the keyboard, he is just no fighter
            p.say("ouch")
            said = time.time()
        time.sleep(0.15)
    return ""


def slay(sim, p, npc: str, mark: int) -> str:
    """Strong enough for once: the KILLED line."""
    sim.rcon(f"effect give {p.name} minecraft:strength 60 20 true")
    sim.rcon(f"effect give {p.name} minecraft:resistance 60 4 true")
    for _ in range(25):
        got = sim.log_lines(f"KILLED {npc.capitalize()} BY", mark)
        if got:
            sim.rcon("effect clear " + p.name)
            return got[-1][-140:]
        strike(sim, p, npc)
        time.sleep(0.7)
    return ""


def gone(sim, npc: str, sec: float = 30) -> bool:
    return bool(sim.wait(lambda: not sim.pos(npc.capitalize()), sec, 0.5))


def picks(sim, p) -> tuple[int, bool]:
    """How many diamond pickaxes he has, and whether the data is what it was."""
    raw = sim.rcon(f"data get entity {p.name} Inventory")
    return len(re.findall(r'id: "minecraft:diamond_pickaxe"', raw)), all(d in raw for d in PICK_DATA)


def heard(p, t: float) -> list[str]:
    return lines(p, t)
