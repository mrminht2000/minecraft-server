"""The item of a ransom against SIGKILL of the server and of the director: never lost, never doubled, data unchanged."""

import time

from novicelib import PICK, arena, beaten, call, db, gone, heard, picks, provoke, reset, slay
from worklib import rejoin, restart


def give_it(sim, p, npc: str, *, answer: bool = True) -> bool:
    """He has one good pickaxe, saved to disk, and gives it to this NPC."""
    reset(sim, p)
    sim.rcon(f"clear {p.name}")
    sim.rcon(f"item replace entity {p.name} inventory.3 with {PICK}")
    sim.rcon("save-all flush")
    time.sleep(2)
    mark, t = sim.log_mark(), time.time()
    if not call(sim, p, npc):
        return False
    provoke(sim, p, npc)
    end = beaten(sim, p, npc, mark)
    time.sleep(2)
    asked = any("diamond pickaxe" in m for m in heard(p, t))
    if answer:
        p.say("give")
        sim.wait(lambda: picks(sim, p)[0] == 0, 8)
        time.sleep(1)
        sim.check(f"{npc}-took-it", end == "spared" and asked and picks(sim, p)[0] == 0, {"end": end, "said": heard(p, t)[-4:]})
    return end == "spared"


def crash(sim, p, saved: bool) -> None:
    if saved:
        sim.rcon("save-all flush")
        time.sleep(2)
    restart(sim, "mc", hard=True)
    rejoin(sim, p)
    time.sleep(25)  # the director finds the server and looks through what it owes


def held() -> str:
    return db("SELECT value_json FROM kv_state WHERE key = 'pvp_ransom:simop'")


def lost_before_saved(sim, p):
    give_it(sim, p, "garrett")
    crash(sim, p, saved=False)
    sim.check("server-killed-before-saving: he still has it, once", picks(sim, p) == (1, True) and "garrett" not in held(), [picks(sim, p), held()])


def lost_after_saved(sim, p):
    give_it(sim, p, "riven")
    crash(sim, p, saved=True)
    sim.check("server-killed-after-saving: it stays away, written down", picks(sim, p)[0] == 0 and "riven" in held(), [picks(sim, p), held()])


def returned(sim, p):
    """He beats the one who has it, and the server dies before that was saved; then once more after saving."""
    reset(sim, p)
    sim.rcon("save-all flush")
    time.sleep(2)
    mark, t = sim.log_mark(), time.time()
    if not call(sim, p, "riven"):
        return
    line = slay(sim, p, "riven", mark)
    sim.wait(lambda: picks(sim, p)[0] == 1, 10)
    sim.check("beaten: it comes back as it was", picks(sim, p) == (1, True), {"line": line, "said": heard(p, t)[-4:], "tags": sim.rcon(f"tag {p.name} list")})
    crash(sim, p, saved=False)
    sim.check("server-killed-after-return, not saved: given once more", picks(sim, p) == (1, True), [picks(sim, p), held(), sim.rcon(f"tag {p.name} list")])
    crash(sim, p, saved=True)
    sim.check("server-killed-after-return, saved: still one", picks(sim, p) == (1, True), [picks(sim, p), held()])


def director_dies(sim, p):
    """SIGKILL of the director at different moments of the handover. (He has beaten a medium foe by now: none of those spares him.)"""
    for npc, delay in (("sylas", 0.0), ("garrett", 0.25), ("morrigan", 0.6)):
        if not give_it(sim, p, npc, answer=False):
            sim.check(f"director-killed-{npc}", False, "no mercy")
            continue
        p.say("give")
        time.sleep(delay)
        restart(sim, "ai-director", hard=True)
        time.sleep(20)
        n, whole = picks(sim, p)
        written = held().count(f'"{npc}"')
        sim.check(f"director-killed-{delay}s: he or the ledger has it", n + written == 1 and (whole or not n), {"has": n, "ledger": held()})
        sim.check(f"director-killed-{delay}s: the NPC left", gone(sim, npc, 40), p.deaths)


def run(sim):
    p = arena(sim)
    for part in (lost_before_saved, lost_after_saved, returned, director_dies):
        sim.case(part, p)
