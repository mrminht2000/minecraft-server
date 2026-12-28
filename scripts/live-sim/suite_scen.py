"""Special situations of a fight, one arena each, several at the same time (director on, raised flat world)."""

import math
import random
import re
import threading
import time

from duel import Lane, Sim_uuid, call_npc, enter, prepare, rcon
from fighter import Eyes, Human, LogTail, dress, reach
from perf import box, sh


class Archer:
    """Keeps away from the enemy and shoots."""

    def __init__(self, eyes, bot, keep=9.0, still=False):
        self.eyes, self.bot, self.keep, self.still, self.draw, self.shots = eyes, bot, keep, still, 0, 0

    def __call__(self, me):
        npc = self.eyes.pos.get(self.bot)
        me.move = (0.0, 0.0, False, False)
        if not npc:
            return
        flat = math.dist((me.pos[0], me.pos[2]), (npc[0], npc[2]))
        if flat < self.keep and not self.still:
            me.stop_use()
            self.draw = 0
            me.look_at(2 * me.pos[0] - npc[0], me.pos[1] + 1.6, 2 * me.pos[2] - npc[2])
            me.move = (1.0, 0.0, me.on_ground, True)
            return
        t = flat / 2.7
        me.look_at(npc[0], npc[1] + 1.2 + 0.027 * t * t, npc[2])
        if self.draw == 0:
            me.start_use(False)
        self.draw += 1
        if self.draw > 22:
            me.stop_use()
            self.draw, self.shots = 0, self.shots + 1


def idle(me):
    me.move = (0.0, 0.0, False, False)


class Scene:
    def __init__(self, sim, eyes, log, i, name):
        self.sim, self.eyes, self.log, self.rc = sim, eyes, log, rcon()
        self.lane, self.name = Lane(i, "overworld"), name
        self.x, self.y, self.z = self.lane.x, self.lane.y, self.lane.z
        self.p = self.bot = self.uid = None
        self.gap = 0

    def start(self, npc, kit="diamond", dist=9.0):
        self.p = enter(self.sim, self.rc, self.lane, self.name)
        self.gap = dress(self.rc, self.name, kit)
        self.npc(npc, dist)
        return self

    def npc(self, npc, dist=9.0):
        self.bot = call_npc(self.sim, self.rc, self.eyes, self.p, npc, self.lane, dist)
        if not self.bot:
            raise RuntimeError(f"{npc} did not spawn")
        self.uid = Sim_uuid(self.rc, self.bot)

    def provoke(self):
        """One honest hit, so that the fight starts the normal way."""
        t = time.time()
        for _ in range(6):
            x, y, z = self.p.pos
            self.rc(f"tp {self.bot} {x + 2} {y} {z}")
            time.sleep(0.4)
            self.p.look_at(x + 2, y + 1.4, z)
            time.sleep(0.15)
            self.p.attack(self.uid)
            time.sleep(0.7)
            if self.log.since(t, f"PROVOKED {self.bot} "):
                return True
        return False

    def put(self, x, y, z):
        self.p.floor = y
        self.rc(f"tp {self.name} {x} {y} {z}")
        time.sleep(0.3)

    def watch(self, secs, until=lambda: False) -> dict:
        t0, rows = time.time(), []
        d0 = self.p.deaths
        while time.time() - t0 < secs and self.p.deaths == d0 and not until():
            time.sleep(0.1)
            n = self.eyes.pos.get(self.bot)
            if n:
                rows.append((time.time() - t0, reach(self.p.pos, n), self.p.health, self.eyes.hp.get(self.bot) or 0, n))
        lost = [a[2] - b[2] for a, b in zip(rows, rows[1:]) if a[2] > b[2]]
        still = sum(math.dist(a[4], b[4]) < 0.3 and b[1] > 4 for a, b in zip(rows, rows[20:]))
        lines = self.log.since(t0, self.bot)
        return {"secs": round(time.time() - t0, 1), "player_died": self.p.deaths > d0, "player_lost_hp": round(sum(lost), 1), "hits": len(lost),
                "first_hit": next((round(b[0], 1) for a, b in zip(rows, rows[1:]) if a[2] > b[2]), None),
                "npc_hp": [round(rows[0][3], 1), round(rows[-1][3], 1)] if rows else None, "near": round(min((r[1] for r in rows), default=99), 1),
                "contact": round(sum(r[1] <= 3.5 for r in rows) / max(1, len(rows)), 2), "stood_still_far": round(still / max(1, len(rows)), 2),
                "tele": [re.search(r"move=(\S+)", ln)[1] for ln in lines if "TELEPORT" in ln], "skills": [ln.split("PVP_SKILL ")[1].split()[1] for ln in lines if "PVP_SKILL" in ln],
                "end": [ln.split("[MC1-HUMAN-AI] ")[1][:90] for ln in lines if re.search("KILLED|DISENGAGE|NPC_VICTORY", ln)]}

    def end(self):
        for bot in {self.bot} - {None}:
            self.rc(f"humanai detach {bot}")
            self.rc(f"player {bot} kill")
        if self.p:
            self.p.brain = None
            self.p.leave()

    def human(self, skill=0.6, bot=None, **kw):
        bot = bot or self.bot
        return Human(self.eyes, bot, Sim_uuid(self.rc, bot), skill, random.Random(self.lane.i), self.gap, **kw)


