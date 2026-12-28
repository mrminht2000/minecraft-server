"""Players who win by one trick only: the same trick three times against the same NPC, spawned by the director as in production.

A trick is worth nothing when the third fight is lost or ends in a draw. The doors are worked over RCON, as fast as a button would.
"""

from __future__ import annotations

import json
import math
import random
import re
import sys
import threading
import time
from pathlib import Path

from duel import Lane, Sim_uuid, call_npc, enter, prepare, rcon
from fighter import Eyes, LogTail, dress, reach

sys.path.insert(0, str(Path(__file__).parents[2] / "ai-director"))
from src.pvp_tricks import judge  # noqa: E402 - the director's own verdict

AIR, BRICK, DOOR = "minecraft:air", "minecraft:bricks", "minecraft:{0}[half={1},facing=east,open={2}]"


class Trickster:
    """Stands where he stands. `bow`: shoots whenever he may; else strikes when `open_now()`."""

    def __init__(self, eyes, name, uid, bow: bool, open_now=lambda: True) -> None:
        self.eyes, self.name, self.uid, self.bow, self.open_now = eyes, name, uid, bow, open_now
        self.since, self.draw, self.shots, self.swings = 99, 0, 0, 0

    def __call__(self, me) -> None:
        npc = self.eyes.pos.get(self.name)
        me.move = (0.0, 0.0, False, False)
        self.since += 1
        if not npc or me.health <= 0:
            self.draw = 0
            return
        d = math.dist(me.pos, npc)
        if self.bow:
            t = d / 2.8
            me.look_at(npc[0], npc[1] + 1.1 + 0.024 * t * t, npc[2])
            if self.draw == 0:
                me.hotbar(2)
                me.start_use(False)
                self.draw = 1
            elif self.draw >= 23:
                me.stop_use()
                self.shots, self.draw = self.shots + 1, 0
            else:
                self.draw += 1
            return
        me.look_at(npc[0], npc[1] + 1.2, npc[2])
        if self.since >= 13 and self.open_now() and reach(me.pos, npc) <= 3.0:
            me.attack(self.uid)
            self.since, self.swings = 0, self.swings + 1


def box(rc, x, y, z, r=2) -> None:
    """A brick hut, inside 3x3x3, walls one block thick."""
    rc(f"fill {x - r} {y} {z - r} {x + r} {y + 3} {z + r} {BRICK}")
    rc(f"fill {x - r + 1} {y} {z - r + 1} {x + r - 1} {y + 2} {z + r - 1} {AIR}")


def hinge(rc, x, y, z, kind, is_open) -> None:
    for half, dy in (("lower", 0), ("upper", 1)):
        rc(f"setblock {x} {y + dy} {z} {DOOR.format(kind, half, str(is_open).lower())}")


# name -> (builder(rc, x, y, z), where the player stands relative to the lane, bow?, kind of door or None, start distance of the NPC)
def _door(kind):
    def build(rc, x, y, z):
        box(rc, x, y, z)
        hinge(rc, x + 2, y, z, kind, False)
    return build


def _gap(rc, x, y, z):
    box(rc, x, y, z)
    rc(f"setblock {x + 2} {y + 1} {z} minecraft:brick_slab[type=top]")
    rc(f"setblock {x + 2} {y} {z} {BRICK}")


def _fence(rc, x, y, z):
    rc(f"fill {x - 5} {y} {z - 5} {x + 5} {y} {z + 5} minecraft:oak_fence")
    rc(f"fill {x - 4} {y} {z - 4} {x + 4} {y} {z + 4} {AIR}")


def _moat(rc, x, y, z):
    rc(f"fill {x - 7} {y - 5} {z - 7} {x + 7} {y - 1} {z + 7} minecraft:stone")
    rc(f"fill {x - 6} {y - 4} {z - 6} {x + 6} {y - 1} {z + 6} {AIR}")
    rc(f"fill {x - 6} {y - 4} {z - 6} {x + 6} {y - 3} {z + 6} minecraft:water")
    rc(f"fill {x - 2} {y - 4} {z - 2} {x + 2} {y - 1} {z + 2} minecraft:stone")


