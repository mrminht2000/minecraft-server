"""How often does a fair player win an Ascension Trial alone? Real trials through `!trial`, at the normal speed of the world.
Each lane plays one kind of trial over and over; all share one server, but no NPC appears in two lanes."""

import random
import re

import gametime as time
from duel import Sim_uuid, enter, run_shard
from fighter import STYLES, dress, reach
from perf import box, sh

FOES = {1: ("Kaelen",), 2: ("Vanguard", "Duskshot"), 3: ("Vanguard", "Duskshot", "Acolyte"), 4: ("Ignis", "Valkyr"),
        5: ("Vanguard", "Acolyte", "Malrec")}
KIT = {1: "diamond", 2: "diamond", 3: "diamond", 4: "netherite", 5: "netherite"}
HUMANS = ("melee", "careful", "bow")


def name_of(suite: str, tier: int, k: int) -> str:
    return f"T{suite[-1].upper()}{tier}{k:02d}"


class Minions:
    """Wraiths and blazes get a name of their own, so that the player sees and strikes them like the rest."""

    def __init__(self, rc, prefix: str) -> None:
        self.rc, self.prefix, self.n, self.ids, self.at = rc, prefix, 0, {}, 0.0

    def look(self) -> None:
        if time.time() < self.at:
            return
        self.at = time.time() + 1.0
        while "Count:" in self.rc("execute if entity @e[tag=mc1_minion,tag=!cal]"):
            self.n += 1
            m = f"M{self.prefix}{self.n}"
            self.rc(f"execute as @e[tag=mc1_minion,tag=!cal,limit=1] run tag @s add {m}")
            self.rc(f'execute as @e[tag={m}] run data modify entity @s CustomName set value "{m}"')
            self.rc(f"tag @e[tag={m}] add cal")
            uid = Sim_uuid(self.rc, f"@e[tag={m},limit=1]")
            if uid:
                self.ids[m] = uid
            if self.n > 40:
                return


WAY = {"waves": "in waves", "duel": "one on one", "together": "all at once"}


def one(sim, rc, eyes, log, lane, name, tier, style, seed, way="waves", shares=None) -> dict:
    kit = KIT[tier]
    p = enter(sim, rc, lane, name)
    out = {"npc": f"trial{tier}", "cell": f"trial {tier} {way}", "kit": kit, "way": way, "shares": shares or {}, "skill": 0.6, "style": style, "player": name}
    try:
        gaps, t = dress(rc, name, kit, bow=style == "bow"), time.time()
        time.sleep(1.0)
        p.say(f"!trial {tier} {WAY[way]}")
        ids, brain, end, t0, first = {}, None, "timeout", None, None
        minions, low, waves = Minions(rc, f"{tier}x{seed}x"), {}, []
        while time.time() - t < 420:
            time.sleep(0.1)
            now = time.time()
            here = [b for b in FOES[tier] if eyes.seen.get(b, 0) > max(t, now - 0.6) and b in eyes.pos]
            for b in here:
                if b not in ids:
                    time.sleep(1.0)
                    ids[b] = Sim_uuid(rc, b)
                    waves.append((b, round(time.time() - t, 1), round(eyes.hp.get(b, 0), 1)))
                low[b] = round(eyes.hp.get(b, 0), 1)
            if p.deaths:
                end = "npc_wins"
                break
            if any("conquered the Ascension Trial" in m for m in p.heard_since(t)):
                end = "player_wins"
                break
            if t0 and any("waits at wave" in m for m in p.heard_since(t)):
                end = "npc_wins" if any(f"{name} fell" in m for m in p.heard_since(t)) else "left"
                break
            if not here and t0 is None and now - t > 45:
                return {**out, "end": "no_trial", "heard": [m[:200] for m in p.heard_since(t)][-5:]}
            if tier in (1, 4, 5):
                minions.look()
            here = [b for b in here if ids.get(b)]
            if not here:
                continue
            t0 = t0 or now
            first = first or (now if p.health < 19.9 else None)
            pets = [m for m in minions.ids if eyes.seen.get(m, 0) > now - 0.6 and m in eyes.pos and reach(p.pos, eyes.pos[m]) < 3.2]
            gap = lambda b: reach(p.pos, eyes.pos[b]) if b in eyes.pos else 99.0  # noqa: E731
            near = min(pets or here, key=gap)
            if brain is None:
                brain = p.brain = STYLES[style](eyes, near, ids[near], 0.6, random.Random(seed), gaps)
            elif brain.name != near and (brain.name not in here or (near in pets and gap(brain.name) > 3.2) or gap(near) + 3 < gap(brain.name)):
                brain.name, brain.uid = near, minions.ids.get(near) or ids[near]
        p.brain, p.move = None, (0.0, 0.0, False, False)
        lines = log.since(t, "BIG_MOVE")
        out.update(end=end, secs=round(time.time() - (first or t0 or t), 1), hp_left=round(p.health, 1) if end == "player_wins" else 0,
                   eaten=brain.eaten if brain else 0, swings=brain.swings if brain else 0, waves=waves, npc_left=low,
                   down=[b for b in FOES[tier] if log.since(t, f"KILLED {b} ")], minions=minions.n, brain_error=p.brain_error,
                   moves={k: sum(k in ln for ln in lines) for k in ("LAND", "CANCEL")})
        time.sleep(2.5)
        out["heard"] = [m[:200] for m in p.heard_since(t) if re.search(r"rial|Wave|joins", m)][-6:]
        return out
    finally:
        p.leave()
        time.sleep(6)       # the foes go
        for b in FOES[tier]:
            if eyes.seen.get(b, 0) > time.time() - 1:
                out["left_over"] = b
                rc(f"humanai detach {b}")
                rc(f"player {b} kill")


