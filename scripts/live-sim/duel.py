"""Many fights of a simulated person against every PvP NPC, spawned by the director exactly as in production."""

from __future__ import annotations

import json
import math
import os
import random
import re
import sys
import threading

import gametime as time
from fighter import STYLES, Eyes, Fighter, LogTail, dress, reach
from sim import Rcon

FLOOR = 62          # feet height on the raised flat world (env/<suite>.env: SIM_GENERATOR)
TIER = {"garrett": 1, "riven": 2, "vexia": 3, "morrigan": 3, "corvus": 3, "thalassa": 3, "zahir": 3, "bjorn": 3, "kiana": 3,
        "sylas": 3, "kaelen": 4, "malakor": 3, "ignis": 4, "valkyr": 4, "malrec": 5}
NETHER, END = ("malakor", "ignis"), ("valkyr", "malrec")
GEAR = {"iron": 2, "iron+": 3, "diamond": 4, "netherite": 5}


class Shared:
    """One RCON connection for all threads: the server mixes the answers of commands that run at the same time."""

    def __init__(self) -> None:
        self.rc, self.lock = Rcon(os.environ["RCON_PASSWORD"]), threading.Lock()

    def __call__(self, text: str) -> str:
        with self.lock:
            return self.rc(text)


_shared: Shared | None = None


def rcon() -> Shared:
    global _shared
    _shared = _shared or Shared()
    return _shared


def tasks(rounds: int, skills=(0.6,), kits=("iron", "diamond", "netherite"), ids=tuple(TIER)) -> list[tuple]:
    out = [(n, k, s) for r in range(rounds) for n in ids for k in kits for s in skills if TIER[n] <= GEAR[k] + 1]
    return out


class Lane:
    def __init__(self, i: int, dim: str) -> None:
        self.i, self.dim = i, dim
        self.x, self.y, self.z = {"overworld": (i * 260, FLOOR, 0), "the_nether": (i * 260, 90, 0), "the_end": (3000 + i * 260, 80, 0)}[dim]

    def build(self, rc) -> None:
        if self.dim == "overworld":
            return
        d, x, y, z, r = f"minecraft:{self.dim}", self.x, self.y, self.z, 47
        rc(f"execute in {d} run forceload add {x - r} {z - r} {x + r} {z + r}")
        for _ in range(30):
            if "passed" in rc(f"execute in {d} if loaded {x + r} {y} {z + r} if loaded {x - r} {y} {z - r}"):
                break
            time.sleep(1)
        floor = "minecraft:netherrack" if self.dim == "the_nether" else "minecraft:end_stone"
        rc(f"execute in {d} run fill {x - r} {y - 1} {z - r} {x + r} {y - 1} {z + r} {floor}")
        for dy in range(0, 12, 3):
            rc(f"execute in {d} run fill {x - r} {y + dy} {z - r} {x + r} {y + dy + 2} {z + r} minecraft:air")


def enter(sim, rc, lane: Lane, name: str) -> Fighter:
    p = Fighter(name, sim.packets).join()
    sim.players.append(p)
    rc(f"gamemode survival {name}")
    rc(f"tag {name} add sim")
    rc(f"execute in minecraft:{lane.dim} run tp {name} {lane.x + .5} {lane.y} {lane.z + .5}")
    time.sleep(1.5)
    p.floor = lane.y
    return p


def call_npc(sim, rc, eyes: Eyes, p: Fighter, npc: str, lane: Lane, dist: float = 9.0) -> str | None:
    """Through the director's own operator command, then moved into the arena."""
    bot, t = npc.capitalize(), time.time()
    p.say(f"!npc spawn_roaming {npc}")
    if not sim.wait(lambda: eyes.seen.get(bot, 0) > t + 0.3, 60):
        return None
    time.sleep(2.5)             # equipment and brain follow the body
    rc(f"execute in minecraft:{lane.dim} run tp {bot} {lane.x + .5 + dist} {lane.y} {lane.z + .5}")
    return bot


