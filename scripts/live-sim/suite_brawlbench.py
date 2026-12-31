"""How often do two fair players win a brawl against two outlaws? Real brawls through `!brawl`, several side by side."""

import random
import re

import gametime as time
from duel import Sim_uuid, enter, run_shard
from fighter import STYLES, dress, reach
from perf import box, sh

HUMANS = ("melee", "careful", "bow", "melee")


def one(sim, rc, eyes, lane, k: int, tag: str) -> dict:
    kit = ("diamond", "netherite")[k % 2]
    names = [f"B{tag}{k:02d}{s}" for s in "ab"]
    team = [enter(sim, rc, lane, n) for n in names]
    styles = [HUMANS[(k + i) % 4] for i in range(2)]
    out = {"npc": "brawl2", "cell": "brawl 2:2", "kit": kit, "skill": 0.6, "style": "+".join(styles), "player": names[0]}
    foes: list[str] = []
    try:
        gaps = [dress(rc, n, kit, bow=s == "bow") for n, s in zip(names, styles)]
        rc(f"execute in minecraft:{lane.dim} run tp {names[1]} {lane.x + 3.5} {lane.y} {lane.z + .5}")
        time.sleep(1.5)
        t = time.time()
        team[0].say("!brawl")
        time.sleep(2)
        team[1].say("join")
        time.sleep(2)
        team[0].say("go")
        said = lambda: next((m for m in team[0].heard_since(t) if "The brawl begins" in m), "")  # noqa: E731
        if not sim.wait(said, 60):
            return {**out, "end": "no_brawl", "heard": [m[:150] for m in team[0].heard_since(t)][-5:]}
        foes = re.findall(r"[A-Z]\w+", re.search(r"Against you: (.*?)\.", said())[1])
        out["foes"], ids, t0, end = foes, {}, time.time(), "timeout"
        while time.time() - t0 < 300:
            time.sleep(0.1)
            now = time.time()
            here = [b for b in foes if eyes.seen.get(b, 0) > now - 0.6 and b in eyes.pos]
            for b in here:
                ids[b] = ids.get(b) or Sim_uuid(rc, b)
            if any("won a brawl" in m for m in team[0].heard_since(t) + team[1].heard_since(t)):
                end = "player_wins"
                break
            if all(p.deaths for p in team):
                end = "npc_wins"
                break
            for p, style, gap, i in zip(team, styles, gaps, range(2)):
                if p.deaths:
                    p.brain, p.move = None, (0.0, 0.0, False, False)
                    continue
                near = min((b for b in here if ids.get(b)), key=lambda b: reach(p.pos, eyes.pos[b]), default=None)
                if near and p.brain is None:
                    p.brain = STYLES[style](eyes, near, ids[near], 0.6, random.Random(k * 7 + i), gap)
                elif near and p.brain.name != near and (p.brain.name not in here or reach(p.pos, eyes.pos[near]) + 3 < reach(p.pos, eyes.pos[p.brain.name])):
                    p.brain.name, p.brain.uid = near, ids[near]
        out.update(end=end, secs=round(time.time() - t0, 1), hp_left=round(sum(p.health for p in team if not p.deaths), 1), fallen=sum(bool(p.deaths) for p in team))
        return out
    finally:
        for p in team:
            p.brain = None
            p.leave()
        time.sleep(14)      # ten seconds after the last one is gone the foes go
        for b in foes:
            if eyes.seen.get(b, 0) > time.time() - 1:
                rc(f"humanai detach {b}")
                rc(f"player {b} kill")


def loop(tag: str):
    def lane_loop(sim, rc, eyes, log, lane, stop_at, save) -> None:
        for k in range(1, 99):
            if time.real() > stop_at:
                return
            try:
                save(one(sim, rc, eyes, lane, k, tag))
            except Exception as exc:  # noqa: BLE001
                save({"npc": "brawl2", "cell": "brawl 2:2", "kit": "?", "skill": 0.6, "end": "crash", "error": repr(exc)})
                time.sleep(5)
    return lane_loop


def run(sim, share: float = 0.0) -> None:
    if share:       # another strength, on this machine only
        director = box("ai-director")
        sim.check("share", sh(f'docker exec {director} python -c "import src.brawl_desk as b;open(b.__file__,\'a\').write(\'\\nBRAWL_SHARE = {share}\\n\');print(\'ok\')"').endswith("ok"), share)
        sh(f"docker restart {director}")
        time.real_sleep(20)
    run_shard(sim, "Br", [], (), 24, [loop(t) for t in "XYZ"])
