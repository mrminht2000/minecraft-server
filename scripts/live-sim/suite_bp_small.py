"""The designs that come with the mod, one after the other, with a skeleton out of reach that shoots at Bram."""

from blueprintlib import build
from worklib import G


def run(sim):
    for i, design in enumerate(("watchtower", "storage_barn", "cottage", "wall_segment", "bridge")):
        sim.rcon(f"fill 25 {G} 23 60 {G + 14} 60 air")
        if design == "storage_barn":
            sim.rcon(f"fill 29 {G} 27 29 {G + 4} 27 obsidian")
            sim.rcon("difficulty normal")
            sim.rcon(f"summon skeleton 29.5 {G + 5} 27.5 {{PersistenceRequired:1b,equipment:{{head:{{id:\"minecraft:iron_helmet\"}},"
                     "mainhand:{id:\"minecraft:bow\"}},attributes:[{id:\"minecraft:movement_speed\",base:0.0}]}")
        build(sim, design, first=i == 0, limit=300, times=4)
    sim.rcon("kill @e[type=skeleton]")
