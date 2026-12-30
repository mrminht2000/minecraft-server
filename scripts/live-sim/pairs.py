"""Two people against one outlaw: is company an easy win? Both wear the same kit; the fight ends when the NPC or both have fallen."""

import json
import random

import gametime as time
from balance import HUMANS, veterans
from duel import NETHER, Lane, Sim_uuid, call_npc, enter, prepare, rcon
from fighter import STYLES, Eyes, LogTail, dress

FOES = ("kaelen", "corvus", "vexia", "morrigan", "bjorn", "zahir", "sylas", "kiana", "thalassa")


def one(sim, rc, eyes, log, lane, n: int, npc: str, kit: str, alone: bool) -> dict:
    rng = random.Random(n)
    names = [f"Db{n:03d}"] + ([] if alone else [f"Db{n + 400:03d}"])
    people, out = [], {"npc": npc, "kit": kit, "cell": "solo" if alone else "pair"}
    try:
        for k, name in enumerate(names):
            p = enter(sim, rc, lane, name)
            style = HUMANS[(n + k) % 3]
            people.append((p, style, dress(rc, name, kit, bow=style == "bow")))
        bot = call_npc(sim, rc, eyes, people[0][0], npc, lane)
        if not bot:
            return {**out, "end": "no_spawn"}
        time.sleep(1.5)
        uid, t0 = Sim_uuid(rc, bot), time.time()
        for p, style, gaps in people:
            p.brain = STYLES[style](eyes, bot, uid, 0.6, rng, gaps)
        end = "timeout"
        while time.time() - t0 < 200:
            time.sleep(0.15)
            for p, _, _ in people:
                if p.deaths:
                    p.brain, p.move = None, (0.0, 0.0, False, False)
            if log.since(t0, f"KILLED {bot} "):
                end = "player_wins"
                break
            if all(p.deaths for p, _, _ in people):
                end = "npc_wins"
                break
        return {**out, "end": end, "secs": round(time.time() - t0, 1), "fell": sum(bool(p.deaths) for p, _, _ in people),
                "joined": len(log.since(t0, f"FIGHT_JOINED {bot} "))}
    finally:
        for p, _, _ in people:
            p.brain = None
            p.leave()
        rc(f"humanai detach {npc.capitalize()}")
        rc(f"player {npc.capitalize()} kill")
        time.sleep(4)


def run_pairs(sim, minutes: float = 14) -> None:
    import threading
    veterans(sim)
    prepare(sim)
    eyes, log = Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    stop, rows, lock, count = time.real() + minutes * 60, [], threading.Lock(), iter(range(1, 399))

    def work(k: int) -> None:
        rc, npc = rcon(), FOES[k]
        lane = Lane(k, "the_nether" if npc in NETHER else "overworld")
        lane.build(rc)
        turn = ord(sim.suite[-1]) + k
        while time.real() < stop:
            turn += 1
            with lock:
                n = next(count)
            try:
                r = one(sim, rc, eyes, log, lane, n, npc, ("diamond", "netherite")[turn // 2 % 2], bool(turn % 2))
            except Exception as exc:  # noqa: BLE001
                r = {"npc": npc, "end": "crash", "error": repr(exc)}
            with lock:
                rows.append(r)
                (sim.out / "fights.jsonl").open("a", encoding="utf-8").write(json.dumps(r) + "\n")

    threads = [threading.Thread(target=work, args=(k,), daemon=True) for k in range(len(FOES))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for cell in ("solo", "pair"):
        done = [r for r in rows if r.get("cell") == cell and r["end"] in ("player_wins", "npc_wins")]
        wins = sum(r["end"] == "player_wins" for r in done)
        sim.check(cell, None, {"n": len(done), "people_win": round(wins / max(1, len(done)), 2), "joined": sum(r["joined"] for r in done)})
    pairs = [r for r in rows if r.get("cell") == "pair" and "joined" in r]
    sim.check("the-second-one-counts", bool(pairs) and sum(r["joined"] == 1 for r in pairs) >= 0.7 * len(pairs), len(pairs))
