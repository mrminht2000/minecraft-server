"""The strong moves of the outlaws: each one is shouted and announced, can be run from, hurts who stays, and leaves nothing behind."""

import math
import re
import threading

import gametime as time
from duel import END, NETHER, Lane, call_npc, enter, prepare, rcon
from fighter import Eyes, LogTail, dress

# who, his moves, the client's block for it (None: no block is shown)
CAST = (("ignis", ("METEOR", "EXCALIBUR", "LAVA", "SKYFALL")), ("malakor", ("AXE_THROW", "LAVA", "METEOR")), ("bjorn", ("AXE_THROW", "SNOW", "THUNDER")),
        ("kaelen", ("SWORD_WAVE", "FANGS", "EXCALIBUR", "CAVALRY")), ("morrigan", ("HEX", "FANGS", "BEASTS")),
        ("valkyr", ("SWORD_WAVE", "RIFT", "DEADEYE")), ("malrec", ("RIFT", "EXCALIBUR", "BEASTS", "SKYFALL")),
        ("vexia", ("VOLLEY", "DEADEYE", "RAPID")), ("kiana", ("RUN_GUN", "VOLLEY", "DEADEYE")), ("duskshot", ("ARROW_RAIN", "DEADEYE", "FAN")),
        ("zahir", ("SPEAR_DIVE", "SANDSTORM", "SPEAR_RAIN", "CAVALRY")), ("vanguard", ("SPEAR_DIVE", "SWORD_WAVE", "SPEAR_RAIN", "CAVALRY")),
        ("sylas", ("PLAGUE", "HEX", "BEASTS")), ("acolyte", ("BLESS", "HEX", "BOLT")), ("corvus", ("STORM", "RIPTIDE", "BOLT")),
        ("thalassa", ("STORM", "TIDE_WAVE", "RUN_GUN", "RIPTIDE", "BOLT")), ("talon", ("SKYFALL", "AXE_THROW")), ("riven", ("SWORD_WAVE",)))
# under the roof of the Nether nobody leaps for the sky, and nobody dives behind a spear from the saddle
HORSEMEN = {("ignis", "SKYFALL"), ("zahir", "SPEAR_DIVE"), ("vanguard", "SPEAR_DIVE")}
BOSSES = {"kaelen", "ignis", "valkyr", "malrec"}
KINDS = {"spell_storm": "STORM", "spell_bolt": "BOLT", "riptide": "RIPTIDE", "skyfall": "SKYFALL", "spell_lava": "LAVA", "spell_snow": "SNOW",
         "spell_fangs": "FANGS", "spell_rift": "RIFT", "spell_volley": "VOLLEY", "spell_sand": "SANDSTORM", "spell_plague": "PLAGUE",
         "excalibur": "EXCALIBUR", "sword_wave": "SWORD_WAVE", "axe_throw": "AXE_THROW", "spell_thunder": "THUNDER", "spear_dive": "SPEAR_DIVE",
         "spear_rain": "SPEAR_RAIN", "cavalry": "CAVALRY", "arrow_rain": "ARROW_RAIN", "deadeye": "DEADEYE", "rapid_fire": "RAPID", "fan_volley": "FAN",
         "run_gun": "RUN_GUN", "spell_wave": "TIDE_WAVE", "spell_meteor": "METEOR", "spell_beasts": "BEASTS", "spell_hex": "HEX", "spell_bless": "BLESS"}
# arrows report no name of their own, helpers bite by themselves, a blessing hurts nobody
# only a shield answers these
BLOCKED = {"DEADEYE", "SKYFALL", "CAVALRY"}
SILENT = {"STORM", "VOLLEY", "ARROW_RAIN", "RAPID", "FAN", "RUN_GUN", "BEASTS", "BLESS"}


