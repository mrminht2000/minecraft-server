"""Old Trading Hall on uneven ground."""

from blueprintlib import build


def run(sim):
    build(sim, "old_trading_hall", "west", size=(60, 60), hill=True)
