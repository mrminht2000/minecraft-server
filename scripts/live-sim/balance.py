"""PvP balance: which change of the NPCs gives fair and readable fights? Candidates are imitated with attribute modifiers;
the game's own numbers stay as they are. Every suite plays a random slice of one common list of fights."""

from __future__ import annotations

import itertools
import random
import threading

import gametime as time
from duel import GEAR, TIER, Sim_uuid, change, enter, extras, run_shard
from fighter import STYLES, dress, reach
from perf import box, sh

HUMANS = ("melee", "careful", "bow")
SQUAD = {1: ("Kaelen",), 2: ("Vanguard", "Duskshot")}


def cell(name: str, kit: str, n: int, tweak: dict | None = None, npcs=None, skill: float = 0.6) -> list[tuple]:
    """n fights, spread evenly over the NPCs that may meet this armour and the three kinds of people."""
    ids = [i for i in (npcs or TIER) if npcs or TIER[i] <= GEAR.get(kit, 5) + 1]
    pairs = list(itertools.product(ids, HUMANS))
    random.Random(name + kit).shuffle(pairs)
    return [(i, kit, skill, tweak or {}, h, name) for i, h in itertools.islice(itertools.cycle(pairs), n)]


def jobs(share: float = 1.0) -> list[tuple]:
    def n(x: int) -> int:
        return max(6, round(x * share))
    out = []
    speed, damage, health = "attack_speed", "attack_damage", "max_health"
    low = ("garrett", "riven", "corvus", "thalassa", "bjorn", "zahir", "sylas", "morrigan", "malakor")      # no archers, no bosses
    high = (*low, "kaelen", "valkyr")
    for kit, ids, tweaks in (
        ("iron", low, ({}, {speed: -0.5, damage: -0.5}, {speed: -0.6, damage: -0.4})),
        ("iron+", low, ({}, {speed: -0.3, damage: -0.3}, {speed: -0.2, damage: -0.2})),
        ("netherite", high, ({}, {speed: -0.12}, {speed: -0.12, health: -0.25}, {damage: -0.2, health: -0.35})),
    ):
        for tw in tweaks:
            out += cell("try " + (" ".join(f"{k.split('_')[1]}{v}" for k, v in tw.items()) or "nothing"), kit, n(54), tw, ids)
    archers, plain = ("vexia", "kiana"), {"items": {"hotbar.1": "minecraft:bow", "hotbar.5": "minecraft:air"}}
    for kit in ("iron", "diamond"):
        out += cell("archer plain bow", kit, n(24), plain, archers)
        out += cell("archer plain bow, pause", kit, n(24), {**plain, "pause": True}, archers)
    gone = {"items": {"hotbar.5": "minecraft:air"}}
    out += cell("boss ignis no mace", "diamond", n(20), gone, ("ignis",))
    out += cell("boss ignis no mace -20%", "diamond", n(20), {**gone, damage: -0.2, health: -0.2}, ("ignis",))
    out += cell("boss kaelen one wraith -20%", "diamond", n(20), {"one_wraith": True, damage: -0.2, health: -0.2}, ("kaelen",))
    out += cell("boss kaelen no wraith", "diamond", n(20), {"no_wraith": True}, ("kaelen",))
    easy = ("zahir", "sylas", "malakor", "morrigan")
    out += cell("easy blows+30%", "diamond", n(36), {speed: 0.3, damage: 0.3}, easy)
    out += cell("easy all+30%", "diamond", n(36), {speed: 0.3, damage: 0.3, health: 0.3}, easy)
    cliff = ("riven", "garrett", "bjorn")
    out += cell("cliff netherite sword, speed-0.12 health-0.25", "dia+nsword", n(30), {speed: -0.12, health: -0.25}, cliff)
    random.Random(7).shuffle(out)
    return out


SIGNED = ("bjorn", "corvus", "thalassa", "zahir", "malakor", "sylas", "vexia", "kiana", "morrigan", "valkyr", "kaelen", "ignis", "malrec")


class Notices:
    """Any person of STYLES, who sees a strong move coming in 60 % of the cases and then steps aside."""

    def __init__(self, style: str, eyes, bot, uid, skill, rng, gaps) -> None:
        from castfights import Dodging
        from fighter import LogTail
        if Notices.log is None:
            Notices.log = LogTail(Notices.path)
            Notices.log.start()
        self.dodge = Dodging(STYLES[style](eyes, bot, uid, skill, rng, gaps), Notices.log, (bot,), rng, 0.6)

    log, path = None, None

    def __call__(self, me) -> None:
        self.dodge(me)

    def __getattr__(self, name):
        return getattr(self.__dict__["dodge"].brain, name)