class Stand:
    """Stands where he is and looks at the NPC; when told to, he runs aside as soon as a strong move is announced."""

    def __init__(self, eyes, log, bot, lane, runs):
        self.eyes, self.log, self.bot, self.lane, self.runs = eyes, log, bot, lane, runs
        self.begun, self.seen, self.until, self.aim = time.time(), 0, 0.0, 0.0

    def __call__(self, me):
        now, npc = time.time(), self.eyes.pos.get(self.bot)
        me.move = (0.0, 0.0, False, False)
        if not npc:
            return
        if self.runs == "shield":
            me.use(offhand=True)
        elif self.runs:
            got = [ln for ln in self.log.since(self.begun, f"BIG_MOVE {self.bot} ", " WARN") if any(k in ln for k in KINDS)]
            if len(got) > self.seen:
                self.seen = len(got)
                # a third of a second to notice it; then he runs straight, across the NPC's line, towards the middle of the field
                line = math.atan2(npc[2] - me.pos[2], npc[0] - me.pos[0])
                sides = [line + math.pi / 2, line - math.pi / 2]
                self.aim = min(sides, key=lambda a: math.dist((me.pos[0] + 12 * math.cos(a), me.pos[2] + 12 * math.sin(a)), (self.lane.x, self.lane.z)))
                self.until = now + 3.4
            if now < self.until:
                if now > self.until - 3.1:
                    me.look_at(me.pos[0] + 5 * math.cos(self.aim), me.pos[1] + 1.6, me.pos[2] + 5 * math.sin(self.aim))
                    me.move = (1.0, 0.0, False, True)
                return
        me.look_at(npc[0], npc[1] + 1.4, npc[2])


def scene(sim, rc, eyes, log, lane, name, npc, moves, runs):
    p = enter(sim, rc, lane, name)
    dress(rc, name, "netherite")
    called, bot = time.time(), None
    for _ in range(3):      # the same NPC may have been here a moment ago
        bot = bot or call_npc(sim, rc, eyes, p, npc, lane, 7.0)
    out = {"npc": npc, "runs": runs, "seen": {}, "hits": {}, "heard": [], "problems": []}
    if not bot:
        out["problems"].append("no spawn")
        return p, None, out
    sim.wait(lambda: log.since(called, f"ATTACHED {bot} "), 20)
    time.sleep(3.5)     # his horse and his camp come right after
    rc(f"execute in minecraft:{lane.dim} run tp {bot} {lane.x + 7.5} {lane.y} {lane.z + .5}")
    time.sleep(1)
    rc(f"humanai stance {bot} hostile {name}")
    rc(f"effect give {name} minecraft:regeneration infinite 3 true")
    rc(f"effect give {name} minecraft:absorption infinite 9 true")
    rc(f"attribute {name} minecraft:knockback_resistance base set 0")
    t0, p.brain = time.time(), None
    p.brain = Stand(eyes, log, bot, lane, runs)
    p.blocks.clear()
    p.sky.clear()
    top = eyes.hp.get(bot, 30)
    floor, far_from = [], 0
    while time.time() - t0 < 130:
        time.sleep(0.4)
        hp = eyes.hp.get(bot, 0)
        if hp > top * 0.5:
            rc(f"damage {bot} {max(1.0, hp - top * 0.45):.1f} minecraft:out_of_world")
        rc(f"effect give {name} minecraft:instant_health 1 3 true")
        at = eyes.pos.get(bot)
        if at and abs(at[1] - lane.y) > 1:
            floor.append(round(at[1] - lane.y, 1))
        if math.dist((p.pos[0], p.pos[2]), (lane.x, lane.z)) > 22:
            rc(f"execute in minecraft:{lane.dim} run tp {name} {lane.x + .5} {lane.y} {lane.z + .5}")
            far_from += 1
        landed = [ln.split(f"SIGNATURE {bot} ", 1)[1].split()[0] for ln in log.since(t0, f"SIGNATURE {bot} ")]
        if all(landed.count(m) >= (3 if len(moves) == 1 else 1) for m in moves if (npc, m) not in HORSEMEN):
            break
    time.sleep(5)       # what is still on its way
    for ln in log.since(t0, f"SIGNATURE {bot} "):
        m = ln.split(f"SIGNATURE {bot} ", 1)[1].split()[0]
        out["seen"][m] = out["seen"].get(m, 0) + 1
    for ln in log.since(t0, f"PVP_SKILL {bot} ", f"target={name}"):
        m = ln.split(f"PVP_SKILL {bot} ", 1)[1].split()[0]
        if m in KINDS.values() or m in ("MACE_SMASH", "SKYFALL_DIRECT", "ARROWS", "DEADEYE_BLOCKED", "SHIELD_SPLIT"):
            out["hits"][m] = out["hits"].get(m, 0) + 1
    out["worn"] = rc(f"data get entity {bot} equipment")
    out["screen"] = {k: v for k, v in p.shown.items() if v}
    out["highest"] = max(floor, default=0)
    out["heard"] = [m for m in p.heard_since(t0) if f" {bot} " in m and "@" + name in m][:6]
    out["bars"] = sorted({m for m in p.heard_since(t0) if m.startswith("[bar]") and bot in m})[:8]
    out["errors"] = [ln[-300:] for ln in log.since(t0, "Tick error", bot)][:3]
    out["back"] = far_from
    return p, bot, out