def fight(sim, rc, eyes, log, lane, name, npc, kit, skill, tweak, seed, style="melee", cell="", limit=200.0) -> dict:
    rng = random.Random(seed)
    p = enter(sim, rc, lane, name)
    bow = style == "bow"
    gaps = dress(rc, name, tweak.get("spawn_as", kit), bow=bow)      # spawn_as: what the director sees when it equips the NPC
    out = {"npc": npc, "kit": kit, "skill": skill, "tweak": tweak, "player": name, "style": style, "cell": cell, "rate": time.scale}
    try:
        bot = call_npc(sim, rc, eyes, p, npc, lane)
        if not bot:
            return {**out, "end": "no_spawn"}
        if "spawn_as" in tweak:
            gaps = dress(rc, name, kit, bow=bow)
        out["attr"] = change(rc, bot, tweak)
        uid = Sim_uuid(rc, bot)
        out["npc_hp"] = eyes.hp.get(bot)
        out["gear"] = re.findall(r"minecraft:(\w+_(?:sword|axe|chestplate|leggings|boots|spear)|mace|trident|bow|crossbow|shield|totem\w*)",
                                 rc(f"data get entity {bot} equipment") + rc(f"data get entity {bot} Inventory"))
        time.sleep(1.0)
        brain, during, steps0 = STYLES[style](eyes, bot, uid, skill, rng, gaps), extras(rc, bot, tweak), (p.steps, time.time())
        t0, trace = time.time(), []
        p.brain = brain
        end = "timeout"
        while time.time() - t0 < limit:
            time.sleep(0.1)
            now = time.time()
            during()
            n, h = eyes.pos.get(bot), eyes.hp.get(bot)
            if n:
                trace.append((now, p.pos, n, p.health, h))
            if p.deaths:
                end = "npc_wins"
                break
            if log.since(t0, f"KILLED {bot} "):
                end = "player_wins"
                break
            if log.since(t0, f"DISENGAGE_NEUTRAL {bot} "):
                end = "npc_leaves"
                break
            if p.closed:
                end = "client_lost " + p.why
                break
            if eyes.seen.get(bot, 0) < now - 5:
                end = "npc_vanished"
                break
        t1 = time.time()
        p.brain, p.move = None, (0.0, 0.0, False, False)
        p.stop_use()
        time.sleep(0.5)             # the report is written right after the last blow
        rows = [r for r in trace if r[4] is not None]
        started = next((r[0] for r in rows if r[4] < (out["npc_hp"] or 0) - 0.1 or r[3] < 19.9), t0)
        fightrows = [r for r in rows if r[0] >= started]
        far = sum(reach(r[1], r[2]) > 3.5 for r in fightrows)
        still = 0
        for a, b in zip(fightrows, fightrows[20:]):
            if math.dist(a[2], b[2]) < 0.3 and reach(b[1], b[2]) > 4:
                still += 1
        landed = [next((round(h[3] - r[4], 1) for r in rows if h[0] + 0.05 < r[0] < h[0] + 0.6 and h[3] and r[4] < h[3] - 0.05), 0) for h in brain.hits]
        heal = sum(max(0.0, b[4] - a[4]) for a, b in zip(fightrows, fightrows[1:]))
        rep = next((json.loads(ln.split("MATCH_REPORT ", 1)[1]) for ln in log.since(t0, "MATCH_REPORT", f'"bot":"{bot}"')), {})
        tele = [re.search(r"move=(\S+)", ln)[1] for ln in log.since(t0, f"TELEPORT {bot} ")]
        skills = [ln.split(f"PVP_SKILL {bot} ", 1)[1].split()[0] for ln in log.since(t0, f"PVP_SKILL {bot} ")]
        killed = log.since(t0, f"KILLED {bot} ")
        out["dismounts"] = [ln.split("DISMOUNTED ", 1)[1].strip()[-60:] for ln in log.since(t0, f"DISMOUNTED {bot} ")]
        out.update(end=end, secs=round(t1 - started, 1), hp_left=round(p.health if end == "player_wins" else 0, 1),
                   npc_left=round((rows[-1][4] if rows else 0) if end != "player_wins" else 0, 1), healed=round(heal, 1),
                   far=round(far / max(1, len(fightrows)), 2), still=round(still / max(1, len(fightrows)), 2),
                   tele=tele, skills=skills, swings=brain.swings, landed=landed, reaches=[h[1] for h in brain.hits], charge=[h[2] for h in brain.hits], eaten=brain.eaten, kicks=p.kicks,
                   mode=re.search(r"MODE (\S+)", killed[0])[1] if killed else "", report=rep, brain_error=p.brain_error)
        out["late"] = [round(sorted(p.late)[int(len(p.late) * q)] * 20, 2) for q in (0.5, 0.9, 0.99)]     # ticks
        out["client_tps"] = round((p.steps - steps0[0]) / (t1 - steps0[1]), 1)
        out["shots"], out["blocked"] = getattr(brain, "shots", 0), brain.blocked
        # afterwards: loot, words, and does it leave?
        t2 = time.time()
        gone = sim.wait(lambda: eyes.seen.get(bot, 0) < time.time() - 1.5, 25 if end != "timeout" else 0.1)
        out["npc_gone_after"] = round(eyes.seen.get(bot, t2) - t1, 1) if gone else None
        if end == "player_wins":
            time.sleep(1.5)
            sel = f"execute in minecraft:{lane.dim} positioned {p.pos[0]:.1f} {p.pos[1]:.1f} {p.pos[2]:.1f} as "
            out["ground"] = re.findall(r'id: "minecraft:(\w+)"', rc(sel + "@e[type=item,distance=..16] run data get entity @s Item"))
        out["heard"] = [m[:220] for m in p.heard_since(t0) if not m.startswith("[bar]")][:14]
        return out
    finally:
        p.leave()
        rc(f"execute as @e[type=item] in minecraft:{lane.dim} positioned {lane.x} {lane.y} {lane.z} if entity @s[distance=..80] run kill @s")


