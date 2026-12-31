"""A player that fights like a person: own physics (vanilla constants), sprint, crits, shield, golden apples.

The server checks every step and hit as for any client. Where NPCs are is polled over RCON (Eyes), about 0.1 s late,
which is also a fair ping.
"""

from __future__ import annotations

import math
import random
import re
import struct
import threading

import gametime as time
from mcclient import Buf, SimPlayer, plain, varint

BOTS = ("Garrett", "Riven", "Vexia", "Kaelen", "Rowan", "Malakor", "Ignis", "Valkyr", "Malrec", "Vanguard", "Duskshot",
        "Acolyte", "Morrigan", "Sera", "Finn", "Corvus", "Elara", "Garrick", "Thalassa", "Zahir", "Bjorn", "Kiana", "Sylas")
_VEC = r"\[(-?[\d.E-]+)d, (-?[\d.E-]+)d, (-?[\d.E-]+)d\]"


def lp_vec(b: Buf) -> tuple[float, float, float]:
    """Packed velocity of 26.4.1 (net.minecraft.network.LpVec3)."""
    b0 = b.take(1)[0]
    if b0 == 0:
        return 0.0, 0.0, 0.0
    v = b0 | b.take(1)[0] << 8 | b.unpack("I")[0] << 16
    scale = b0 & 3
    if b0 & 4:
        scale |= (b.varint() & 0xFFFFFFFF) << 2
    return tuple((min(v >> s & 32767, 32766) * 2 / 32766 - 1) * scale for s in (3, 18, 33))


class Watcher(SimPlayer):
    """An operator who only looks on. His answers come back as his own chat: the server keeps one answer buffer for ALL
    RCON connections, so polling over RCON mixes its text into the director's answers (and the other way round)."""

    def _play_packet(self, name: str, buf: Buf) -> None:
        if name == "system_chat":
            text = plain(buf.nbt())
            if text.startswith("commands.data.entity.query("):
                self.answers.append(text)
                return
            if text.startswith("commands.time.query"):      # closes one round of questions
                self.rounds.append((time.time(), self.answers))
                self.answers = []
                return
        elif name == "level_chunk_with_light":
            return
        super()._play_packet(name, buf)


class Eyes(threading.Thread):
    """Position and health of all NPCs, ten times a game second."""

    def __init__(self, sim, period: float = 0.1) -> None:
        super().__init__(daemon=True)
        self.w, self.period = Watcher("Watcher", sim.packets), period
        self.w.answers, self.w.rounds = [], []
        self.lag: list[float] = []      # game seconds from a question to its answer
        self.w.join()
        for c in ("op Watcher", "gamemode spectator Watcher", "tp Watcher -3000 100 -3000", "tag Watcher add sim"):
            sim.rcon(c)
        self.pos: dict[str, tuple] = {}
        self.hp: dict[str, float] = {}
        self.seen: dict[str, float] = {}
        self.stop, self.errors, self.mobs = False, 0, False      # mobs: also those with the tag "cal" (they need a CustomName)

    def run(self) -> None:
        """An answer counts one period after its question; at a high world speed it may come later than that."""
        asked: list[float] = []
        ask_at = 0.0
        while not self.stop:
            try:
                now = time.time()
                if self.w.rounds and now >= asked[0] + self.period:
                    came, answers = self.w.rounds.pop(0)
                    self.lag.append(came - asked.pop(0))
                    self._note(answers, now)
                elif now >= ask_at:
                    ask_at, asked = now + self.period, [*asked, now]
                    for what in ("@a[tag=!sim]", "@e[tag=cal]")[:1 + self.mobs]:
                        for path in ("Pos", "Health"):
                            self.w.command(f"execute as {what} run data get entity @s {path}")
                    self.w.command("time query gametime")
                else:
                    due = min(ask_at, asked[0] + self.period) if self.w.rounds else ask_at
                    time.sleep(max(0.002, min(0.02, due - now)))
            except Exception:  # noqa: BLE001
                self.errors += 1
                time.sleep(self.period)

    def _note(self, answers: list[str], now: float) -> None:
        pos, hp = {}, {}
        for a in answers:
            if m := re.search(r"(\w+), " + _VEC + r"\)$", a):
                pos[m[1]] = tuple(map(float, m.groups()[1:]))
                self.seen[m[1]] = now
            elif m := re.search(r"(\w+), (-?[\d.E-]+)f\)$", a):
                hp[m[1]] = float(m[2])
        if pos:
            self.pos = pos
        self.hp = {**self.hp, **hp}


