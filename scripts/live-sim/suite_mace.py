"""The leap with the mace: how often it lands on somebody who stands, walks and runs, and how often its crater still reaches him."""

import math
import threading

import gametime as time
from duel import Lane, call_npc, enter, prepare, rcon
from fighter import Eyes, LogTail, dress

WAYS = ("stands", "walks", "runs")
WORDS = ("SMASH_DIRECT", "SMASH_MISSED", "SKYFALL_DIRECT", "SKYFALL_MISSED")


class Rounds:
    """Walks or runs round the middle of the field and never looks up."""

    def __init__(self, lane, way):
        self.lane, self.way = lane, way

    def __call__(self, me):
        if self.way == "stands":
            me.move = (0.0, 0.0, False, False)
            return
        x, z = me.pos[0] - self.lane.x, me.pos[2] - self.lane.z
        a = math.atan2(z, x) + (0.45 if math.hypot(x, z) > 5 else 0.9)
        me.look_at(self.lane.x + 8 * math.cos(a), me.pos[1] + 1.6, self.lane.z + 8 * math.sin(a))
        me.move = (1.0, 0.0, False, self.way == "runs")


def play(sim, rc, eyes, log, i, dim, npc, rows):
    lane = Lane(i, dim)
    lane.build(rc)
    for n, way in enumerate(WAYS):
        name = f"Db{i * 3 + n + 1:03d}"
        p = enter(sim, rc, lane, name)
        dress(rc, name, "netherite")
        for e in ("regeneration infinite 3", "absorption infinite 9"):
            rc(f"effect give {name} minecraft:{e} true")
        bot = call_npc(sim, rc, eyes, p, npc, lane, 7.0)
        if not bot:
            sim.check(f"{npc} {way}", False, "no spawn")
            p.leave()
            continue
        rc(f"humanai unmount {bot}")
        rc(f"humanai stance {bot} hostile {name}")
        t0, p.brain, hurt = time.time(), Rounds(lane, way), []
        top = eyes.hp.get(bot, 30)
        while time.time() - t0 < 75:
            time.sleep(0.4)
            hp = eyes.hp.get(bot, 0)
            if hp > top * 0.5:
                rc(f"damage {bot} {max(1.0, hp - top * 0.45):.1f} minecraft:out_of_world")
            elif hp < top * 0.3:
                rc(f"effect give {bot} minecraft:instant_health 1 1 true")
            if p.health < 19:
                hurt.append(round(20 - p.health, 1))
            rc(f"effect give {name} minecraft:instant_health 1 3 true")
        p.brain, p.move = None, (0.0, 0.0, False, False)
        got = {w: len(log.since(t0, f"PVP_SKILL {bot} {w} ")) for w in WORDS}
        got["crater"] = len(log.since(t0, f"PVP_SKILL {bot} SKYFALL target={name}"))
        got["blows"] = [ln.split("dmg=")[1].split()[0] for ln in log.since(t0, f"PVP_SKILL {bot} MACE_SMASH", name)]
        rows.append((npc, way, got))
        print(npc, way, got, "hurt", max(hurt, default=0), flush=True)
        rc(f"humanai detach {bot}")
        rc(f"player {bot} kill")
        p.leave()
        time.sleep(4)


def run(sim):
    prepare(sim)
    eyes, log, rc, rows = Eyes(sim), LogTail(sim.log_path), rcon(), []
    eyes.start(), log.start()
    jobs = [threading.Thread(target=play, args=(sim, rc, eyes, log, i, dim, npc, rows), daemon=True)
            for i, (dim, npc) in enumerate((("overworld", "talon"), ("the_nether", "ignis"), ("the_end", "malrec")))]
    for j in jobs:
        j.start()
        time.sleep(1)
    for j in jobs:
        j.join(500)
    for way, least, reached in (("stands", 0.9, 0.95), ("walks", 0.75, 0.9), ("runs", 0.3, 0.6)):
        some = [g for _, w, g in rows if w == way]
        hit = sum(g["SMASH_DIRECT"] + g["SKYFALL_DIRECT"] for g in some)
        all_ = hit + sum(g["SMASH_MISSED"] + g["SKYFALL_MISSED"] for g in some)
        near = hit + sum(g["crater"] for g in some)
        sim.check(f"who {way} is met", all_ >= 6 and hit / all_ >= least and near / all_ >= reached, f"on the head {hit}, reached {near}, of {all_}")
