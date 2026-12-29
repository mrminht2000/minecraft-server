"""Simple House."""

from blueprintlib import build


def run(sim):
    build(sim, "simple_house", "north", size=(50, 50), hill=True)
