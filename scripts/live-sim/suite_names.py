"""Every NPC has its intended name and one body, leaves nothing behind, and !spawntoggle works with contracts running."""

import re
import time

from worklib import G, bag, beside, calm, chest, coins, contract, ground, kv, look_at_chest, merchants, put, stand, talk


def personas(sim, file):
    text = open(f"ai-director/personas/{file}", encoding="utf-8").read()
    out = []
    for block in re.split(r"\n(?:  )?- id: ", text)[1:]:
        nid = block.split()[0].strip('"')
        name = re.search(r'mc_name: "?([^"\n#]+)"?', block)
        dim = re.search(r"dimension: (\S+)", block)
        out.append((nid, (name[1].strip() if name else nid.capitalize()), dim[1] if dim else "minecraft:overworld"))
    return out


def online(sim):
    return [n.split("] ")[-1].split(" ")[-1].strip() for n in sim.rcon("list").split(":", 1)[-1].split(",") if n.strip()]


def leftovers(sim):
    return {k: sim.count(f"@e[tag={k}]") for k in ("mc1_npc", "mc1_role", "mc1_bubble", "mc1_mount")} | {
        "text_display": sim.count("@e[type=text_display]"), "villager": sim.count("@e[type=villager]"), "horse": sim.count("@e[type=horse]"),
        "armor_stand": sim.count("@e[type=armor_stand]")}


def run(sim):
    calm(sim)
    ground(sim, -110, -110, 110, 110, 2)
    p = sim.player("SimAnna", 0.5, G, 0.5)
    sim.check("join", None, sim.rcon("list"))
    op = merchants(sim)
    names = online(sim)
    for nid, name, dim in personas(sim, "special_roles.yaml"):
        if dim == "minecraft:overworld":
            sim.check(f"name-{nid}", names.count(name) == 1, [name, names.count(name)])
    sim.check("tab-merchants", None, sim.rcon("list"))
    stand(sim, p, 0.5, G, 1.5)
    talk(sim, p, "god", "@god hello", "SimAnna")
    sim.check("name-god", online(sim).count("Aetherion") == 1, sim.rcon("list"))

    # Hire everybody once, with money in one chest
    pay = (12, G, 12)
    sim.rcon(f"setblock {pay[0]} {pay[1]} {pay[2]} chest")
    put(sim, pay, ("emerald", 60))
    for merchant, name in (("orin", "Dorin"), ("cedric", "Bram"), ("aldric", "Kestrel")):
        beside(sim, p, merchant.capitalize())
        talk(sim, p, f"hire-{name}", f"@{merchant} hire {name}", r"service|way to you|chest")
        look_at_chest(sim, p, pay)
        if name != "Kestrel":
            talk(sim, p, f"chest-{name}", f"@{name.lower()} this one", r"pay from the chest")
    beside(sim, p, "Thorne")
    talk(sim, p, "hire-sera", "@thorne hire Sera", "Emerald|Sera")
    sim.rcon("give SimAnna emerald 64")
    talk(sim, p, "hire-sera-paid", "@thorne hire Sera")
    time.sleep(6)
    names = online(sim)
    for nid in ("Dorin", "Bram", "Kestrel", "Sera"):
        sim.check(f"name-{nid}", names.count(nid) == 1, sim.rcon("list"))
    sim.check("money-before-toggle", None, [coins(bag(sim, "SimAnna")), coins(chest(sim, *pay)), contract(sim, "dorin-simanna"), contract(sim, "bram-simanna")])
    before = coins(bag(sim, "SimAnna")) + coins(chest(sim, *pay))
    sim.check("left-before", None, leftovers(sim))

    t = time.time()
    op.say("!spawntoggle on")
    sim.wait(lambda: len(online(sim)) == 2, 60, 1)
    sim.check("toggle-on-all-gone", len(online(sim)) == 2, [sim.rcon("list"), round(time.time() - t, 1)])
    time.sleep(15)
    left = leftovers(sim)  # the flat world has villages of its own
    sim.check("toggle-on-leftovers", not any(v for k, v in left.items() if k != "villager"), left)
    talk(sim, op, "toggle-status", "!spawntoggle status")
    talk(sim, p, "toggle-talk", "@dorin hello")
    after = coins(bag(sim, "SimAnna")) + coins(chest(sim, *pay))
    sim.check("toggle-on-refund", None, {"before": before, "after": after, "read": p.heard_since(t)})
    op.say("!spawntoggle off")
    time.sleep(20)
    talk(sim, op, "toggle-status2", "!spawntoggle status")
    stand(sim, p, 0.5, G, 1.5)
    talk(sim, p, "god-again", "@god hello again", "SimAnna")
    talk(sim, p, "dorin-after-toggle", "@dorin status")
    sim.check("after-off", None, sim.rcon("list"))

    # Road NPCs one after another
    for nid, name, dim in personas(sim, "roaming_npcs.yaml"):
        if dim != "minecraft:overworld" or nid == "bram":
            continue
        stand(sim, op, 0.5, G, 60.5)
        op.say(f"!npc spawn_roaming {nid}")
        sim.wait(lambda: name in online(sim), 20, 0.7)
        got = online(sim)
        sim.check(f"name-{nid}", got.count(name) == 1, [name, sim.rcon("list") if name not in got else "ok", op.heard_since(time.time() - 20)[-3:]])
        time.sleep(1)
        sim.rcon(f"player {name} kill")
        time.sleep(3)
    left = leftovers(sim)
    guests = sum(n in online(sim) for n in ("Barnaby", "Orin", "Lyra", "Aldric", "Cedric", "Eldrin", "Thorne", "Freya", "Valen"))
    sim.check("roaming-leftovers", left["mc1_role"] == guests and not (left["mc1_mount"] or left["horse"] or left["mc1_bubble"]), [left, guests])
    sim.check("bots-at-end", None, [sim.rcon("list"), sim.rcon("humanai list"), kv(sim.rcon("humanai worker status"))])