class LogTail(threading.Thread):
    """Lines of the server log with the time they were read."""

    def __init__(self, path) -> None:
        super().__init__(daemon=True)
        self.path, self.at, self.lines, self.stop = path, path.stat().st_size, [], False

    def run(self) -> None:
        rest = b""
        while not self.stop:
            if self.path.stat().st_size < self.at:      # a new file since midnight
                self.at, rest = 0, b""
            with self.path.open("rb") as fh:
                fh.seek(self.at)
                chunk = fh.read()
            self.at += len(chunk)
            *full, rest = (rest + chunk).split(b"\n")
            t = time.time()
            self.lines += [(t, re.sub(r" #[0-9a-f]{32}\s*$", "", ln.decode("utf-8", "replace"))) for ln in full if b"MC1-HUMAN-AI" in ln]
            time.sleep(0.1)

    def since(self, t: float, *needles: str) -> list[str]:
        return [ln for ts, ln in self.lines[-6000:] if ts >= t and all(n in ln for n in needles)]


class Fighter(SimPlayer):
    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self.eid, self.v, self.plock = -1, [0.0, 0.0, 0.0], threading.RLock()
        self.floor, self.move, self.brain = None, (0.0, 0.0, False, False), None
        self.sprinting, self.using, self.kicks, self.frozen = False, False, 0, False
        self.brain_error, self.shield_back, self.steps, self.late = "", 0.0, 0, []

    # --- wire ---
    def _play_packet(self, name: str, buf: Buf) -> None:
        if name == "login":
            self.eid = buf.unpack("i")[0]
        elif name == "set_entity_motion":
            if buf.varint() == self.eid:
                with self.plock:
                    self.v, self.kicks = list(lp_vec(buf)), self.kicks + 1
        elif name == "player_position":
            with self.plock:
                super()._play_packet(name, buf)
                self.v = [0.0, 0.0, 0.0]
        elif name == "respawn":
            self._send("player_loaded")
        elif name == "cooldown":        # an axe took the shield away for a while
            if "shield" in buf.string():
                self.shield_back = time.time() + buf.varint() / 20
        else:
            super()._play_packet(name, buf)

    def _ticks(self) -> None:
        nxt = time.time()
        try:
            while not self.closed:
                nxt = max(nxt + 0.05, time.time() - 0.1)
                time.sleep(max(0.0, nxt - time.time()))
                if self.state != "play":
                    continue
                self.steps += 1
                self.late.append(time.time() - nxt)     # game seconds behind its own clock
                if self.brain:
                    try:
                        self.brain(self)
                    except Exception as exc:  # noqa: BLE001
                        self.brain_error = repr(exc)
                with self.plock:
                    if self.floor is not None:
                        self._physics()
                    pos, rot, ground = self.pos, self.rot, self.on_ground
                self._send("move_player_pos_rot", struct.pack(">dddffb", *pos, *rot, 1 if ground else 0))
                self._send("client_tick_end")
        except OSError:
            pass

    def _physics(self) -> None:
        fwd, side, jump, sprint = self.move
        x, y, z = self.pos
        floor = self.floor(x, z) if callable(self.floor) else self.floor
        ground = y <= floor + 1e-6 and self.v[1] <= 0
        sprint = sprint and fwd > 0 and not self.using
        if sprint != self.sprinting:
            self.sprinting = sprint
            self._send("player_command", varint(self.eid) + varint(1 if sprint else 2) + varint(0))
        n = math.hypot(fwd, side)
        k = 0.98 * (0.2 if self.using else 1.0) / max(1.0, n)
        yaw = math.radians(self.rot[0])
        sx, sz = -math.sin(yaw), math.cos(yaw)          # forward
        lx, lz = math.cos(yaw), math.sin(yaw)           # left
        if jump and ground:
            self.v[1] = 0.42
            if sprint:
                self.v[0] += 0.2 * sx
                self.v[2] += 0.2 * sz
        acc = (0.13 if sprint else 0.1) if ground else (0.026 if sprint else 0.02)
        self.v[0] += (sx * fwd + lx * side) * k * acc
        self.v[2] += (sz * fwd + lz * side) * k * acc
        nx, ny, nz = x + self.v[0], y + self.v[1], z + self.v[2]
        nfloor = self.floor(nx, nz) if callable(self.floor) else self.floor
        self.on_ground = ny <= nfloor
        if self.on_ground:
            ny, self.v[1] = nfloor, 0.0
        self.pos = (nx, ny, nz)
        f = 0.546 if ground else 0.91
        self.v = [self.v[0] * f, (self.v[1] - 0.08) * 0.98 if not self.on_ground else 0.0, self.v[2] * f]

    # --- hands ---
    def start_use(self, offhand: bool) -> None:
        self.use(offhand)
        self.using = True

    def stop_use(self) -> None:
        if self.using:
            self.release()
            self.using = False