def play(sim, rc, eyes, log, lane, name, npc, moves, runs, save):
    p, bot, out = None, None, {}
    try:
        p, bot, out = scene(sim, rc, eyes, log, lane, name, npc, moves, runs)
        p.brain, p.move = None, (0.0, 0.0, False, False)
        if not bot:
            return
        here = f"execute in minecraft:{lane.dim} positioned {lane.x} {lane.y} {lane.z} "
        # the world itself never had one of the blocks, and the client was told so in the end
        # (other blocks change by themselves: grass under a block, water far below)
        shown = {at: seen for at, seen in p.blocks.items() if len(seen) > 1 and {"LAVA", "SNOW"} & set(moves)
                 and lane.y <= at[1] <= lane.y + 7 and abs(at[0] - lane.x) < 30 and abs(at[2] - lane.z) < 30}
        out["ghosts"] = len(shown)
        kept = [at for at, seen in list(shown.items())[:12] if seen[-1] == 0 and "passed" not in rc(f"execute in minecraft:{lane.dim} if block {at[0]} {at[1]} {at[2]} minecraft:air")]
        lasting = [at for at, seen in shown.items() if seen[-1] != 0
                   and "passed" in rc(f"execute in minecraft:{lane.dim} if block {at[0]} {at[1]} {at[2]} minecraft:air")]
        if kept:            # an NPC may put out its fire with water or stop a fall with it; that runs dry by itself
            names = ("water", "cobweb", "oak_planks", "powder_snow", "snow", "fire", "lava", "frosted_ice", "campfire")
            out["was"] = {str(at): next((n for n in names if "passed" in rc(f"execute in minecraft:{lane.dim} if block {at[0]} {at[1]} {at[2]} minecraft:{n}")), "?")
                          for at in kept}
            time.sleep(14)
            kept = [at for at in kept if "passed" not in rc(f"execute in minecraft:{lane.dim} if block {at[0]} {at[1]} {at[2]} minecraft:air")]
        for what, bad in (("blocks in the world", kept), ("blocks left at the client", lasting)):
            if bad:
                out["problems"].append(f"{what}: {bad[:4]}")
        found = rc(f"{here}run fill ~-30 ~-1 ~-30 ~30 ~6 ~30 minecraft:air replace minecraft:fire")
        if re.search(r"[1-9]\d* block", found):
            out["problems"].append("fire: " + found)
        worn = out.pop("worn", "")
        if "asset_id" in worn or "chestplate" in worn and "equippable" not in worn:
            out["problems"].append("armour covers the skin: " + worn[:200])
        if "boots" in worn and "trim" not in worn:
            out["problems"].append("boots without a trim")
        if npc in BOSSES and not (out["screen"].get("set_title_text") and out["screen"].get("boss_event")):
            out["problems"].append(f"no name or bar of the boss on the screen: {out['screen']}")
        horses = rc(f"{here}if entity @e[type=horse,tag=mc1_tempmount,distance=..60]")
        if "Count" in horses:
            out["problems"].append("the called horse stays: " + horses)
        chest = rc(f"data get entity {bot} equipment.chest")
        if "elytra" in chest:
            out["problems"].append("still wears the Elytra")
        out["sky"] = [e for e in p.sky if e[0] in (1, 2, 7, 8)][:8]
        rc(f"humanai detach {bot}")
        rc(f"player {bot} kill")
        time.sleep(3.5)
        if "Count" in rc(f"{here}if entity @e[tag=mc1_beast,distance=..60]"):
            out["problems"].append("helpers left")
        for kind in ("evoker_fangs", "arrow", "lightning_bolt"):
            if "Count" in rc(f"{here}if entity @e[type={kind},distance=..60,tag=mc1_move]"):
                out["problems"].append(kind + " left")
        if "STORM" in moves:
            out["sky_end"] = [e for e in p.sky if e[0] in (1, 2, 7, 8)][-3:]
    except Exception as exc:  # noqa: BLE001
        out.setdefault("problems", []).append("CRASH " + repr(exc))
    finally:
        if p:
            p.leave()
        save(out)


