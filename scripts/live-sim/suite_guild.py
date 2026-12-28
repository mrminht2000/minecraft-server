"""Merchants, trades in chat and in the window, tasks, reputation, letters, settling, spar, help, what next, small talk."""

import re
import time

from worklib import G, bag, calm, coins, ground, lines, merchants, stand, talk

MERCHANTS = ("barnaby", "orin", "lyra", "aldric", "cedric", "eldrin", "thorne", "freya", "valen")


def run(sim):
    calm(sim)
    ground(sim, -90, -90, 90, 90, 2)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    op = merchants(sim)
    talk(sim, p, "help", "!guide", "@god")
    talk(sim, p, "help-word", "!help")
    talk(sim, p, "next-new", "!next", r"\w")
    talk(sim, p, "aldric-next", "@aldric giờ nên làm gì", r"\w")
    talk(sim, p, "rep", "!rep", "Guild: ")
    talk(sim, p, "quests-none", "!quests", r"\w")
    for m in MERCHANTS:
        talk(sim, p, f"hello-{m}", f"@{m} hello, who are you?", r"\w")
        talk(sim, p, f"sell-{m}", f"@{m} bạn bán gì vậy?", r"\w")
        talk(sim, p, f"chat-{m}", f"@{m} how is your day going?", r"\w")
    # Chat trade
    talk(sim, p, "saddle-ask", "@barnaby mua yên bao nhiêu?", "6")
    talk(sim, p, "saddle-no-money", "@barnaby yes", r"\w")
    sim.rcon("give SimAnna emerald 64")
    m0 = coins(bag(sim, "SimAnna"))
    talk(sim, p, "saddle-ask2", "@barnaby how much is a saddle?", "6")
    talk(sim, p, "saddle-yes", "yes", r"\w")
    b = bag(sim, "SimAnna")
    sim.check("saddle-bought-once", b["saddle"] == 1 and m0 - coins(b) == 6, [dict(b), m0])
    talk(sim, p, "no-buy", "@barnaby không mua đâu", r"\w")
    # Window trade
    uid = sim.uuid("Barnaby")
    pos = sim.pos("Barnaby")
    stand(sim, p, pos[0], G, pos[2] - 1.5)
    p.interact(uid)
    time.sleep(1.2)
    win = p.screen
    p.trade(4)
    time.sleep(1)
    b2 = bag(sim, "SimAnna")
    sim.check("window-trade", bool(win) and b2["moss_block"] % 8 == 0 and b2["moss_block"] > 0, {"window": win, "bag": dict(b2), "paid": coins(b) - coins(b2), "why": p.why})
    p.close_window()
    stand(sim, p, 0.5, G, 1.5)
    # Task: take, look, bring, reward; second one dropped
    got = talk(sim, p, "task", "@cedric do you have a task for me?", "Deliver|bring|task")
    talk(sim, p, "task-yes", "@cedric yes", r"\w")
    talk(sim, p, "quests", "!quests", "Cedric")
    joined = " ".join(lines(p, time.time() - 40))
    m = re.search(r"[Dd]eliver (\d+) ([A-Z][A-Za-z ]+?) to", joined)
    if m:
        item = {"Cobblestone": "cobblestone", "Clay Balls": "clay_ball", "Raw Copper": "raw_copper"}.get(m[2].strip(), "cobblestone")
        talk(sim, p, "task-too-early", "@cedric here it is, task done", r"\w")
        sim.rcon(f"give SimAnna {item} {m[1]}")
        m1 = coins(bag(sim, "SimAnna"))
        talk(sim, p, "task-done", "@cedric xong nhiệm vụ rồi", r"\w")
        sim.check("task-reward", coins(bag(sim, "SimAnna")) > m1 and bag(sim, "SimAnna")[item] == 0, {"reward": coins(bag(sim, "SimAnna")) - m1, "item": item, "left": bag(sim, "SimAnna")[item]})
    else:
        sim.check("task-found", False, joined[-400:])
    talk(sim, p, "task-freya", "@freya any work for me?", r"\w")
    talk(sim, p, "how-to-do", "@freya how do I do your task?", r"\w")
    talk(sim, p, "drop", "!quests drop freya", r"\w")
    talk(sim, p, "drop-yes", "yes", r"\w")
    talk(sim, p, "rep-after", "!rep", "Guild: ")
    talk(sim, p, "bond", "!bond cedric", "Cedric")
    talk(sim, p, "next-later", "!next", r"\w")
    # Settle, letters
    talk(sim, p, "settle-low", "@freya ở lại đây luôn đi", r"\w")
    talk(sim, p, "letter-here", "invite Cedric", "already")
    # A letter needs an absent merchant
    pos = sim.pos("Eldrin")
    sim.rcon("player Eldrin kill")
    time.sleep(35)
    talk(sim, p, "absent", "@eldrin hello", r"\w")
    talk(sim, p, "letter", "mời Eldrin tới", r"\w")
    talk(sim, p, "letter-no", "no", r"\w")
    # God and small talk
    for i, q in enumerate(("@god what does recall cost?", "@god where is Barnaby?", "@god tìm làng gần nhất", "@valen thử thách là gì?",
                           "@orin tôi buồn quá", "@aldric tell me a story", "@lyra bạn nghĩ gì về Orin?", "@freya what do you know about Tomas?",
                           "@thorne which companion is best against skeletons?", "@cedric how does the Bell work?")):
        talk(sim, p, f"q{i}", q, r"\w", wait=20)
    # Practice duel
    stand(sim, p, 0.5, G, 50.5)
    sim.rcon("item replace entity SimAnna weapon.mainhand with iron_sword")
    talk(sim, p, "spar-list", "!spar", "Garrett")
    inv = bag(sim, "SimAnna")
    t = time.time()
    first, second = [n for n in ("Garrett", "Bjorn", "Vexia", "Zahir") if n not in sim.rcon("list")][:2]  # some roam by themselves
    p.say(f"!spar {first.lower()} 1")
    sim.wait(lambda: sim.pos(first), 15)
    while time.time() - t < 150 and not any("Down you go" in m or "Well fought" in m or "even" in m for m in lines(p, t)):
        time.sleep(1)
    time.sleep(3)
    sim.check("spar-lost", p.deaths == 0 and any("Down you go" in m for m in lines(p, t)), {"sec": round(time.time() - t), "said": lines(p, t), "hp": sim.num("SimAnna", "Health")})
    sim.check("spar-keeps-things", bag(sim, "SimAnna") == inv, [dict(inv), dict(bag(sim, "SimAnna"))])
    sim.check("spar-gone", first not in sim.rcon("list"), sim.rcon("list"))
    talk(sim, p, "spar-too-soon", f"!spar {first.lower()} 1", "breath")
    time.sleep(62)
    stand(sim, p, 0.5, G, 50.5)
    t = time.time()
    p.say(f"!spar {second.lower()} 2")
    sim.wait(lambda: any("Come at me" in m for m in lines(p, t)), 15, 0.1)  # he is quick: at once, before he wins
    p.say("enough")
    time.sleep(5)
    sim.check("spar-stop", any("even" in m for m in lines(p, t)) and second not in sim.rcon("list"), [lines(p, t), sim.rcon("list")])
    talk(sim, p, "llm", "!llm")
    talk(sim, p, "safe", "!safe", "Bell")
    talk(sim, p, "quiet", "!quiet", r"\w")
    talk(sim, p, "loud", "!im lặng", r"\w")
    sim.check("mspt", None, [sim.mspt(), sim.rcon("list")])
