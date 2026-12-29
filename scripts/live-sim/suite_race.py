"""The boat race against Thalassa on open water with a real client that rows itself: win, lose, give up, a crash in the middle."""

import math
import re
import struct
import threading
import time

from mcclient import SimPlayer
from novicelib import db, heard
from worklib import bag, calm, coins, rejoin, restart, talk

SURFACE = 62


class Rower(SimPlayer):
    """Moves its boat as a client does: it decides where the boat is and tells the server every tick."""

    boat, speed, goal = None, 0.0, None

    def row(self) -> None:
        def loop() -> None:
            while self.boat and not self.closed:
                time.sleep(0.05)
                x, y, z = self.boat
                if self.goal:
                    dx, dz = self.goal[0] - x, self.goal[1] - z
                    d = math.hypot(dx, dz)
                    if d > 0.5:
                        x, z = x + dx / d * min(d, self.speed), z + dz / d * min(d, self.speed)
                    self.yaw = math.degrees(math.atan2(-dx, dz))
                self.boat = (x, y, z)
                try:
                    self._send("move_vehicle", struct.pack(">dddffb", x, y, z, getattr(self, "yaw", 0.0), 0.0, 0))
                    self._send("paddle_boat", b"\x01\x01")
                except OSError:
                    return
        threading.Thread(target=loop, daemon=True).start()


def marks(sim, which=""):
    raw = sim.rcon(f"execute as @e[type=block_display,tag=mc1_race{which}] run data get entity @s Pos")
    return [(float(a) + 0.5, float(b) + 0.5) for a, b in re.findall(r"\[(-?[\d.]+)d, -?[\d.]+d, (-?[\d.]+)d\]", raw)]


def aboard(sim, p, x, z):
    p.boat = None
    sim.rcon("kill @e[type=oak_boat]")
    sim.rcon(f"tp {p.name} {x} {SURFACE + 1.5} {z}")
    time.sleep(0.5)
    sim.rcon(f'summon oak_boat {x} {SURFACE + 0.6} {z} {{Tags:["mine"]}}')
    sim.rcon(f"ride {p.name} mount @e[tag=mine,limit=1]")
    time.sleep(1)
    at = sim.pos("@e[tag=mine,limit=1]")
    p.boat, p.goal = at, None
    p.row()


def race(sim, p, speed, sec=100):
    """Rows from mark to mark; returns the line of the end."""
    mark, p.speed, end = sim.log_mark(), speed, time.time() + sec
    while time.time() < end:
        got = sim.log_lines("RACE_END Thalassa VS", mark)
        if got:
            p.goal = None
            return got[-1].split("RACE_END ")[1]
        left = marks(sim, ",nbt={Glowing:1b}")      # the next one glows
        if left:
            p.goal = left[0]
        time.sleep(0.2)
    return ""


def run(sim):
    calm(sim)
    p = Rower("SimOp", sim.packets).join()
    sim.players.append(p)
    sim.rcon("gamemode survival SimOp")
    for cx in range(-240, 241, 240):
        sim.rcon(f"forceload add {cx} -240 {cx + 239 if cx < 240 else cx} 240")
    time.sleep(5)
    aboard(sim, p, 0.5, 0.5)
    t = time.time()
    p.say("!npc spawn_roaming thalassa")
    sim.check("she-comes", sim.wait(lambda: sim.pos("Thalassa"), 40, 0.5) is not None, sim.pos("Thalassa"))
    time.sleep(5)
    at = sim.pos("Thalassa") or (0, 0, 0)
    aboard(sim, p, at[0] + 6, at[2])
    sim.check("she-dares-him", bool(sim.wait(lambda: any("boat race" in m for m in heard(p, t)), 25)), heard(p, t)[-4:])
    p.say("yes")
    time.sleep(1.5)
    n = marks(sim)
    sim.check("five-marks-no-blocks", len(n) == 5 and all(sim.is_block(int(math.floor(x)), SURFACE, int(math.floor(z)), "minecraft:water") for x, z in n), n)
    sim.check("she-sits-in-her-boat", "mc1_race" in sim.rcon("data get entity Thalassa RootVehicle"), sim.rcon("data get entity Thalassa RootVehicle")[:200])
    end = race(sim, p, 0.4)
    time.sleep(3)
    sim.check("full-speed-wins", "WON" in end, [end, heard(p, t)[-4:]])
    sim.check("prize", coins(bag(sim, "SimOp")) == 6 and bag(sim, "SimOp")["nautilus_shell"] == 1, dict(bag(sim, "SimOp")))
    sim.wait(lambda: sim.count("@e[tag=mc1_race]") == 0, 20)    # she rows on to the last mark
    sim.check("nothing-left", sim.count("@e[tag=mc1_race]") == 0, sim.count("@e[tag=mc1_race]"))
    sim.check("she-ends-beside-him", sim.dist(sim.pos("Thalassa"), sim.pos("SimOp")) < 20, [sim.pos("Thalassa"), sim.pos("SimOp")])

    t = time.time()
    talk(sim, p, "again", "@thalassa let's race again", "deck|Ready")
    end = race(sim, p, 0.4)
    time.sleep(3)

    sim.wait(lambda: sim.count("@e[tag=mc1_race]") == 0, 20)
    sim.check("second-win-pays-nothing", "WON" in end and coins(bag(sim, "SimOp")) == 6, [end, heard(p, t)[-3:]])
    talk(sim, p, "third", "@thalassa race me", "deck|Ready")
    end = race(sim, p, 0.22)
    sim.check("slow-loses", "LOST" in end, end)
    time.sleep(2)
    talk(sim, p, "fourth", "@thalassa đua thuyền đi", "deck|Ready")
    p.boat = None
    sim.rcon("ride SimOp dismount")
    end = sim.wait(lambda: [ln for ln in sim.log_lines("RACE_END Thalassa VS SimOp LEFT")], 25)
    sim.check("leaving-the-boat-ends-it", bool(end) and sim.count("@e[tag=mc1_race]") == 0, sim.count("@e[tag=mc1_race]"))
    at = sim.pos("Thalassa")
    sim.rcon(f"tp SimOp {at[0] + 3:.1f} {at[1]:.1f} {at[2]:.1f}")
    time.sleep(1)
    talk(sim, p, "no-boat", "@thalassa race!", "oars|knees")
    aboard(sim, p, at[0] + 4, at[2])
    talk(sim, p, "before-the-crash", "@thalassa race!", "deck|Ready")
    time.sleep(1)
    sim.rcon("save-all flush")
    time.sleep(2)
    there = sim.count("@e[tag=mc1_race]")
    p.boat = None
    restart(sim, "mc", hard=True)
    rejoin(sim, p)
    time.sleep(12)
    sim.check("a-crash-leaves-nothing", there >= 5 and sim.count("@e[tag=mc1_race]") == 0, [there, sim.count("@e[tag=mc1_race]")])
    sim.check("ledger", None, db("SELECT * FROM owed_items"))