def pillar(s, npc, height, bow):
    s.start(npc)
    px = s.x + 9
    s.rc(f"fill {px} {s.y} {s.z} {px} {s.y + height - 1} {s.z} minecraft:cobblestone")
    s.provoke()
    s.put(px + .5, s.y + height, s.z + .5)
    if bow:
        s.rc(f"item replace entity {s.name} hotbar.0 with minecraft:bow[minecraft:enchantments={{\"minecraft:power\":2}}]")
        s.rc(f"give {s.name} minecraft:arrow 64")
        s.p.brain = Archer(s.eyes, s.bot, still=True)
    r = s.watch(80)
    r["still_on_top"] = s.p.pos[1] > s.y + height - 0.6
    r["pillar_left"] = "passed" in s.rc(f"execute if block {px} {s.y + height - 1} {s.z} minecraft:cobblestone")
    return r


def water(s, npc):
    s.start(npc)
    a, b = s.x + 6, s.x + 16
    s.rc(f"fill {a} {s.y - 5} {s.z - 5} {b} {s.y - 1} {s.z + 5} minecraft:water")
    s.provoke()
    s.put(s.x + 11.5, s.y - 1.4, s.z + .5)
    return s.watch(70)


def house(s, npc, door):
    s.start(npc)
    a, b = s.x + 8, s.x + 14
    s.rc(f"fill {a} {s.y} {s.z - 3} {b} {s.y + 3} {s.z + 3} minecraft:cobblestone hollow")
    s.rc(f"fill {a + 1} {s.y} {s.z - 2} {b - 1} {s.y} {s.z + 2} minecraft:air")
    if door:
        s.rc(f"setblock {a} {s.y} {s.z} minecraft:oak_door[facing=west,half=lower]")
        s.rc(f"setblock {a} {s.y + 1} {s.z} minecraft:oak_door[facing=west,half=upper]")
    s.provoke()
    s.put(s.x + 11.5, s.y, s.z + .5)
    s.rc(f"tp {s.bot} {s.x + 3.5} {s.y} {s.z + .5}")
    r = s.watch(70)
    r["walls_broken"] = s.rc(f"execute store result score a sim run fill {a} {s.y} {s.z - 3} {b} {s.y + 3} {s.z + 3} minecraft:glass replace minecraft:cobblestone")
    return r


def boat_player(s, npc):
    s.start(npc)
    s.provoke()
    s.rc(f"summon minecraft:oak_boat {s.x + 6.5} {s.y} {s.z + .5} {{Tags:[\"b{s.lane.i}\"]}}")
    s.p.floor = None
    s.rc(f"ride {s.name} mount @e[tag=b{s.lane.i},limit=1]")
    r = s.watch(45)
    r["riding"] = "riding" in s.rc(f"ride {s.name} mount {s.name}").lower() or s.rc(f"data get entity {s.name} RootVehicle")[:80]
    return r