def _pillar(rc, x, y, z):
    rc(f"fill {x} {y} {z} {x} {y + 4} {z} {BRICK}")


TRICKS = {
    "iron_door": (_door("iron_door"), (0.9, 0, 0), False, "iron_door", 7),
    "oak_door": (_door("oak_door"), (0.9, 0, 0), False, "oak_door", 7),
    "slab_gap": (_gap, (0.9, 0, 0), False, None, 7),
    "fence_bow": (_fence, (0, 0, 0), True, None, 40),
    "moat_bow": (_moat, (0, 0, 0), True, None, 40),
    "pillar_bow": (_pillar, (0, 5, 0), True, None, 40),
    "snipe45": (lambda rc, x, y, z: None, (0, 0, 0), True, None, 45),
    "open_bow": (lambda rc, x, y, z: None, (0, 0, 0), True, None, 40),     # no trick: what the bow alone is worth
}


def clear(rc, lane) -> None:
    x, y, z = lane.x, lane.y, lane.z
    rc(f"fill {x - 8} {y - 6} {z - 8} {x + 8} {y - 1} {z + 8} minecraft:dirt")
    rc(f"fill {x - 8} {y} {z - 8} {x + 8} {y + 7} {z + 8} {AIR}")
    rc(f"fill {x - 8} {y - 1} {z - 8} {x + 8} {y - 1} {z + 8} minecraft:grass_block")


def trick_fight(sim, rc, eyes, log, lane, name, npc, trick, kit, limit=170.0) -> dict:
    build, at, bow, door, far = TRICKS[trick]
    out = {"trick": trick, "npc": npc, "kit": kit, "player": name}
    clear(rc, lane)
    build(rc, lane.x, lane.y, lane.z)
    p = enter(sim, rc, lane, name)
    p.floor = lane.y + at[1]
    rc(f"tp {name} {lane.x + .5 + at[0]} {lane.y + at[1]} {lane.z + .5 + at[2]}")
    dress(rc, name, kit)
    rc(f"effect give {name} minecraft:instant_health 1 6 true")       # the last fight leaves no mark
    rc(f"item replace entity {name} hotbar.2 with minecraft:bow[minecraft:enchantments={{\"minecraft:power\":2,\"minecraft:infinity\":1}}]")
    rc(f"item replace entity {name} inventory.0 with minecraft:arrow 64")
    state = {"open": False, "stop": False}

    def work_the_door() -> None:
        while not state["stop"]:
            time.sleep(random.uniform(1.0, 1.6))
            npc_at = eyes.pos.get(npc.capitalize())
            if npc_at and math.dist(npc_at, p.pos) < 3.6:
                hinge(rc, lane.x + 2, lane.y, lane.z, door, True)
                state["open"] = True
                time.sleep(0.4)
                state["open"] = False
                hinge(rc, lane.x + 2, lane.y, lane.z, door, False)

    try:
        bot = call_npc(sim, rc, eyes, p, npc, lane, far)
        if not bot:
            return {**out, "end": "no_spawn"}
        uid = Sim_uuid(rc, bot)
        out["npc_hp"] = eyes.hp.get(bot)
        rc(f"humanai stance {bot} hostile {name}")
        p.deaths = 0                # coming back after the last defeat is none
        t0, end, trace = time.time(), "timeout", []
        p.brain = Trickster(eyes, bot, uid, bow, (lambda: state["open"]) if door else (lambda: True))
        if door:
            threading.Thread(target=work_the_door, daemon=True).start()
        while time.time() - t0 < limit:
            time.sleep(0.2)
            n = eyes.pos.get(bot)
            if n:
                trace.append((round(time.time() - t0, 1), *(round(a - b, 1) for a, b in zip(n, (lane.x, lane.y, lane.z))), eyes.hp.get(bot), round(p.health, 1)))
            if p.deaths:
                end = "npc_wins"
                break
            if log.since(t0, f"KILLED {bot} "):
                end = "player_wins"
                break
            if log.since(t0, f"DISENGAGE_NEUTRAL {bot} "):
                end = "draw"
                break
            if p.closed:
                end = "client_lost " + p.why
                break
        state["stop"] = True
        p.brain = None
        p.stop_use()
        time.sleep(0.5)
        lines = log.since(t0, "MATCH_REPORT", f'"bot":"{bot}"') + log.since(t0, "MATCH_DRAW", f'"bot":"{bot}"')
        rep = json.loads("{" + lines[0].split("{", 1)[1]) if lines else {}
        seen = [ln.split("SEES_THROUGH ", 1)[1] for ln in log.since(t0, f"SEES_THROUGH {bot} ")]
        out.update(end=end, secs=round(time.time() - t0, 1), hp=round(p.health, 1), npc_left=eyes.hp.get(bot), sees=seen, verdict=judge(rep),
                   states=rep.get("states"), by=rep.get("dmgByState"), dealt=rep.get("dmgDealt"), shots=getattr(p.brain, "shots", None), trace=trace[::10][:60])
        return out
    finally:
        state["stop"] = True
        p.leave()
        sim.wait(lambda: eyes.seen.get(npc.capitalize(), 0) < time.time() - 1.5, 12)