def loop(tier: int, shift: int, way: str = "waves", shares: dict | None = None):
    def lane_loop(sim, rc, eyes, log, lane, stop_at, save) -> None:
        eyes.mobs = True
        for k in range(1, 99):
            if time.real() > stop_at:
                return
            try:
                save(one(sim, rc, eyes, log, lane, name_of(sim.suite, tier, k), tier, HUMANS[(k + shift) % 3], k * 7 + ord(sim.suite[-1]), way, shares))
            except Exception as exc:  # noqa: BLE001
                save({"npc": f"trial{tier}", "cell": f"trial {tier}", "kit": KIT[tier], "skill": 0.6, "end": "crash", "error": repr(exc)})
                time.sleep(5)
    return lane_loop


def run_trials(sim, tiers: tuple[int, ...], minutes: float = 14, way: str = "waves", shares: dict | None = None) -> None:
    """`shares` ({"duskshot": 0.6}) tries another strength on this machine only: several side by side show where the target lies."""
    rows = ",".join(f"{name_of(sim.suite, t, k)}:{t - 1}".lower() for t in tiers for k in range(1, 99))
    sim.check("unlocked", None, sh(
        f"docker exec {box('ai-director')} python -c \"import sqlite3,os;c=sqlite3.connect(os.environ['AI_DB_PATH'],timeout=20);"
        f"[c.execute('INSERT OR IGNORE INTO ascension_records VALUES (?,?,1,0)',(r.split(':')[0],int(r.split(':')[1]))) for r in '{rows}'.split(',')];c.commit();print('ok')\""))
    if shares:
        director, table = box("ai-director"), "DUEL_SHARE" if way == "duel" else "TRIAL_SHARE"
        code = (f"import src.trial_desk as t;open(t.__file__,'a').write('\\nfor _t in {tiers}:\\n    "
                f"{table}[_t] = {{**{table}[_t], **dict({', '.join(f'{k}={v}' for k, v in shares.items())})}}\\n');print('ok')")
        done = sh(f'docker exec {director} python -c "{code}"')
        sh(f"docker restart {director}")
        time.real_sleep(20)
        shown = sh(f'docker exec {director} python -c "import src.trial_desk as t;print({{k: t.{table}[k] for k in {tiers}}})"')
        sim.check("shares", done.endswith("ok"), {"wanted": shares, "got": shown[-200:]})
    run_shard(sim, "Tr", [], (), minutes, [loop(t, ord(sim.suite[-1]), way, shares) for t in tiers])