def boat_npc(s, npc):
    s.start(npc)
    s.provoke()
    s.rc(f"summon minecraft:oak_boat {s.x + 5.5} {s.y} {s.z + .5} {{Tags:[\"b{s.lane.i}\"]}}")
    s.put(s.x - 4.5, s.y, s.z + .5)
    s.rc(f"ride {s.bot} mount @e[tag=b{s.lane.i},limit=1]")
    return s.watch(30)


def hole(s, npc, who):
    s.start(npc)
    hx = s.x + 8
    s.rc(f"fill {hx} {s.y - 4} {s.z} {hx} {s.y - 1} {s.z} minecraft:air")
    s.provoke()
    if who == "player":
        s.put(hx + .5, s.y - 4, s.z + .5)
        s.rc(f"tp {s.bot} {s.x + 2.5} {s.y} {s.z + .5}")
    else:
        s.put(s.x - 2.5, s.y, s.z + .5)
        s.rc(f"tp {s.bot} {hx + .5} {s.y - 4} {s.z + .5}")
    return s.watch(60)


def flee(s, npc):
    s.start(npc, "iron")
    s.provoke()
    x0 = s.p.pos[0]

    def run(me):
        me.look_at(me.pos[0] - 50, me.pos[1] + 1.6, me.pos[2])
        me.move = (1.0, 0.0, False, True)
    s.p.brain = run
    r = {"running": s.watch(25), "ran": round(x0 - s.p.pos[0])}
    s.p.brain = idle
    s.p.floor = 200     # far above: out of its reach
    s.rc(f"tp {s.name} {s.x + 120} 200 {s.z}")
    r["away"] = s.watch(100, lambda: bool(s.log.since(time.time() - 95, f"DISENGAGE_NEUTRAL {s.bot}")))
    r["heard"] = s.p.heard_since(time.time() - 130)[-6:]
    return r


def kite(s, npc):
    s.start(npc, "diamond")
    s.rc(f"item replace entity {s.name} hotbar.0 with minecraft:bow[minecraft:enchantments={{\"minecraft:power\":3}}]")
    s.rc(f"give {s.name} minecraft:arrow 64")
    s.p.brain = a = Archer(s.eyes, s.bot, keep=10)
    r = s.watch(120, lambda: s.eyes.seen.get(s.bot, 0) < time.time() - 1.5)
    return {**r, "shots": a.shots}


def mount(s, npc):
    """Somebody attacks the horse of a rider who only warned him."""
    s.start(npc, "diamond", 2.5)
    m = f"@e[tag=mc1_mount_{npc},limit=1]"
    u, t = Sim_uuid(s.rc, m), time.time()
    hp0 = s.sim.num(m, "Health")
    for _ in range(5):
        x, y, z = s.p.pos
        s.rc(f"tp {m} {x + 2} {y} {z}")
        time.sleep(0.5)
        s.p.attack(u)
        time.sleep(0.8)
    return {"mount_hp": [hp0, s.sim.num(m, "Health")], "provoked": len(s.log.since(t, f"PROVOKED {s.bot} "))}


def totem(s, npc):
    s.start(npc, "iron")
    s.rc(f"item replace entity {s.name} weapon.offhand with minecraft:totem_of_undying")
    s.provoke()
    s.p.brain = idle
    r = s.watch(90)
    r["totem_left"] = s.rc(f"clear {s.name} minecraft:totem_of_undying 0")
    r["victories"] = len(s.log.since(0, f"NPC_VICTORY {s.bot} OVER {s.name}"))
    time.sleep(12)
    r["heard"] = [m[:200] for m in s.p.heard if not m[1].startswith("[bar]")][-8:]
    return r


def two_npcs(s, a, b):
    s.start(a)
    first = s.bot
    s.npc(b, 11)
    second = s.bot
    out = []
    for bot in (first, second):
        s.bot = bot
        s.p.brain = s.human(0.6, bot)
        s.gap = 0
        out.append(s.watch(120, lambda bot=bot: s.eyes.seen.get(bot, 0) < time.time() - 1.5))
        if s.p.deaths:
            break
    s.rc(f"player {first} kill")
    return out