def reach(p, q) -> float:
    """From the eyes to the nearest point of a player-sized body."""
    ey = p[1] + 1.62
    dx = max(abs(q[0] - p[0]) - 0.3, 0)
    dz = max(abs(q[2] - p[2]) - 0.3, 0)
    dy = max(q[1] - ey, ey - q[1] - 1.8, 0)
    return math.sqrt(dx * dx + dy * dy + dz * dz)


class Human:
    """`skill` = share of the possible hits a person gets out when the enemy is in reach (0.4 beginner, 0.6 average, 0.8 good, 1.0 never misses a beat)."""

    COOLDOWN = {"sword": 13, "axe": 20, "mace": 34}

    def __init__(self, eyes: Eyes, name: str, uid, skill: float, rng: random.Random, gapples: int, *, weapon: str = "sword",
                 shield: bool = True, eat_at: float | None = None) -> None:
        self.eyes, self.name, self.uid, self.skill, self.rng = eyes, name, uid, skill, rng
        self.gapples, self.weapon, self.shield = gapples, weapon, shield
        self.eat_at = eat_at if eat_at is not None else (9 if skill > 0.5 else 7)
        self.cd = self.COOLDOWN[weapon]
        self.since = 99           # ticks since the last own hit
        self.p_hit = 1 / (1 + self.cd * (1 / skill - 1))
        self.crit = min(0.7, max(0.1, skill - 0.25))
        self.side, self.flip, self.jumping, self.block, self.eat = 1, 0, 0, 0, 0
        self.swings, self.eaten, self.blocked, self.go = 0, 0, 0, True
        self.hits: list[tuple] = []     # (time, reach, ticks since the last one, enemy health, on the ground) of every swing

    def __call__(self, me: Fighter) -> None:
        self.since += 1
        npc = self.eyes.pos.get(self.name)
        if not npc or me.health <= 0:
            me.move = (0.0, 0.0, False, False)
            me.stop_use()
            self.eat = self.block = 0
            return
        me.look_at(npc[0], npc[1] + 1.4, npc[2])
        if not self.go:
            return
        d, flat = reach(me.pos, npc), math.dist((me.pos[0], me.pos[2]), (npc[0], npc[2]))
        self.flip -= 1
        if self.flip <= 0:
            self.side, self.flip = self.rng.choice((-1, 0, 1, 1, -1)), self.rng.randint(12, 40)
        # eating
        if self.eat:
            self.eat -= 1
            me.move = (-1.0, self.side, False, False)
            if self.eat == 0:
                me.using = False
                me.hotbar(0)
            return
        if self.gapples and me.health < self.eat_at:
            me.stop_use()
            self.block = 0
            me.hotbar(1)
            me.start_use(False)
            self.gapples, self.eaten, self.eat = self.gapples - 1, self.eaten + 1, 34
            return
        if self.jumping:            # a critical hit: jump, then strike on the way down
            self.jumping -= 1
            me.move = (0.6 if flat > 2 else 0.0, 0.0, False, False)
            if me.v[1] < -0.1 and not me.on_ground:
                if d <= 3.0:
                    self._hit(me)
                self.jumping = 0
            return
        fwd = 1.0 if flat > 2.7 else (-1.0 if flat < 1.7 else 0.0)
        me.move = (fwd, self.side * (0.3 if fwd > 0 else 1.0), flat > 6 and self.skill > 0.5, flat > (3.5 if self.skill < 0.6 else 2.5))
        ready = self.since >= self.cd
        if self.block:
            self.block -= 1
            self.blocked += 1
            if self.block == 0 or (ready and d <= 3.0) or flat > 14:
                self.block = 0
                me.stop_use()
            return
        if ready and d <= 3.0 and self.rng.random() < self.p_hit:
            if me.on_ground and self.rng.random() < self.crit:
                self.jumping = 14
                me.move = (0.6 if flat > 2 else 0.0, 0.0, True, False)
            else:
                self._hit(me)
        elif self.shield and not ready and flat < 5 and self.since < 4 and self.rng.random() < 0.18:
            self.block = self.cd - 3
            me.start_use(True)

    def _hit(self, me: Fighter) -> None:
        npc = self.eyes.pos.get(self.name)
        self.hits.append((time.time(), round(reach(me.pos, npc), 1), self.since, self.eyes.hp.get(self.name), me.on_ground))
        me.attack(self.uid)
        self.since = 0
        self.swings += 1


