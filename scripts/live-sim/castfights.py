"""Fights against the newer NPCs and the pairs: one who gives up, one who only duels, two at once.

Every suite plays the same list of fights in another order. People see a strong move coming in the share of cases that
their skill says, and then step aside; everything else is as in balance.py."""

from __future__ import annotations

import itertools
import json
import math
import random
import re
import threading

import gametime as time
from duel import Lane, Shared, Sim_uuid, enter, prepare, rcon
from fighter import STYLES, Eyes, LogTail, dress, reach

HUMANS = ("melee", "careful", "bow")
KITS = ("iron+", "diamond")
LANES = ((("pip",),), (("rosalind",),), (("talon",),), (("brute", "doc"),), (("garrett", "riven"), ("riven", "vexia")), (("sylas", "morrigan"),))


class Dodging:
    """A brain that leaves the spot when a strong move is announced."""

    def __init__(self, brain, log: LogTail, bots: tuple[str, ...], rng: random.Random, share: float) -> None:
        self.brain, self.log, self.bots, self.rng, self.share = brain, log, bots, rng, share
        self.seen, self.until, self.side, self.begun = 0, 0.0, 1, time.time()

    def __call__(self, me) -> None:
        got = [ln for b in self.bots for ln in self.log.since(self.begun, f"BIG_MOVE {b} ", " WARN") if "heal" not in ln]
        now = time.time()
        if len(got) > self.seen:
            self.seen = len(got)
            if self.rng.random() < self.share:
                # what falls from the sky comes later than a blow: he keeps running until it is down
                stay = next((s for k, s in (("skyfall", 4.2), ("spell_lava", 3.0), ("spell_snow", 3.0), ("spell_volley", 3.0), ("spell_bolt", 2.6),
                                            ("spell_rift", 3.0), ("spell_sand", 3.0), ("spell_plague", 3.0), ("smash", 2.4)) if k in got[-1]), 1.7)
                self.until, self.side = now + stay, self.rng.choice((-1, 1))
        if now < self.until and me.health > 0:
            npc = self.brain.eyes.pos.get(self.brain.name)
            if npc:
                me.stop_use()
                self.brain.eat = self.brain.jumping = 0
                dx, dz = npc[0] - me.pos[0], npc[2] - me.pos[2]      # turn aside and run
                me.look_at(me.pos[0] - dz * self.side * 3, me.pos[1] + 1.6, me.pos[2] + dx * self.side * 3)
                me.move = (1.0, 0.0, False, True)
                self.brain.since += 1
                return
        self.brain(me)


def fight(sim, rc: Shared, eyes: Eyes, log: LogTail, lane: Lane, name: str, foes: tuple[str, ...], kit: str, style: str, seed: int) -> dict:
    rng, bots = random.Random(seed), tuple(f.capitalize() for f in foes)
    out = {"npc": "+".join(foes), "kit": kit, "style": style, "player": name, "skill": 0.6, "rate": time.scale, "cell": "cast"}
    p = enter(sim, rc, lane, name)
    gaps, t = dress(rc, name, kit, bow=style == "bow"), time.time()
    try:
        p.say("!npc spawn_roaming " + " ".join(foes[:1] if foes[0] == "brute" else foes))
        if not sim.wait(lambda: all(eyes.seen.get(b, 0) > t + 0.3 for b in bots), 60):
            return {**out, "end": "no_spawn"}
        time.sleep(3.0)
        for i, b in enumerate(bots):
            rc(f"execute in minecraft:{lane.dim} run tp {b} {lane.x + 9.5} {lane.y} {lane.z + .5 + 2 * i}")
        ids = {b: Sim_uuid(rc, b) for b in bots}
        time.sleep(1.0)
        duel = foes[0] == "rosalind"
        if duel:        # she asks as soon as she is near
            sim.wait(lambda: any("offers a duel" in m or "practice fight" in m for m in p.heard_since(t)), 20)
            p.say("@rosalind yes")
            if not sim.wait(lambda: log.since(t, "SPAR_START Rosalind"), 12):
                return {**out, "end": "no_duel", "heard": p.heard_since(t)[-5:]}
        human = STYLES[style](eyes, bots[0], ids[bots[0]], 0.6, rng, gaps)
        t0, first, end, alive, both, near2 = time.time(), None, "timeout", list(bots), 0, 0
        p.brain = Dodging(human, log, bots, rng, 0.6)
        while time.time() - t0 < 200:
            time.sleep(0.1)
            if first is None and p.health < 19.9:
                first = time.time()
            alive = [b for b in bots if not log.since(t0, f"KILLED {b} ") and not log.since(t0, f"SURRENDERED {b} ")
                     and not log.since(t0, f"SPAR_OUT {b} ") and not log.since(t0, f"DISENGAGE_NEUTRAL {b} ") and eyes.seen.get(b, 0) > time.time() - 4]
            if p.deaths or log.since(t0, "SPAR_END", name, "LOST") or log.since(t0, "MERCY ", f"SPARES {name}"):
                end = "npc_wins"
                break
            if not alive or log.since(t0, "SPAR_END", name, "WON"):
                end = "player_wins"
                break
            if p.closed or log.since(t0, "SPAR_END", name, "LEFT"):
                end = "left " + p.why
                break
            ds = {b: reach(p.pos, eyes.pos[b]) for b in alive if b in eyes.pos}
            if len(ds) > 1:
                both += 1
                near2 += sum(d < 3.6 for d in ds.values()) > 1
            if ds and (human.name not in alive or min(ds.values()) + 3 < ds.get(human.name, 99)):
                human.name = min(ds, key=ds.get)
                human.uid = ids[human.name]
        t1 = time.time()
        p.brain, p.move = None, (0.0, 0.0, False, False)
        p.stop_use()
        out.update(end=end, secs=round(t1 - (first or t0), 1), hp_left=round(p.health, 1), eaten=human.eaten, swings=human.swings,
                   npc_left={b: round(eyes.hp.get(b, 0), 1) for b in bots if b in alive}, brain_error=p.brain_error,
                   both_close=round(near2 / both, 2) if both else None,
                   warned=sum(len(log.since(t0, f"BIG_MOVE {b} ", " WARN")) for b in bots), landed=len(log.since(t0, "BIG_MOVE", " LAND")),
                   skills=[ln.split("PVP_SKILL ", 1)[1][:60] for b in bots for ln in log.since(t0, f"PVP_SKILL {b} ")][:40],
                   shares=[ln.split("FIGHT_SHARES ", 1)[1] for ln in log.since(t0, "FIGHT_SHARES") if any(f'"{b}"' in ln for b in bots)])
        gone = sim.wait(lambda: all(eyes.seen.get(b, 0) < time.time() - 1.5 for b in bots), 25)
        out["gone_after"] = round(time.time() - t1, 1) if gone else None
        out["heard"] = [m[:200] for m in p.heard_since(t0) if not m.startswith("[bar]")][:16]
        return out
    finally:
        p.leave()
        rc(f"execute as @e[type=item] in minecraft:{lane.dim} positioned {lane.x} {lane.y} {lane.z} if entity @s[distance=..80] run kill @s")