def two_players(s, npc):
    s.start(npc, "iron")
    q = enter(s.sim, s.rc, s.lane, s.name + "b")
    gap = dress(s.rc, q.name, "iron")
    q.brain = Human(s.eyes, s.bot, s.uid, 0.6, random.Random(9), gap)
    s.p.brain = s.human(0.6)
    r = s.watch(150, lambda: s.eyes.seen.get(s.bot, 0) < time.time() - 1.5)
    r["second_player_died"] = q.deaths
    time.sleep(4)
    r["heard_1"], r["heard_2"] = ([m[:200] for t, m in list(x.heard)[-5:]] for x in (s.p, q))
    q.leave()
    return r


def patience(s, npc, dist, secs=150):
    """Nobody hits anybody: when does it draw steel, or go away?"""
    s.start(npc, "iron", dist)
    t0 = time.time()
    s.p.brain = idle
    r = s.watch(secs, lambda: bool(s.log.since(t0, f"STANCE {s.bot} -> HOSTILE")) or s.eyes.seen.get(s.bot, 0) < time.time() - 1.5)
    return {"waited": r["secs"], "hostile": bool(s.log.since(t0, f"STANCE {s.bot} -> HOSTILE")), "gone": s.eyes.seen.get(s.bot, 0) < time.time() - 1.5,
            "heard": [m[:200] for t, m in s.p.heard if t > t0 - 8][:8]}


def quits(s, npc):
    s.start(npc, "iron")
    s.provoke()
    s.p.brain = s.human(0.4)
    s.watch(6)
    s.p.leave()
    t = time.time()
    s.sim.wait(lambda: s.eyes.seen.get(s.bot, 0) < time.time() - 1.5, 120)
    return {"npc_gone_after": round(s.eyes.seen.get(s.bot, 0) - t, 1), "lines": [ln[-120:] for ln in s.log.since(t, s.bot)][:5]}


def spar(s, npc, level, how):
    s.p = enter(s.sim, s.rc, s.lane, s.name)
    s.gap = dress(s.rc, s.name, "iron")
    inv = s.rc(f"data get entity {s.name} Inventory")
    s.bot, t0 = npc.capitalize(), time.time()
    s.p.say(f"!spar {npc} {level}")
    if not s.sim.wait(lambda: any("spar" in ln.lower() for ln in s.log.since(t0, s.bot)) or s.eyes.seen.get(s.bot, 0) > t0 + 0.3, 20):
        return {"end": "no spar", "heard": s.p.heard_since(t0)}
    s.sim.wait(lambda: s.log.since(t0, f"SPAR_START {s.bot}"), 15, 0.05)
    s.uid = Sim_uuid(s.rc, s.bot)
    s.p.brain = s.human(0.8) if how in ("win", "yield") else idle
    if how == "yield":
        s.watch(4)
        s.p.say("enough, i yield")
    elif how == "run":
        s.rc(f"tp {s.name} {s.x + 100} {s.y} {s.z}")
    r = s.watch(200, lambda: bool(s.log.since(t0, "SPAR_END", s.bot)) or s.eyes.seen.get(s.bot, 0) < time.time() - 1.5)
    s.p.brain = idle
    time.sleep(4)
    r.update(lines=[ln.split("AI] ")[1][:120] for ln in s.log.since(t0, "SPAR", s.bot)], deaths=s.p.deaths, hp=s.p.health,
             heard=[m[:200] for m in s.p.heard_since(t0) if not m.startswith("[bar]")][-6:],
             same_items=inv.split("entity data:")[-1][:4000] == s.rc(f"data get entity {s.name} Inventory").split("entity data:")[-1][:4000])
    return r


