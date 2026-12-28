"""One player standing still in a normal world, with or without NPCs: does anything vanilla change? Same seed, same place."""

from __future__ import annotations

import time

from fighter import Fighter

HOSTILE = ("zombie", "skeleton", "creeper", "spider", "enderman", "witch", "zombie_villager", "drowned", "husk", "stray", "slime")
PASSIVE = ("cow", "pig", "sheep", "chicken", "horse", "rabbit", "wolf")


def boxed(rc, x, y, z, r=9):
    """A dark room in the sky: a minimal mob farm."""
    rc(f"forceload add {x - r - 1} {z - r - 1} {x + r + 1} {z + r + 1}")
    time.sleep(3)
    rc(f"fill {x - r - 1} {y - 1} {z - r - 1} {x + r + 1} {y + 3} {z + r + 1} minecraft:stone hollow")


def run_neutral(sim, npcs: bool) -> None:
    rc = sim.rcon
    for g in ("advance_time false", "advance_weather false", "mob_griefing false"):
        rc(f"gamerule {g}")
    rc("time set 1000")
    p = Fighter("Solo", sim.packets).join()
    sim.players.append(p)
    rc("gamemode survival Solo")
    rc("effect give Solo minecraft:resistance infinite 255 true")
    rc("effect give Solo minecraft:saturation infinite 1 true")
    rc("spreadplayers 200 200 0 4 false Solo")
    time.sleep(8)
    x, y, z = (int(v) for v in sim.pos("Solo"))
    sim.check("place", None, [x, y, z])
    far = (x + 420, z)
    rc(f"forceload add {far[0] - 32} {far[1] - 32} {far[0] + 32} {far[1] + 32}")      # loaded in both runs
    time.sleep(10)
    boxed(rc, x + 50, 180, z)
    # spawners: one beside the player, one where only NPCs are
    rc(f"setblock {far[0]} 200 {far[1]} minecraft:stone")
    for sx, sy, sz in ((x + 10, y + 8, z), (far[0], 150, far[1])):
        rc(f"fill {sx - 5} {sy - 1} {sz - 5} {sx + 5} {sy + 3} {sz + 5} minecraft:stone hollow")
        rc(f'setblock {sx} {sy + 1} {sz} minecraft:spawner{{SpawnData:{{entity:{{id:"minecraft:zombie"}}}},Delay:20s,MinSpawnDelay:200s,MaxSpawnDelay:400s,SpawnCount:4s,MaxNearbyEntities:6s,RequiredPlayerRange:16s,SpawnRange:4s}}')
    if npcs:
        spots = [(x + 12, None, z + 8), (x - 15, None, z + 5), (x + 5, None, z - 20), (x + 50, 180, z), (x + 52, 180, z + 2),
                 (far[0] + 3, 150, far[1] + 2), (far[0] + 20, None, far[1] + 20), (far[0] - 20, None, far[1] - 10)]
        for i, (nx, ny, nz) in enumerate(spots):
            name = f"Np{i:02d}"
            sim.npc(name, nx + .5, ny if ny is not None else 200, nz + .5)
            if ny is None:
                rc(f"spreadplayers {nx} {nz} 0 3 false {name}")
            rc(f"effect give {name} minecraft:resistance infinite 255 true")
            rc(f"humanai attach {name} swordsman patrol")
    time.sleep(5)
    sim.check("mobcaps", None, rc("spawn mobcaps"))
    near = f"x={x},y={y},z={z},distance=..128"

    def counts():
        return {k: sum(sim.count(f"@e[type={t},{near}]") for t in kinds) for k, kinds in (("hostile", HOSTILE), ("passive", PASSIVE), ("bat", ("bat",)),
                                                                            ("water", ("squid", "glow_squid", "cod", "salmon")))}
    rows = []
    sim.check("day start", None, counts())
    for phase, t, rounds in (("day", 1000, 6), ("night", 14000, 16)):
        rc(f"time set {t}")
        farm = spawner = lone = 0
        for r in range(rounds):
            rc("tick sprint 1200")
            t0 = time.time()
            while "sprint" in rc("tick query").lower() and time.time() - t0 < 100:
                time.sleep(0.5)
            box = f"x={x + 40},y=179,z={z - 10},dx=20,dy=5,dz=20"
            s1 = f"x={x + 4},y={y + 7},z={z - 6},dx=12,dy=5,dz=12"
            s2 = f"x={far[0] - 6},y=149,z={far[1] - 6},dx=12,dy=5,dz=12"
            farm += sim.count(f"@e[type=!player,type=!item,type=!experience_orb,{box}]")
            spawner += sim.count(f"@e[type=zombie,{s1}]")
            lone += sim.count(f"@e[type=zombie,{s2}]")
            rows.append({"phase": phase, **counts()})
            for sel in (box, s1, s2):
                rc(f"kill @e[type=!player,{sel}]")
        part = [r for r in rows if r["phase"] == phase][1:]
        sim.check(phase, None, {"mean": {k: round(sum(r[k] for r in part) / len(part), 1) for k in ("hostile", "passive", "bat", "water")},
                                "farm_mobs": farm, "spawner_beside_player": spawner, "spawner_beside_npc_only": lone, "minutes": rounds})
        sim.check(phase + " mobcaps", None, rc("spawn mobcaps"))
    sim.check("rows", None, rows)
    # around the NPC-only place
    sim.check("hostile near far place", None, sum(sim.count(f"@e[type={t},x={far[0]},y=70,z={far[1]},distance=..64]") for t in HOSTILE))
    # sculk shrieker close to the player: only a real player may call the Warden
    rc("tick rate 20")
    rc("time set 1000")
    sx, sz = x + 5, z
    rc(f"fill {sx - 2} {y} {sz - 2} {sx + 2} {y + 4} {sz + 2} minecraft:air")
    rc(f"fill {sx - 2} {y - 1} {sz - 2} {sx + 2} {y - 1} {sz + 2} minecraft:stone")
    rc(f"setblock {sx} {y} {sz} minecraft:sculk_shrieker[can_summon=true]")
    if npcs:
        for _ in range(3):
            rc(f"tp Np00 {sx + .5} {y + 1.2} {sz + .5}")
            time.sleep(12)
    sim.check("warden warnings of the player, NPC on the shrieker", None, rc("data get entity Solo warden_spawn_tracker"))
    for _ in range(2):
        rc(f"tp Solo {sx + .5} {y + 1.2} {sz + .5}")
        time.sleep(1)
        rc(f"tp Solo {sx + .5} {y + .51} {sz + .5}")
        time.sleep(11)
    sim.check("the same after the player himself stood there", None, rc("data get entity Solo warden_spawn_tracker"))
    # an ordinary spawner in the open: does an NPC alone wake it? (documented: yes, as in vanilla)
    qx, qz = far[0] + 25, far[1] + 25
    rc(f"fill {qx - 5} 169 {qz - 5} {qx + 5} 169 {qz + 5} minecraft:stone")
    rc("time set 14000")
    rc(f'setblock {qx} 170 {qz} minecraft:spawner{{SpawnData:{{entity:{{id:"minecraft:zombie"}}}},Delay:20s,MinSpawnDelay:100s,MaxSpawnDelay:200s,SpawnCount:4s,MaxNearbyEntities:12s,RequiredPlayerRange:16s,SpawnRange:4s}}')
    if npcs:
        rc(f"tp Np07 {qx + 3.5} 170 {qz + .5}")
    time.sleep(40)
    sim.check("spawner with an NPC beside it" if npcs else "spawner with nobody beside it", None, sim.count(f"@e[type=zombie,x={qx},y=170,z={qz},distance=..24]"))
    rc("kill @e[type=zombie]")
    # trial spawner with nobody but an NPC
    fx, fz = far[0] - 25, far[1] + 25
    rc(f"fill {fx - 5} 169 {fz - 5} {fx + 5} 169 {fz + 5} minecraft:stone")
    rc(f'setblock {fx} 170 {fz} minecraft:trial_spawner{{normal_config:{{spawn_potentials:[{{weight:1,data:{{entity:{{id:"minecraft:zombie"}}}}}}]}}}}')
    if npcs:
        rc(f"tp Np06 {fx + 3.5} 170 {fz + .5}")
        time.sleep(15)
        sim.check("trial spawner next to an NPC", None, [rc(f"execute if block {fx} 170 {fz} minecraft:trial_spawner[trial_spawner_state={s}]") + " " + s
                                                         for s in ("waiting_for_players", "active", "waiting_for_reward_ejection")])
        # items and experience
        rc("tp Np00 Solo")
        time.sleep(1)
        bx, by, bz = sim.pos("Np01")
        rc("tp Solo 0 200 0")
        before = rc("data get entity Np01 XpTotal")
        rc(f"summon item {bx} {by} {bz} {{Item:{{id:\"minecraft:diamond\",count:3}},PickupDelay:0s}}")
        rc(f"summon experience_orb {bx} {by} {bz} {{Value:50s}}")
        time.sleep(3)
        sim.check("npc takes items and experience", None, {"diamond": rc("clear Np01 minecraft:diamond 0"), "xp": [before, rc("data get entity Np01 XpTotal")]})
