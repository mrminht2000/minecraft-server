"""Small talk, knowledge and orders through real chat, plus the commands only a real server can judge."""

import time

CHAT = {
    "god": ["chào ngài", "ngài là ai vậy?", "how do I get home?", "trời hôm nay thế nào", "ai bán sách phép?", "tôi buồn quá", "who can build me a house?", "cho xin decree", "mua yên ngựa ở đâu"],
    "orin": ["bạn bán gì vậy", "who is Dorin?", "thuê thợ đào bao nhiêu tiền", "kể chuyện cười đi", "có bounty ko", "tạm biệt"],
    "barnaby": ["có ai xếp kho không", "bạn quê ở đâu", "how do I earn a discount?", "cảm ơn nha"],
    "thorne": ["Sera khác Finn chỗ nào", "thuê Sera giá bn", "bạn có sợ God không"],
}
RIGHT = {"how do I get home?": "Emerald", "ai bán sách phép?": "Eldrin", "mua yên ngựa ở đâu": "Barnaby", "who can build me a house?": "Bram", "who is Dorin?": "tunnel", "có ai xếp kho không": "Mira", "thuê thợ đào bao nhiêu tiền": "Emerald", "ngài là ai vậy?": "Aetherion"}


def awake(sim, players):
    for p in players:
        sim.rcon(f"tp {p.name} ~{0.3 if int(time.time()) % 2 else -0.3} ~ ~")  # who stands still too long is AFK


def talk(sim, p, npc, lines):
    for text in lines:
        t = time.time()
        got = [m for m in sim.ask(p, f"@{npc} {text}", 15, 1.5) if f"{p.name}]" in m]
        want = RIGHT.get(text)
        sim.check(f"{npc}: {text}", bool(got) if want is None else any(want in g for g in got), [round(time.time() - t, 1), got])
        time.sleep(4.2)


def run(sim):
    sim.rcon("difficulty peaceful")
    weather = 'execute if predicate {"type":"minecraft:weather_check","raining":true}'
    sim.check("weather-predicate", sim.rcon(weather).startswith("Test "), sim.rcon(weather))
    # At the world spawn: no merchant comes below y 52, so not on a flat world. One letter per player and 20 minutes.
    guests = {npc: sim.player(name) for npc, name in (("orin", "SimAnna"), ("barnaby", "SimBen"), ("thorne", "SimCara"))}
    anna, ben = guests["orin"], guests["barnaby"]
    time.sleep(6)
    for npc, p in guests.items():
        sim.rcon(f"give {p.name} minecraft:emerald 40")
        quote = sim.ask(p, f"@god mời {npc.capitalize()} tới đây", 12)
        sim.check(f"invite {npc}", any("letter" in m.lower() for m in quote), [quote, sim.ask(p, "yes", 12)])
    talk(sim, anna, "god", CHAT["god"])
    closest = dict.fromkeys(guests, 999.0)
    end = time.time() + 420
    while time.time() < end and max(closest.values()) > 5:
        awake(sim, guests.values())
        for npc, p in guests.items():
            closest[npc] = min(closest[npc], sim.dist(sim.pos(npc.capitalize()), sim.pos(p.name)))
        time.sleep(2)
    for npc, p in guests.items():
        sim.check(f"{npc} walks up to {p.name}", closest[npc] <= 5, round(closest[npc], 1))
    for npc, p in guests.items():
        awake(sim, guests.values())
        talk(sim, p, npc, CHAT[npc])
    t = time.time()
    ben.say("SimAnna ơi đi đào không")
    time.sleep(6)
    sim.check("talk-between-players-stays-theirs", not [m for m in ben.heard_since(t) if "@SimBen" in m], ben.heard_since(t))
    sim.check("afk-player", None, sim.rcon("execute as SimAnna run afk"))
    time.sleep(2)
    for text in ("!help", "!next", "@god hello"):
        got = sim.ask(anna, text, 8, 1.5)
        sim.check(f"while AFK: {text}", bool(got), got)
    noise = [m for p in guests.values() for _, m in p.heard if "afk.enter" in m or "advancement" in m]
    sim.check("no-npc-afk-or-advancements", not [m for m in noise if "[" in m.split("(", 1)[1][:6]], noise[:6])
    sim.check("director-errors", not [ln for ln in sim.log_lines("ERROR") if "MC1" in ln], [ln[:200] for ln in sim.log_lines("ERROR")][-5:])