def run_signed(sim, minutes: float = 14) -> None:
    """The NPCs with strong moves against people who mostly step aside; env/<suite>.env switches the moves on or off."""
    Notices.path = sim.log_path
    for style in HUMANS:
        STYLES["noticing " + style] = lambda *a, s=style: Notices(s, *a)
    run_power(sim, 1, minutes, ids=SIGNED, humans=tuple("noticing " + s for s in HUMANS), cell="signed")


HIRE = threading.Lock()         # there is one Captain Thorne


def trials(tier: int, helper: str, tweak: dict | None = None):
    """An extra lane that plays Ascension Trials: diamond and netherite, alone and with one hired companion."""
    def lane_loop(sim, rc, eyes, log, lane, stop_at, save) -> None:
        plan = itertools.cycle([(k, h, s) for s in ("careful", "melee") for k in ("diamond", "netherite") for h in ("", helper)])
        for k in range(1, 99):
            if time.real() > stop_at:
                return
            kit, who, style = next(plan)
            try:
                save(one_trial(sim, rc, eyes, log, lane, f"T{tier}{k:02d}", tier, kit, who, style, k, tweak or {}))
            except Exception as exc:  # noqa: BLE001
                save({"cell": f"trial {tier}", "npc": "trial", "kit": kit, "skill": 0.6, "end": "crash", "error": repr(exc)})
            for bot in SQUAD[tier]:
                rc(f"humanai detach {bot}")
                rc(f"player {bot} kill")
            time.sleep(4)
    return lane_loop


def one_trial(sim, rc, eyes, log, lane, name, tier, kit, who, style, seed, tweak) -> dict:
    p = enter(sim, rc, lane, name)
    out = {"cell": f"trial {tier}" + (" soft" if tweak else "") + (" +companion" if who else ""), "npc": f"trial{tier}", "kit": kit, "skill": 0.6, "style": style, "tweak": tweak, "player": name}
    here = who.capitalize()
    try:
        if who:
            with HIRE:
                rc(f"give {name} minecraft:emerald_block 32")
                p.say("!npc spawn_traders")
                sim.wait(lambda: sim.dist(eyes.pos.get("Thorne"), p.pos) < 20, 40)
                time.sleep(3)
                p.say(f"@thorne I want to hire {who}")
                time.sleep(9)
                p.say("yes")
                if not sim.wait(lambda: sim.dist(eyes.pos.get(here), p.pos) < 40, 25):
                    return {**out, "end": "no_companion", "heard": [m[:200] for m in p.heard_since(0) if "horne" in m][-4:]}
        gaps, t = dress(rc, name, kit), time.time()
        p.say(f"!trial {tier}")
        foes = SQUAD[tier]
        if not sim.wait(lambda: all(eyes.seen.get(b, 0) > t + 1 for b in foes), 45):
            return {**out, "end": "no_trial", "heard": [m[:200] for m in p.heard_since(t)][-5:]}
        time.sleep(1.5)
        ids = {b: Sim_uuid(rc, b) for b in foes}
        out["attr"], during = [change(rc, b, tweak) for b in foes], extras(rc, foes[0], tweak)
        brain = STYLES[style](eyes, foes[0], ids[foes[0]], 0.6, random.Random(seed), gaps)
        p.brain, t0, end, first = brain, time.time(), "timeout", None
        while time.time() - t0 < 240:
            time.sleep(0.15)
            during()
            alive = [b for b in foes if not log.since(t, f"KILLED {b} ")]
            if first is None and p.health < 19.9:
                first = time.time()
            if p.deaths:
                end = "npc_wins"
                break
            if not alive:
                end = "player_wins"
                break
            near = min(alive, key=lambda b: reach(p.pos, eyes.pos[b]) if b in eyes.pos else 99)
            if brain.name not in alive or (near != brain.name and brain.name in eyes.pos
                                           and reach(p.pos, eyes.pos[near]) + 3 < reach(p.pos, eyes.pos[brain.name])):
                brain.name, brain.uid = near, ids[near]
        p.brain, p.move = None, (0.0, 0.0, False, False)
        out.update(end=end, secs=round(time.time() - (first or t0), 1), hp_left=round(p.health, 1) if end == "player_wins" else 0, eaten=brain.eaten,
                   swings=brain.swings, killed=len(foes) - len([b for b in foes if not log.since(t, f"KILLED {b} ")]),
                   npc_left={b: round(eyes.hp.get(b, 0), 1) for b in foes}, companion_alive=bool(who) and eyes.seen.get(here, 0) > time.time() - 2)
        time.sleep(3)
        out["heard"] = [m[:200] for m in p.heard_since(t0) if "rial" in m or "won" in m][-4:]
        return out
    finally:
        if who:
            p.say(f"@{who} dismiss")
            time.sleep(5)
        p.leave()