def remount(rc, bot: str) -> None:
    tag = f"mc1_mount_{bot.lower()}"
    rc(f"tp @e[tag={tag},limit=1] {bot}")
    rc(f"humanai mount {bot} {tag}")


def change(rc, bot: str, tweak: dict) -> dict:
    """{"attack_speed": -0.5} = half as many blows. Factors on the final value, so every weapon changes alike."""
    seen = {}
    for attr in ("attack_speed", "attack_damage", "max_health", "movement_speed"):
        rc(f"attribute {bot} minecraft:{attr} modifier remove sim:{attr}")     # it is saved with the NPC and comes back with him
        if attr in tweak:
            rc(f"attribute {bot} minecraft:{attr} modifier add sim:{attr} {tweak[attr]} add_multiplied_total")
            m = re.search(r" is (-?[\d.]+)", rc(f"attribute {bot} minecraft:{attr} modifier value get sim:{attr}"))
            seen[attr] = round(float(m[1]), 2) if m else None
    if tweak.get("horse") == 0:
        rc(f"humanai unmount {bot}")
    elif tweak.get("horse"):         # `tp` took him off it
        remount(rc, bot)
    for slot, item in tweak.get("items", {}).items():
        rc(f"item replace entity {bot} {slot} with {item}")
    if tweak.get("max_health", 0) > 0:
        rc(f"effect give {bot} minecraft:instant_health 1 6 true")
        time.sleep(0.3)
    return seen


def extras(rc, bot: str, tweak: dict):
    """What the source would have to do itself, imitated from outside while the fight runs."""
    state = {"at": 0.0, "arrows": None, "back": 0.0, "n": 0}
    rode = tweak.get("rode")

    def step() -> None:
        now = time.time()
        if now - state["at"] < 0.25:
            return
        state["at"] = now
        if rode is not None:
            state["n"] += 1
            if state["n"] % 4 == 0:
                rode.append(int("[" in rc(f"execute as {bot} on vehicle run data get entity @s Pos")))
        if tweak.get("no_wraith"):
            rc("kill @e[tag=mc1_kaelen_minion]")
        elif tweak.get("one_wraith") and "Count: 2" in rc("execute if entity @e[tag=mc1_kaelen_minion]"):
            rc("kill @e[tag=mc1_kaelen_minion,limit=1]")
        if tweak.get("pause"):          # after four shots the bow is away for 2.5 s
            if state["back"]:
                if now >= state["back"]:
                    rc(f"item replace entity {bot} hotbar.1 from entity {bot} inventory.20")
                    rc(f"item replace entity {bot} inventory.20 with minecraft:air")
                    rc(f"item replace entity {bot} hotbar.5 from entity {bot} inventory.21")
                    rc(f"item replace entity {bot} inventory.21 with minecraft:air")
                    state["back"] = 0.0
                return
            m = re.search(r"Found (\d+)", rc(f"clear {bot} minecraft:arrow 0"))
            left = int(m[1]) if m else 0
            if state["arrows"] is None:
                state["arrows"] = left
            if state["arrows"] - left >= 4:
                state["arrows"], state["back"] = left, now + 2.5
                for slot, kept in (("hotbar.1", "inventory.20"), ("hotbar.5", "inventory.21")):
                    rc(f"item replace entity {bot} {kept} from entity {bot} {slot}")
                    rc(f"item replace entity {bot} {slot} with minecraft:air")
    return step if rode is not None or any(tweak.get(k) for k in ("one_wraith", "no_wraith", "pause")) else (lambda: None)


def Sim_uuid(rc, name):
    import struct
    import uuid
    m = re.search(r"\[I; (-?\d+), (-?\d+), (-?\d+), (-?\d+)\]", rc(f"data get entity {name} UUID"))
    return uuid.UUID(bytes=struct.pack(">4i", *map(int, m.groups()))) if m else None


def _clock(sim) -> tuple[int, float] | None:
    m = re.search(r"time is (\d+)", sim.rcon("time query gametime"))
    return (int(m[1]), time.real()) if m else None


def prepare(sim) -> None:
    sim.rcon = rcon()
    for g in ("spawn_mobs false", "advance_time false", "advance_weather false", "spawn_wandering_traders false", "spawn_patrols false"):
        sim.rcon(f"gamerule {g}")
    sim.rcon("time set 6000")
    sim.check("floor", sim.wait(lambda: sim.is_block(0, FLOOR - 1, 0, "minecraft:grass_block") or not sim.rcon("forceload add 0 0"), 20),
              sim.rcon(f"execute if loaded 0 {FLOOR - 1} 0"))


