"""Mega House."""

from blueprintlib import build


def run(sim):
    build(sim, "mega_house", "north", size=(75, 75))