def companion(s, npc, hire):
    """A hired companion beside a beginner in iron, against a bandit."""
    s.p = enter(s.sim, s.rc, s.lane, s.name)
    s.gap = dress(s.rc, s.name, "iron")
    s.rc(f"give {s.name} minecraft:emerald_block 32")
    t0 = time.time()
    if hire:
        s.p.say("!npc spawn_traders")
        s.sim.wait(lambda: any("Thorne" in n for n in s.eyes.pos), 40)
        time.sleep(3)
        for q in (f"@thorne I want to hire {hire}", "yes"):
            s.p.say(q)
            time.sleep(9)
    here = hire.capitalize() if hire else ""
    out = {"hired": bool(hire and s.eyes.pos.get(here)), "talk": [m[:260] for m in s.p.heard_since(t0) if not m.startswith("[bar]")][-8:]}
    if hire and not out["hired"]:
        return out
    s.npc(npc)
    s.p.brain = s.human(0.4)
    r = s.watch(150, lambda: s.eyes.seen.get(s.bot, 0) < time.time() - 1.5)
    out.update(r, companion_alive=bool(hire) and s.eyes.seen.get(here, 0) > time.time() - 2)
    time.sleep(3)
    out["after"] = [m[:200] for t, m in list(s.p.heard)[-6:]]
    return out


WAVES = [
    [(pillar, "riven", 3, False), (pillar, "corvus", 8, True), (water, "bjorn"), (house, "morrigan", True), (house, "kiana", False),
     (boat_player, "zahir"), (boat_npc, "garrett"), (hole, "vexia", "player")],
    [(hole, "riven", "npc"), (flee, "kaelen"), (flee, "sylas"), (kite, "bjorn"), (totem, "corvus"), (water, "vexia"), (patience, "garrett", 15), (patience, "kiana", 3)],
    [(two_npcs, "garrett", "riven"), (two_players, "kaelen"), (quits, "morrigan"), (spar, "corvus", 2, "win"), (spar, "bjorn", 2, "lose"),
     (spar, "sylas", 3, "yield"), (spar, "zahir", 1, "run"), (kite, "kiana")],
    [(mount, "zahir"), (companion, "riven", "sera"), (companion, "corvus", ""), (two_npcs, "morrigan", "vexia"), (patience, "kaelen", 6), (pillar, "bjorn", 5, False),
     (hole, "garrett", "player")],
]


def restart(sim, eyes, log):
    """The director is updated while NPCs are in the world: they must stay, not vanish."""
    s = Scene(sim, eyes, log, 0, "S80").start("corvus")
    s.p.say("@god hello")
    time.sleep(12)
    before = sorted(n for n in eyes.pos if n not in ("S80", "Watcher", "Aetherion"))      # God says goodbye when the director stops
    t = time.time()
    sh(f"docker restart {box('ai-director')}")
    time.sleep(45)
    there = sorted(n for n, at in eyes.seen.items() if at > time.time() - 2 and n not in ("S80", "Watcher"))
    never_gone = all(not log.since(t, f"DETACHED {n}") for n in before)
    sim.check("NPCs survive a director restart", before == there and never_gone, {"before": before, "after": there, "never detached": never_gone,
              "log": sh(f"docker logs --since 60s {box('ai-director')} 2>&1 | grep -iE 'soft-reload|cleanup' | tail -3")})
    s.end()


def run(sim):
    prepare(sim)
    eyes, log = Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    lock = threading.Lock()

    def one(i, name, task):
        fn, *args = task
        s = Scene(sim, eyes, log, i, name)
        key = " ".join(map(str, (fn.__name__, *args)))
        try:
            res = fn(s, *args)
            ok = None
        except Exception as exc:  # noqa: BLE001
            import traceback
            res, ok = "CRASH " + repr(exc) + traceback.format_exc()[-500:], False
        s.end()
        with lock:
            sim.check(key, ok, res)

    for w, wave in enumerate(WAVES):
        th = [threading.Thread(target=one, args=(i, f"S{w}{i}", t), daemon=True) for i, t in enumerate(wave)]
        for t in th:
            t.start()
            time.sleep(1.5)
        for t in th:
            t.join(420)
        for i in range(len(wave)):      # fresh ground for the next wave
            x = i * 260
            sim.rcon(f"fill {x - 6} 56 -8 {x + 20} 61 8 minecraft:dirt")
            sim.rcon(f"fill {x - 6} 62 -8 {x + 20} 72 8 minecraft:air")
        time.sleep(5)
    sim.case(restart, eyes, log)