def run_tricks(sim, prefix: str, plan: dict[str, tuple[str, ...]], kit: str = "iron+", rounds: int = 3, minutes: float = 14) -> None:
    """plan: npc -> tricks, one lane and one player per pair, the rounds one after another."""
    prepare(sim)
    eyes, log = Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    results, lock, stop_at = [], threading.Lock(), time.time() + minutes * 60
    (sim.out / "tricks.jsonl").write_text("")

    def work(i: int, npc: str, tricks) -> None:
        rc, lane = rcon(), Lane(i, "overworld")
        rc(f"forceload add {lane.x - 48} -16 {lane.x + 48} 16")
        time.sleep(3)
        for k, trick in enumerate(tricks):
            for n in range(rounds):
                if time.time() > stop_at:
                    return
                try:
                    r = trick_fight(sim, rc, eyes, log, lane, f"{prefix}{i}{k}", npc, trick, kit)
                except Exception as exc:  # noqa: BLE001
                    r = {"trick": trick, "npc": npc, "end": "crash", "error": repr(exc)}
                r["round"] = n + 1
                bot = npc.capitalize()
                if eyes.seen.get(bot, 0) > time.time() - 1:
                    rc(f"humanai detach {bot}")
                    rc(f"player {bot} kill")
                    time.sleep(5)
                with lock:
                    results.append(r)
                    (sim.out / "tricks.jsonl").open("a", encoding="utf-8").write(json.dumps(r, ensure_ascii=False) + "\n")
                    print(trick, npc, n + 1, r.get("end"), r.get("secs"), "npc", r.get("npc_left"), "/", r.get("npc_hp"), "me", r.get("hp"),
                          r.get("verdict"), r.get("sees"), r.get("by"), flush=True)

    threads = [threading.Thread(target=work, args=(i, npc, tr), daemon=True) for i, (npc, tr) in enumerate(plan.items())]
    for th in threads:
        th.start()
        time.sleep(1.5)
    ms = []
    while any(t.is_alive() for t in threads):
        time.sleep(10)
        ms.append(sim.mspt())
    sim.check("mspt", None, ms[::3])
    for trick in TRICKS:
        rs = [r for r in results if r["trick"] == trick]
        if rs:
            rows = {n: [r.get("end") for r in rs if r["round"] == n] for n in range(1, rounds + 1)}
            sim.check(trick, None if trick == "open_bow" else rows[rounds].count("player_wins") * 5 <= len(rows[rounds]), {"by_round": rows, "judged": [r.get("verdict") for r in rs]})


if __name__ == "__main__":
    assert judge({"dmgByState": {"NO_LINE:player": 20.0}, "states": {"NO_LINE": 9.0}}) == ("NO_LINE", True)
    assert re.match(r"minecraft:iron_door\[half=lower,facing=east,open=true\]$", DOOR.format("iron_door", "lower", "true"))
    print("ok")