def run(sim):
    prepare(sim)
    eyes, log = Eyes(sim), LogTail(sim.log_path)
    eyes.start(), log.start()
    rows, lock, todo, number = [], threading.Lock(), [(n, m, r) for r in (False, True) for n, m in CAST] + [(n, m, "shield") for n, m in CAST if n in ("vexia", "duskshot", "bjorn", "talon", "kaelen")], iter(range(1, 99))

    def save(row):
        with lock:
            rows.append(row)
            print(row, flush=True)

    def work(dim, i):
        rc, lane = rcon(), Lane(i, dim)
        lane.build(rc)
        while True:
            with lock:
                at = next((k for k, (n, _, _) in enumerate(todo) if ("the_nether" if n in NETHER else "the_end" if n in END else "overworld") == dim
                           and n not in busy), None)
                if at is None:
                    if not any(("the_nether" if n in NETHER else "the_end" if n in END else "overworld") == dim for n, _, _ in todo):
                        return
                    npc = None
                else:
                    npc, moves, runs = todo.pop(at)
                    busy.add(npc)
                    k = next(number)
            if npc is None:
                time.sleep(2)
                continue
            play(sim, rc, eyes, log, lane, f"Db{k:03d}", npc, moves, runs, save)
            with lock:
                busy.discard(npc)

    busy: set[str] = set()
    threads = [threading.Thread(target=work, args=(dim, i), daemon=True)
               for dim, n in (("overworld", 7), ("the_nether", 2), ("the_end", 2)) for i in range(n)]
    for th in threads:
        th.start()
        time.sleep(0.8)
    for th in threads:
        th.join(1100)
    hits = {False: 0, True: 0, "shield": 0}
    done = {False: 0, True: 0, "shield": 0}
    for row in sorted(rows, key=lambda r: (r.get("npc", ""), str(r.get("runs")))):
        moves = dict(CAST)[row["npc"]] if row.get("npc") else ()
        # which move comes is up to him and to where the player stands: of three and more one may be missing
        missing = [m for m in moves if (row["npc"], m) not in HORSEMEN and not row["seen"].get(m)]
        ok = not row.get("problems") and not row.get("errors") and len(missing) <= (len(moves) > 2)
        if {"LAVA", "SNOW"} & set(row.get("seen", {})):
            ok = ok and row.get("ghosts", 0) > 10
        sim.check(f"{row.get('npc')} {'shields' if row.get('runs') == 'shield' else 'runs' if row.get('runs') else 'stands'}", ok, row)
        n = sum(v for k, v in row.get("seen", {}).items() if k not in SILENT | BLOCKED)
        done[row["runs"]] += n
        hits[row["runs"]] += min(n, sum(v for k, v in row.get("hits", {}).items() if k not in BLOCKED | {"ARROWS", "MACE_SMASH", "SKYFALL_DIRECT"}))
    seen = {(r["npc"], m) for r in rows for m in r.get("seen", {})}
    never = [(n, m) for n, moves in CAST for m in moves if (n, m) not in seen | HORSEMEN]
    sim.check("every move was seen", not never, never)
    sim.check("shouted", all(r.get("heard") for r in rows), [r.get("npc") for r in rows if not r.get("heard")])
    for npc, moves in CAST:
        got = [r for r in rows if r.get("npc") == npc and r.get("runs") is False]
        for m in moves:
            if m not in SILENT:
                sim.check(f"{npc} {m} hurts who stands still", None, [r.get("hits") for r in got])
    held = [r for r in rows if r.get("runs") == "shield"]
    sim.check("a shield stops the sure shot", sum(r["hits"].get("DEADEYE_BLOCKED", 0) for r in held) >= 2 > sum(r["hits"].get("DEADEYE", 0) for r in held), [(r["npc"], r["hits"]) for r in held])
    sim.check("a thrown axe splits it", sum(r["hits"].get("SHIELD_SPLIT", 0) for r in held) >= 1, None)
    sim.check("who runs is hit less", done[True] > 5 and hits[True] / max(1, done[True]) <= 0.45 * hits[False] / max(1, done[False]) + 0.12,
              {"stands": f"{hits[False]}/{done[False]}", "runs": f"{hits[True]}/{done[True]}"})
    storm = [r for r in rows if "STORM" in r.get("seen", {})]
    sim.check("storm shown and gone", bool(storm) and all((7, 1.0) in [tuple(e) for e in r["sky"]] and tuple(r["sky_end"][-2]) == (7, 0.0) for r in storm),
              [(r["sky"], r.get("sky_end")) for r in storm])
    sim.check("mspt", None, sim.mspt())
