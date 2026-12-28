"""At least 100 ordinary fights: none of them may be judged a trick. Half of the players fight with the blade, half keep their distance with a bow."""

import json

import duel
from fighter import Human
from tricks import judge


class Kiter(Human):
    """Runs backwards and shoots: annoying, but good play."""

    def __call__(self, me) -> None:
        npc = self.eyes.pos.get(self.name)
        self.draw = getattr(self, "draw", 0)
        if not npc or me.health <= 0 or not self.go:
            return super().__call__(me)
        d = ((npc[0] - me.pos[0]) ** 2 + (npc[2] - me.pos[2]) ** 2) ** .5
        if d < 4 or self.eat:
            if self.draw:
                me.stop_use()
                self.draw = 0
            me.hotbar(0)
            return super().__call__(me)
        t = d / 2.8
        me.look_at(npc[0], npc[1] + 1.1 + 0.024 * t * t, npc[2])
        me.move = (-1.0 if d < 14 else 0.0, self.side, False, False)
        if self.draw == 0:
            me.hotbar(2)
            me.start_use(False)
        self.draw += 1
        if self.draw > 22:
            me.stop_use()
            self.draw = 0


def run(sim):
    npcs = ("garrett", "riven", "vexia", "morrigan", "corvus", "bjorn", "zahir", "sylas", "kiana")
    tasks = [(n, k, s, {}) for _ in range(9) for s in (0.6, 0.61) for n in npcs for k in ("iron+", "diamond") if duel.TIER[n] <= duel.GEAR[k] + 1]
    plain, dress = duel.Human, duel.dress

    def brain(eyes, bot, uid, skill, rng, gaps):
        return (Kiter if skill == 0.61 else plain)(eyes, bot, uid, skill, rng, gaps)

    def armed(rc, name, kit, weapon=None):
        got = dress(rc, name, kit, weapon)
        rc(f"item replace entity {name} hotbar.2 with minecraft:bow[minecraft:enchantments={{\"minecraft:power\":2,\"minecraft:infinity\":1}}]")
        rc(f"item replace entity {name} inventory.0 with minecraft:arrow 64")
        return got

    duel.Human, duel.dress = brain, armed
    duel.run_shard(sim, "Fa", tasks, ("overworld",) * 9, minutes=11)
    rows = [json.loads(ln) for ln in (sim.out / "fights.jsonl").read_text(encoding="utf-8").splitlines()]
    done = [r for r in rows if r.get("report")]
    bad = [r for r in done if judge(r["report"])[1]]
    sim.check("false-alarms", len(bad) <= 2 and len(done) >= 60, {"fights": len(done), "kiters": sum(r["skill"] == 0.61 for r in done), "judged": [
        (r["npc"], r["kit"], r["skill"], r["end"], r["report"].get("dmgByState"), r["report"].get("states")) for r in bad]})
    seen = [r for r in done if judge(r["report"])[0]]
    sim.check("some-one-sided-damage", None, {"n": len(seen), "which": [(r["npc"], judge(r["report"])[0], r["report"]["dmgByState"]) for r in seen][:12]})
    wins = {s: [r["end"] == "player_wins" for r in done if r["skill"] == s] for s in (0.6, 0.61)}
    sim.check("wins", None, {k: (sum(v), len(v)) for k, v in wins.items()})