def run_cast(sim, minutes: float = 14, lanes=LANES) -> None:
    prepare(sim)
    eyes, log = Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    lock, stop_at, counter = threading.Lock(), time.real() + minutes * 60, itertools.count(1)
    results: list[dict] = []
    path = sim.out / "fights.jsonl"
    path.write_text("")

    def work(lane: Lane, parties) -> None:
        rc, plan = rcon(), []
        for part in range(40):
            rng = random.Random(f"{sim.suite}{part}")
            plan += sorted(itertools.product(parties, KITS, HUMANS), key=lambda _: rng.random())
        for foes, kit, style in plan:
            if time.real() > stop_at:
                return
            with lock:
                n = next(counter)
            try:
                r = fight(sim, rc, eyes, log, lane, f"Db{n:03d}", foes, kit, style, n)
            except Exception as exc:  # noqa: BLE001
                r = {"npc": "+".join(foes), "kit": kit, "style": style, "end": "crash", "error": repr(exc)}
            for f in foes:
                if eyes.seen.get(f.capitalize(), 0) > time.time() - 1:
                    rc(f"humanai detach {f.capitalize()}")
                    rc(f"player {f.capitalize()} kill")
            time.sleep(3)
            with lock:
                results.append(r)
                path.open("a", encoding="utf-8").write(json.dumps(r, ensure_ascii=False) + "\n")
                print(r["npc"], kit, style, r["end"], r.get("secs"), flush=True)

    threads = [threading.Thread(target=work, args=(Lane(i, "overworld"), parties), daemon=True) for i, parties in enumerate(lanes)]
    for th in threads:
        th.start()
        time.sleep(1)
    while any(th.is_alive() for th in threads):
        time.real_sleep(5)
    for npc in sorted({r["npc"] for r in results}):
        rs = [r for r in results if r["npc"] == npc and r["end"] in ("player_wins", "npc_wins", "timeout")]
        if rs:
            w = sum(r["end"] == "player_wins" for r in rs) / len(rs)
            sim.check(npc, None, {"n": len(rs), "win": round(w, 2), "+-": round(1.96 * math.sqrt(w * (1 - w) / len(rs)), 2),
                                  "both close": [r["both_close"] for r in rs if r.get("both_close") is not None][:12],
                                  "smashes": [float(m[1]) for r in rs for s in r["skills"] if (m := re.search(r"MACE_SMASH dmg=([\d.]+)", s))][:20]})
    sim.check("ends", len(results) > 20, {e: sum(r["end"] == e for r in results) for e in {r["end"] for r in results}})
    sim.check("mspt", None, sim.mspt())