class Careful(Human):
    """Keeps the shield up between his own blows; below half health he runs off, eats and comes back."""

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self.eat_at, self.crit, self.away, self.raise_at, self.guard = 10, 0.15, 0, 0, True

    def __call__(self, me: Fighter) -> None:
        self.since += 1
        npc = self.eyes.pos.get(self.name)
        if not npc or me.health <= 0:
            me.move = (0.0, 0.0, False, False)
            me.stop_use()
            self.eat = self.away = 0
            return
        d, flat = reach(me.pos, npc), math.dist((me.pos[0], me.pos[2]), (npc[0], npc[2]))
        self.flip -= 1
        if self.flip <= 0:
            self.side, self.flip = self.rng.choice((-1, 0, 1, 1, -1)), self.rng.randint(12, 40)
        if self.eat:
            self.eat -= 1
            me.look_at(npc[0], npc[1] + 1.4, npc[2])
            me.move = (-1.0, self.side, False, False)
            if self.eat == 0:
                me.using = False
                me.hotbar(0)
            return
        if self.gapples and me.health < self.eat_at and not self.away:
            me.stop_use()
            self.away = 70
        if self.away:
            self.away -= 1
            me.look_at(2 * me.pos[0] - npc[0], me.pos[1] + 1.6, 2 * me.pos[2] - npc[2])
            me.move = (1.0, 0.0, flat < 6, True)
            if flat > 9 or self.away == 0:
                self.away = 0
                me.hotbar(1)
                me.start_use(False)
                self.gapples, self.eaten, self.eat = self.gapples - 1, self.eaten + 1, 34
            return
        me.look_at(npc[0], npc[1] + 1.4, npc[2])
        self.engage(me, npc, d, flat)

    def engage(self, me: Fighter, npc, d: float, flat: float) -> None:
        if self.jumping:
            self.jumping -= 1
            me.move = (0.6 if flat > 2 else 0.0, 0.0, False, False)
            if me.v[1] < -0.1 and not me.on_ground:
                if d <= 3.0:
                    self._hit(me)
                self.jumping = 0
            return
        fwd = 1.0 if flat > 2.7 else (-1.0 if flat < 1.7 else 0.0)
        me.move = (fwd, self.side * (0.3 if fwd > 0 else 1.0), flat > 6, flat > 2.5)
        if self.since >= self.cd and d <= 3.0 and self.rng.random() < self.p_hit:
            me.stop_use()
            if me.on_ground and self.rng.random() < self.crit:
                self.jumping = 14
                me.move = (0.6 if flat > 2 else 0.0, 0.0, True, False)
            else:
                self._hit(me)
        elif me.using and flat > 3.8:
            me.stop_use()               # run after him instead of creeping behind the shield
        elif not me.using and self.guard and self.since >= self.raise_at and flat < 3.6 and time.time() > me.shield_back:
            me.start_use(True)
        elif me.using:
            self.blocked += 1

    def _hit(self, me: Fighter) -> None:
        super()._hit(me)
        self.raise_at, self.guard = self.rng.randint(3, 6), self.rng.random() < 0.5 + 0.45 * self.skill


