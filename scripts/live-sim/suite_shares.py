"""Shares live: alone, two people (twice the health once), a hired ally that strikes last, and the first days of a new player."""

import json
import time

from novicelib import arena, call, db, heard, provoke, reset, strike
from worklib import G, dropped, stand


def shares(sim, mark):
    got = sim.log_lines("FIGHT_SHARES ", mark)
    return json.loads(got[-1].split("FIGHT_SHARES ", 1)[1]) if got else {}


def health(sim, npc):
    raw = sim.rcon(f"attribute {npc} minecraft:max_health base get")
    try:
        return float(raw.rsplit(" ", 1)[-1])
    except ValueError:
        return 0.0


def two(sim, p, friend):
    reset(sim, p)
    # dressed well, so that the NPC is no weakling either
    for slot, piece in (("chest", "chestplate"), ("legs", "leggings"), ("feet", "boots"), ("head", "helmet")):
        sim.rcon(f"item replace entity {p.name} armor.{slot} with minecraft:diamond_{piece}")
    sim.rcon(f"item replace entity {p.name} weapon.mainhand with minecraft:diamond_sword")
    mark, t = sim.log_mark(), time.time()
    if not call(sim, p, "garrett"):
        return
    for who in (p, friend):
        sim.rcon(f"effect give {who.name} minecraft:resistance 120 4 true")
        sim.rcon(f"item replace entity {who.name} weapon.mainhand with minecraft:wooden_sword")
    before = health(sim, "Garrett")
    provoke(sim, p, "garrett")
    strike(sim, p, "garrett")
    alone = health(sim, "Garrett")
    for _ in range(4):
        time.sleep(0.8)
        strike(sim, friend, "garrett")
    joined = health(sim, "Garrett")
    sim.check("one-person-no-extra-health", before == alone, [before, alone])
    sim.check("second-person-doubles-health-once", abs(joined - 2.0 * before) < 0.2, [before, joined])
    for _ in range(60):
        if sim.log_lines("KILLED Garrett", mark):
            break
        for who in (p, p, friend):
            strike(sim, who, "garrett")
            time.sleep(0.35)
    time.sleep(3)
    s = shares(sim, mark)
    own = s.get("own", {})
    sim.check("both-have-their-share", set(own) == {p.name, friend.name} and abs(sum(own.values()) - s["total"]) < 0.35 * s["total"], s)
    for who in (p, friend):
        sim.check(f"paid-{who.name}", any("Spoils from" in m for m in heard(who, t)), heard(who, t)[-3:])
    sim.check("ranks", None, db("SELECT player, level, progress FROM pvp_ranks"))


def ally(sim, p):
    reset(sim, p)
    sim.npc("Sera", 3.5, G, 0.5)
    for slot, item in (("weapon.mainhand", "netherite_sword"), ("armor.chest", "netherite_chestplate"), ("armor.legs", "netherite_leggings")):
        sim.rcon(f"item replace entity Sera {slot} with minecraft:{item}")
    sim.rcon("humanai attach Sera swordsman follow 3.5 64 0.5")
    sim.check("ally", None, sim.rcon(f"humanai companion Sera {p.name} follow"))
    sim.rcon("effect give Sera minecraft:strength 300 2 true")
    mark, t = sim.log_mark(), time.time()
    if not call(sim, p, "riven"):
        return
    sim.rcon(f"effect give {p.name} minecraft:resistance 120 4 true")
    provoke(sim, p, "riven")
    strike(sim, p, "riven")
    pos = sim.pos("Riven")
    if pos:
        sim.rcon(f"tp Sera {pos[0] - 1.5:.1f} {pos[1]:.1f} {pos[2]:.1f}")
    sim.wait(lambda: sim.log_lines("KILLED Riven", mark), 90, 0.3)
    time.sleep(3)
    s = shares(sim, mark)
    sim.check("ally-counted-for-her-employer", s.get("ally", {}).get(p.name, 0) > 0 and p.name in s.get("own", {}), s)
    sim.check("ally-struck-last", None, [s.get("last"), s.get("lastAlly"), sim.log_lines("KILLED Riven", mark)[-1:]])
    sim.check("full-spoils-with-an-ally", s.get("lastAlly") is not True or any("Riven falls" in m or "Spoils from" in m for m in heard(p, t)), heard(p, t)[-3:])
    sim.check("left", None, dict(dropped(sim)))
    sim.rcon("humanai detach Sera")
    sim.rcon("player Sera kill")


def run(sim):
    p = arena(sim)
    friend = sim.player("Friend", 6.5, G, 0.5)
    stand(sim, friend, 6.5, G, 0.5)
    sim.case(two, p, friend)
    sim.rcon("tp Friend 70.5 64 70.5")
    sim.case(ally, p)