def run_shard(sim, prefix: str, todo: list[tuple], lanes=("overworld",) * 9 + ("the_nether", "the_end"), minutes: float = 25,
              more=(), rate: float = 1) -> None:
    sys.setswitchinterval(0.0005)     # 5 ms by default: half a tick at four times the speed
    prepare(sim)
    time.set_rate(sim.rcon, rate)
    eyes, log = Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    lock, busy, stop_at, counter = threading.Lock(), set(), time.real() + minutes * 60, iter(range(1, 999))
    results: list[dict] = []
    (sim.out / "fights.jsonl").write_text("")

    def next_task(dim: str):
        with lock:
            for i, t in enumerate(todo):
                where = "the_nether" if t[0] in NETHER else "the_end" if t[0] in END else "overworld"
                if where == dim and t[0] not in busy:
                    busy.add(t[0])
                    return todo.pop(i), next(counter)
        return None

    def work(lane: Lane) -> None:
        rc = rcon()
        lane.build(rc)
        while time.real() < stop_at:
            got = next_task(lane.dim)
            if not got:
                if not any(True for t in todo):
                    return
                time.real_sleep(2)
                continue
            (npc, kit, skill, *rest), n = got
            bot = npc.capitalize()
            try:
                r = fight(sim, rc, eyes, log, lane, f"{prefix}{n:03d}", npc, kit, skill, rest[0] if rest else {}, n, *rest[1:])
            except Exception as exc:  # noqa: BLE001
                r = {"npc": npc, "kit": kit, "skill": skill, "end": "crash", "error": repr(exc)}
            if eyes.seen.get(bot, 0) > time.time() - 1:      # still here: the operator sends it away
                rc(f"humanai detach {bot}")
                rc(f"player {bot} kill")
                time.sleep(5)
            with lock:
                busy.discard(npc)
                results.append(r)
                (sim.out / "fights.jsonl").open("a", encoding="utf-8").write(json.dumps(r, ensure_ascii=False) + "\n")
                print(npc, kit, skill, r.get("end"), r.get("secs"), "hp", r.get("hp_left"), "npc", r.get("npc_left"), "/", r.get("npc_hp"), flush=True)

    counts: dict[str, int] = {}
    threads = []
    for dim in lanes:
        counts[dim] = counts.get(dim, -1) + 1
        th = threading.Thread(target=work, args=(Lane(counts[dim], dim),), daemon=True)
        threads.append(th)
        th.start()
        time.sleep(1)
    for k, extra in enumerate(more):       # other kinds of fights in lanes of their own: extra(sim, rc, eyes, log, lane, stop_at, save)
        def save(r: dict) -> None:
            with lock:
                results.append(r)
                (sim.out / "fights.jsonl").open("a", encoding="utf-8").write(json.dumps(r, ensure_ascii=False) + "\n")
        th = threading.Thread(target=extra, args=(sim, rcon(), eyes, log, Lane(-3 - 2 * k, "overworld"), stop_at, save), daemon=True)
        threads.append(th)
        th.start()
    ms, tps = [], []
    while any(t.is_alive() for t in threads):
        a = _clock(sim)
        time.real_sleep(15)
        b = _clock(sim)
        ms.append(sim.mspt())
        if a and b:
            tps.append(round((b[0] - a[0]) / (b[1] - a[1]), 1))
    sim.check("mspt", None, {"max": max(filter(None, ms), default=None), "all": ms[::4]})
    sim.check("server ticks per second", min(tps, default=0) > 19 * rate, {"target": 20 * rate, "min": min(tps, default=0), "all": tps[::4]})
    lag = sorted(eyes.lag) or [0.0]
    sim.check("ticks until an answer", None, {q: round(lag[int(len(lag) * q)] * 20, 2) for q in (0.5, 0.9, 0.99)})
    sim.check("fights", len(results) > 10, len(results))
    ends: dict[str, int] = {}
    for r in results:
        ends[r.get("end", "?")] = ends.get(r.get("end", "?"), 0) + 1
    sim.check("ends", None, ends)
    for key in sorted({(r["npc"], r["kit"], r["skill"]) for r in results}):
        rs = [r for r in results if (r["npc"], r["kit"], r["skill"]) == key and r.get("end") in ("player_wins", "npc_wins", "timeout", "npc_leaves")]
        if rs:
            sim.check(" ".join(map(str, key)), None, {"n": len(rs), "win": round(sum(r["end"] == "player_wins" for r in rs) / len(rs), 2),
                                                     "secs": sorted(r["secs"] for r in rs)[len(rs) // 2]})