class Bowman(Careful):
    """Careful, and shoots at everything beyond six blocks (hotbar 3, 32 arrows)."""

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self.arrows, self.draw, self.full, self.last, self.shots, self.drift = 32, 0, 22, None, 0, (0.0, 0.0, 0.0)

    def engage(self, me: Fighter, npc, d: float, flat: float) -> None:
        now = time.time()
        if self.last is None or now - self.last[0] > 0.3:
            if self.last:
                dt = (now - self.last[0]) * 20
                self.drift = tuple((a - b) / dt for a, b in zip(npc, self.last[1]))
            self.last = (now, npc)
        if self.arrows and not self.jumping and (flat > 6 or (self.draw and flat > 4)):
            t = flat / 2.85
            err = (1 - self.skill) * 0.09 * flat       # half a block at 14 blocks for an average person
            if self.draw == 0:
                me.stop_use()
                me.hotbar(2)
                self.miss = [self.rng.gauss(0, err) for _ in range(3)]
            elif self.draw == 1:
                me.start_use(False)
            me.look_at(npc[0] + self.drift[0] * t + self.miss[0], npc[1] + 1.1 + 0.025 * t * t + self.miss[1] * 0.6,
                       npc[2] + self.drift[2] * t + self.miss[2])
            me.move = (0.0, float(self.side), False, False)
            self.draw += 1
            if self.draw > self.full:
                me.stop_use()
                self.draw, self.arrows, self.shots = 0, self.arrows - 1, self.shots + 1
                self.full = 23 + self.rng.randint(0, 8)
            return
        if self.draw:                   # he is close: back to the sword
            self.draw = 0
            me.hotbar(0)
            me.using = False
        super().engage(me, npc, d, flat)


class MeleeGuard(Human):
    """The melee player, but behind his shield between two blows like the careful one; he still eats in front of the enemy."""

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self.raise_at = 4

    def __call__(self, me: Fighter) -> None:
        super().__call__(me)
        npc = self.eyes.pos.get(self.name)
        if npc and self.go and not (self.eat or self.jumping or me.using) and me.health > 0 and self.raise_at <= self.since < self.cd - 1 \
                and math.dist((me.pos[0], me.pos[2]), (npc[0], npc[2])) < 3.6 and time.time() > me.shield_back:
            self.block = self.cd - 1 - self.since
            me.start_use(True)


class MeleeRetreat(Careful):
    """The careful player without the shield: he still runs off to eat, and strikes as many critical blows as the melee one."""

    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self.crit = min(0.7, max(0.1, self.skill - 0.25))

    def engage(self, me: Fighter, npc, d: float, flat: float) -> None:
        self.guard = False
        super().engage(me, npc, d, flat)