def run_part(sim, part: int, parts: int, minutes: float = 28) -> None:
    run_shard(sim, "Db", jobs(2.0)[part::parts], ("overworld",) * 9 + ("the_nether", "the_end") * 2, minutes)


def run_rate(sim, rate: float, minutes: float = 14) -> None:
    """The same fights at another speed of the world: do they end alike?"""
    ids = ("bjorn", "corvus", "kiana", "zahir", "riven", "vexia")
    todo = cell(f"rate {rate}", "diamond", 240, npcs=ids)
    random.Random(sim.suite).shuffle(todo)
    run_shard(sim, "Db", todo, ("overworld",) * 6, minutes, rate=rate)


LOW = ("garrett", "sylas", "riven", "bjorn", "corvus", "thalassa", "zahir", "malakor")     # easy and medium: every kit
HIGH = ("vexia", "kiana", "morrigan", "valkyr", "kaelen", "ignis", "malrec")                # hard and boss: from diamond on


def veterans(sim) -> None:
    """Everybody has beaten every group: a recruit would be spared at two hearts, and the fight would have no winner."""
    director = box("ai-director")
    code = ("import sqlite3,os,json;c=sqlite3.connect(os.environ['AI_DB_PATH'],timeout=20);b=json.dumps(['boss','easy','hard','medium']);"
            "c.executemany('INSERT OR REPLACE INTO pvp_ranks VALUES (?,3,0,?,?,0)',[('db%03d'%k,b,'[]') for k in range(1,999)]);c.commit();print('ok')")
    done = sh(f'docker exec {director} python -c "{code}"')
    sh(f"docker restart {director}")
    time.real_sleep(20)
    sim.check("ranks", done.endswith("ok"), done[-300:])


def run_power(sim, rate: float, minutes: float = 14, ids=LOW + HIGH, humans=HUMANS, first=(), cell: str = "power", skills=(0.6,)) -> None:
    """Every NPC in the new calculation, against the kits it may meet and the three kinds of people. `first`: these are never idle."""
    plan = [(i, k, h) for i in ids for h in humans for k in (("iron", "iron+", "diamond", "dia+nsword", "netherite") if i in LOW else ("diamond", "netherite"))]
    todo = []
    for part in range(40):
        rng = random.Random(f"{sim.suite}{part}")
        todo += [(i, k, rng.choice(skills), {}, h, cell) for i, k, h in sorted(plan, key=lambda _: rng.random())]
    todo.sort(key=lambda t: t[0] not in first)
    veterans(sim)
    run_shard(sim, "Db", todo, ("overworld",) * 11 + ("the_nether", "the_end") * 2, minutes, rate=rate)


def run_trials(sim, minutes: float = 28) -> None:
    names = ",".join(f"t{t}{k:02d}" for t in SQUAD for k in range(1, 99))
    sim.check("trial II unlocked", None, sh(
        f"docker exec {box('ai-director')} python -c \"import sqlite3,os;c=sqlite3.connect(os.environ['AI_DB_PATH'],timeout=20);"
        f"[c.execute('INSERT OR IGNORE INTO ascension_records VALUES (?,1,1,0)',(n,)) for n in '{names}'.split(',')];c.commit();print('ok')\""))
    run_shard(sim, "Db", [], (), minutes, (trials(1, "sera", {"one_wraith": True, "attack_damage": -0.2, "max_health": -0.2}),
                                              trials(2, "finn", {"attack_damage": -0.35, "max_health": -0.35})))


if __name__ == "__main__":
    import collections
    j = jobs()
    print(len(j), collections.Counter(t[0] for t in j))
    print(collections.Counter((t[5], t[1]) for t in j))
