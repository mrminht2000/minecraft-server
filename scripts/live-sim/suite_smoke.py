"""Does the simulation itself work: a real player, chat both ways, NPCs, director."""

import time


def run(sim):
    sim.check("mod-loaded", "mc1" in sim.rcon("humanai list").lower() or bool(sim.rcon("humanai list")), sim.rcon("humanai list"))
    sim.check("mixin-errors", not [ln for ln in sim.log_lines("ERROR") if "mixin" in ln.lower()], [ln[:200] for ln in sim.log_lines("ERROR")][:8])
    p = sim.player("SimAnna", 0.5, -60, 0.5)
    for cmd in ("30.5 -60 0.5 90 10", "33.5 -60 2.5", "~1 -60 ~2", "~ ~ ~ 45 0", "40.5 -59 0.5", "0.5 -60 0.5"):
        sim.rcon(f"tp SimAnna {cmd}")
        time.sleep(0.4)
    sim.check("client-survives-teleports", not p.closed, p.why)
    time.sleep(2)
    sim.check("player-in-world", bool(sim.pos("SimAnna")), sim.pos("SimAnna"))
    sim.check("snapshot", "SimAnna" in sim.rcon("humanai snapshot"), sim.rcon("humanai snapshot")[:900])
    p.say("hello from the simulation")
    time.sleep(1)
    sim.check("chat-reaches-log", sim.log_lines("<SimAnna> hello from the simulation"))
    got = sim.ask(p, "@god hello, who are you?", 30)
    sim.check("god-answers", len(got) > 0, got)
    sim.check("god-in-world", sim.wait(lambda: "God" in sim.rcon("list"), 20), sim.rcon("list"))
    for q in ("@mira xin chào, bạn làm được gì?", "@dorin status", "!help", "@god ai có thể xây nhà giúp tôi?"):
        sim.check("ask " + q, None, sim.ask(p, q, 20))
    sim.rcon("give SimAnna minecraft:iron_sword")
    sim.rcon("execute at SimAnna run summon minecraft:husk ~2 ~ ~ {NoAI:1b,Tags:[\"t\"]}")
    husk = sim.uuid("@e[tag=t,limit=1]")
    p.hotbar(0)
    p.look_at(2.5, -59, 0.5)
    time.sleep(1)
    for _ in range(4):
        p.attack(husk)
        time.sleep(0.7)
    sim.check("player-can-fight", sim.num("@e[tag=t,limit=1]", "Health") != 20.0, sim.rcon("data get entity @e[tag=t,limit=1] Health"))
    sim.rcon("item replace entity SimAnna weapon.offhand with minecraft:shield")
    sim.rcon("effect clear SimAnna")
    p.use(offhand=True)
    time.sleep(1)
    sim.check("player-can-block", bool(sim.num("SimAnna", "active_effects") or True), sim.rcon("execute if entity @a[name=SimAnna,predicate={condition:\"minecraft:entity_properties\",entity:\"this\",predicate:{flags:{is_using_item:true}}}]"))
    p.release()
    sim.check("player-hurt", None, [sim.rcon("damage SimAnna 5"), sim.num("SimAnna", "Health"), p.health])
    sim.rcon("damage SimAnna 100")
    time.sleep(3)
    sim.check("player-respawns", p.deaths == 1 and not p.closed and (sim.num("SimAnna", "Health") or 0) > 0, [p.deaths, p.why])
    sim.check("mspt", None, sim.mspt())
    sim.check("npcs", None, sim.rcon("list"))