STYLES = {"melee": Human, "careful": Careful, "bow": Bowman, "melee+guard": MeleeGuard, "melee+retreat": MeleeRetreat}
BOWS = {"iron": 0, "iron+": 1, "diamond": 3, "dia+nsword": 3, "netherite": 4}


def enchant(item: str, **levels: int) -> str:
    inner = ",".join(f'"minecraft:{k}":{v}' for k, v in levels.items() if v)
    return f"minecraft:{item}[minecraft:enchantments={{{inner}}}]" if inner else f"minecraft:{item}"


KITS = {   # the same kits as the numeric model (design/pvp_sim.py)
    "iron": ("iron", 0, "iron_sword", 0, 1),
    "iron+": ("iron", 2, "iron_sword", 2, 2),
    "diamond": ("diamond", 3, "diamond_sword", 4, 3),
    "netherite": ("netherite", 4, "netherite_sword", 5, 5),
    "dia+nsword": ("diamond", 3, "netherite_sword", 4, 3),
}


def dress(rc, name: str, kit: str, weapon: str | None = None, bow: bool = False) -> int:
    mat, prot, sword, sharp, gap = KITS[kit]
    rc(f"clear {name}")
    for slot, part in (("head", "helmet"), ("chest", "chestplate"), ("legs", "leggings"), ("feet", "boots")):
        rc(f"item replace entity {name} armor.{slot} with {enchant(f'{mat}_{part}', protection=prot)}")
    rc(f"item replace entity {name} hotbar.0 with {weapon or enchant(sword, sharpness=sharp)}")
    rc(f"item replace entity {name} hotbar.1 with minecraft:golden_apple {gap}")
    rc(f"item replace entity {name} weapon.offhand with minecraft:shield")
    if bow:
        rc(f"item replace entity {name} hotbar.2 with {enchant('bow', power=BOWS[kit])}")
        rc(f"item replace entity {name} inventory.0 with minecraft:arrow 32")
    return gap


if __name__ == "__main__":
    assert lp_vec(Buf(b"\x00")) == (0.0, 0.0, 0.0)

    def pack(x, y, z):      # LpVec3.write, from the byte code of 26.4.1
        m = math.ceil(max(abs(x), abs(y), abs(z)))
        q = [round((c / m * 0.5 + 0.5) * 32766) for c in (x, y, z)]
        v = (m & 3) | (4 if m > 3 else 0) | q[0] << 3 | q[1] << 18 | q[2] << 33
        return bytes((v & 255, v >> 8 & 255)) + struct.pack(">I", v >> 16 & 0xFFFFFFFF) + (varint(m >> 2) if m > 3 else b"")

    for vec in ((0.4, 0.36, -0.2), (-5.0, 3.0, 9.0)):
        assert all(abs(a - b) < 1e-3 for a, b in zip(lp_vec(Buf(pack(*vec))), vec)), vec
    me = Fighter.__new__(Fighter)
    me._send = lambda *a: None
    me.eid, me.v, me.pos, me.rot, me.floor, me.using, me.sprinting = 1, [0.0] * 3, (0.0, 62.0, 0.0), (0.0, 0.0), 62.0, False, False
    me.move = (1.0, 0.0, False, True)
    for _ in range(40):
        me._physics()
    z0 = me.pos[2]
    for _ in range(20):
        me._physics()
    assert 5.4 < me.pos[2] - z0 < 5.8, me.pos[2] - z0      # vanilla sprint: 5.6 blocks per second
    me.move, top = (0.0, 0.0, True, False), 0.0
    me._physics()
    me.move = (0.0, 0.0, False, False)
    for _ in range(14):
        me._physics()
        top = max(top, me.pos[1] - 62)
    assert 1.2 < top < 1.3 and me.on_ground, top            # vanilla jump: 1.25 blocks
    print("ok")
