"""Bram's catalogue: the book, a filter, one design, its price for this player, pictures from four corners, a new design."""

import re
import time

from suite_opfree import hired
from worklib import G, calm, corners, fill, ground, merchants, stand, talk


def book(sim, who):
    """What the catalogue in this player's pack says, page by page."""
    raw = sim.rcon(f"data get entity {who} SelectedItem.components")
    return raw[raw.find("pages"):]


def run(sim):
    calm(sim)
    ground(sim, -40, -40, 80, 80, 4)
    merchants(sim)
    p = sim.player("SimAnna", 0.5, G, 1.5)
    hired(sim, p, "anna")
    ready = sim.wait(lambda: len(re.findall(r"\w+", sim.rcon("humanai builder catalog SimAnna 0"))) and "n=15" in sim.rcon("humanai builder catalog SimAnna 0"), 90, 3)
    sim.check("all-designs-read", bool(ready), sim.rcon("humanai builder catalog SimAnna 0"))
    talk(sim, p, "ask", "@bram cho tôi xem các bản vẽ", "catalogue.*15 designs|catalogue already.*15", ban="cottage")
    for slot in range(9):
        if "mc1_catalog" in sim.rcon(f"data get entity SimAnna Inventory[{{Slot:{slot}b}}]"):
            p.hotbar(slot)
    time.sleep(0.5)
    stand(sim, p, 20.5, G, 20.5)
    p.use()
    time.sleep(1)
    text = book(sim, "SimAnna")
    sim.check("opens", p.books == 1, p.books)
    sim.check("list", all(w in text for w in ("Old Trading Hall", "Black Pearl Ship", "Cottage", "/catalog open old_trading_hall")), text[:900])
    sim.check("signed", "Bram" in sim.rcon("data get entity SimAnna SelectedItem") and "written_book" in sim.rcon("data get entity SimAnna SelectedItem.id"))

    p.command("catalog open old_trading_hall")
    time.sleep(1)
    text = book(sim, "SimAnna")
    sim.check("design", p.books == 2 and all(w in text for w in ("53 x 20, 23 high", "blocks", "Apprentice", "Grandmaster", "Materials", "/catalog pictures old_trading_hall")), text[:1500])
    p.command("catalog open colosseum")
    time.sleep(1)
    big = book(sim, "SimAnna")
    sim.check("buttons-before-the-numbers", 0 < big.find("[Show pictures]") < big.find("[All designs]") < big.find(" high") < big.find("Apprentice"), big[:900])
    p.command("catalog open old_trading_hall")
    time.sleep(1)
    fees = [int(n) for n in re.findall(r"(\d+) Emeralds", text)]
    sim.check("three-prices", len(fees) == 3 and fees == sorted(fees), fees)

    # Bram says the price of the book (Journeyman), and a click is enough to ask
    t = time.time()
    p.command("catalog price old_trading_hall")
    sim.wait(lambda: any("Emeralds, about" in m for m in p.heard_since(t)), 20, 0.5)
    said = " ".join(p.heard_since(t))
    m = re.search(r"for (\d+) Emeralds", said)
    sim.check("one-price", bool(m) and abs(int(m[1]) - fees[1]) <= max(1, fees[1] // 8), [fees, said[:400]])  # what stands there already is not charged
    talk(sim, p, "no", "@bram no")

    before = dict(p.seen)
    p.look_at(20.5, G + 1.6, 30.5)
    time.sleep(0.5)
    p.command("catalog pictures old_trading_hall")
    time.sleep(1.5)
    new = {k: v for k, v in p.seen.items() if k not in before}
    sim.check("four-pictures", len(p.maps) == 4 and len({c for _, c in p.maps}) == 4 and all(len(c) == 16384 and len(set(c)) > 12 for _, c in p.maps),
              [(i, len(c), len(set(c))) for i, c in p.maps])
    sim.check("four-frames", len(new) == 4 and len(set(new.values())) == 1, new)
    sim.check("nothing-in-the-world", sim.count("@e[type=item_frame]") == 0)
    (sim.out / "pictures.bin").write_bytes(b"".join(c for _, c in p.maps))
    # and of every other design, not only of this one
    poor, every = {}, b""
    names = sorted(set(re.findall(r"[a-z0-9_]+", " ".join(re.findall(r"(?:builtin|custom)=(\S*)", sim.rcon("humanai builder list"))))))
    for name in names:
        n = len(p.maps)
        p.command(f"catalog pictures {name}")
        sim.wait(lambda: len(p.maps) >= n + 4, 5, 0.25)
        got = [c for _, c in p.maps[n:]]
        drawn = [round(100 * sum(b != 0 for b in c) / len(c)) for c in got]
        every += name.encode().ljust(64) + b"".join(got).ljust(4 * 16384, b"\0")
        print("PICTURES", name, drawn, [len(set(c)) for c in got], flush=True)
        if len(got) != 4 or min(drawn, default=0) < 10:
            poor[name] = drawn
        time.sleep(0.5)
    (sim.out / "pictures-all.bin").write_bytes(every)
    sim.check("every-design-has-pictures", len(names) >= 15 and not poor, [len(names), poor])
    new = {k: v for k, v in p.seen.items() if k not in before and k not in p.gone}
    with sim.fast(4):
        time.sleep(18)
    sim.check("gone-after-a-minute", set(new) <= set(p.gone), [sorted(new), p.gone[-6:]])

    # words behind it are a filter; a design made today is in yesterday's book
    talk(sim, p, "filter", "@bram catalog house", "turned my catalogue to 'house'")
    p.use()
    time.sleep(1)
    text = book(sim, "SimAnna")
    sim.check("filtered", "Mega House" in text and "Watchtower" not in text, text[:600])
    talk(sim, p, "no-such", "@bram catalog spaceship", "no .spaceship. among them")
    fill(sim, 40, G, 40, 43, G + 2, 43, "bricks")
    corners(sim, p, (40, G - 1, 40), (43, G + 2, 43))
    got = sim.rcon("humanai builder save SimAnna brick_shed")
    sim.check("saved", "SAVED" in got, [got, sim.rcon("humanai worker sel SimAnna")])
    talk(sim, p, "all-again", "@bram catalog", "catalogue already")
    for slot in range(9):
        if "mc1_catalog" in sim.rcon(f"data get entity SimAnna Inventory[{{Slot:{slot}b}}]"):
            p.hotbar(slot)
    p.use()
    sim.check("new-one-is-in", bool(sim.wait(lambda: (p.use(), time.sleep(1.5), "Brick Shed" in book(sim, "SimAnna"))[-1], 25, 1)), book(sim, "SimAnna")[:400])

    # what somebody types himself
    n = p.books
    for bad in ("catalog open ../../secret", "catalog open nothing_here", "catalog pictures nothing_here", "catalog price nothing_here"):
        p.command(bad)
        time.sleep(0.5)
    sim.check("odd-clicks-do-no-harm", p.books - n <= 1 and not sim.log_lines("CATALOG_PRICE SimAnna nothing"), p.books - n)
    p.hotbar(8)
    time.sleep(0.5)
    p.command("catalog open cottage")
    time.sleep(1)
    sim.check("needs-the-book-in-hand", any("Hold Bram's catalogue" in m for _, m in p.heard), [m for _, m in p.heard][-3:])
    sim.check("no-errors", not sim.log_lines("Catalogue not complete"), sim.log_lines("Catalogue not complete")[:3])
