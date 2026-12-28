"""Sleeping, player count, chat noise and pausing with NPCs online (director on)."""

import json
import re
import socket
import struct
import time

from mcclient import Buf, mcstr, varint


def use_on(p, x, y, z):
    p.seq += 1
    pos = (x & 0x3FFFFFF) << 38 | (z & 0x3FFFFFF) << 12 | (y & 0xFFF)
    p._send("use_item_on", varint(0) + struct.pack(">Q", pos) + varint(1) + struct.pack(">fff", .5, .5, .5) + b"\0\0" + varint(p.seq))


def status(proto):
    with socket.create_connection(("127.0.0.1", 25565), timeout=10) as s:
        head = varint(0) + varint(proto) + mcstr("x") + struct.pack(">H", 25565) + varint(1)
        s.sendall(varint(len(head)) + head + b"\x01\x00")
        raw = b""
        while True:
            raw += s.recv(65536)
            b = Buf(raw)
            try:
                if len(raw) - b.i >= b.varint() - 0 and b.varint() == 0:
                    return json.loads(b.string())["players"]
            except (EOFError, ValueError):
                pass


def run(sim):
    rc = sim.rcon
    rc("gamerule spawn_mobs false")
    rc("kill @e[type=!player]")
    a, b = sim.player("SleepA", 0.5, -60, 0.5), sim.player("SleepB", 20.5, -60, 0.5)
    for x in (0, 20):
        rc(f"setblock {x} -60 2 minecraft:red_bed[facing=south,part=foot]")
        rc(f"setblock {x} -60 3 minecraft:red_bed[facing=south,part=head]")
    pct = lambda: rc("gamerule players_sleeping_percentage")  # noqa: E731
    asleep = lambda p: "minecraft:sleeping" in rc(f"data get entity {p.name}") or "sleeping_pos" in rc(f"data get entity {p.name}")  # noqa: E731

    def night(label, sleepers, npcs):
        while len(made) < npcs:
            n = f"Np{len(made):02d}"
            sim.npc(n, 5 + 2 * len(made), -60, 8)
            rc(f"humanai attach {n} swordsman patrol")
            made.append(n)
        time.sleep(8)
        rc("time set 14000")
        time.sleep(1)
        for p in sleepers:
            use_on(p, 0 if p is a else 20, -60, 2)
        time.sleep(3)
        bed = [asleep(p) for p in sleepers]
        time.sleep(7)
        t = int((re.search(r"(\d+)", rc("time query day")) or [0, -1])[1])
        sim.check(f"sleep {label}", None, {"in_bed": bed, "daytime": t, "skipped": t < 12000 and t >= 0, "percentage": pct()})
        for p in sleepers:
            p._send("player_command", varint(getattr(p, "eid", 0)) + varint(0) + varint(0))
        rc("time set 1000")
        time.sleep(1)
    made: list[str] = []
    night("1 of 2, no npc", [a], 0)
    night("2 of 2, no npc", [a, b], 0)
    night("1 of 2, 5 npcs", [a], 5)
    night("2 of 2, 5 npcs", [a, b], 5)
    b.leave()
    time.sleep(6)
    night("alone, 5 npcs", [a], 5)
    sim.check("status", None, status(0))
    sim.check("list", None, rc("list"))
    t = time.time()
    rc("give Np00 minecraft:diamond 1")
    rc("give Np01 minecraft:iron_pickaxe 1")
    time.sleep(3)
    sim.check("npc advancements in chat", None, a.heard_since(t))
    a.leave()
    time.sleep(100)
    g = [int(re.search(r"(\d+)", rc("time query gametime"))[1])]
    time.sleep(5)
    g.append(int(re.search(r"(\d+)", rc("time query gametime"))[1]))
    sim.check("world runs with only NPCs online (100 s after the last person)", None, [g, rc("list")])
    for n in made:
        rc(f"player {n} kill")
    time.sleep(75)
    g = [int(re.search(r"(\d+)", rc("time query gametime"))[1])]
    time.sleep(5)
    g.append(int(re.search(r"(\d+)", rc("time query gametime"))[1]))
    sim.check("world runs with nobody online", None, [g, rc("list")])
