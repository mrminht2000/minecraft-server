"""Colosseum."""

from blueprintlib import build


def run(sim):
    build(sim, "colosseum", "north", size=(80, 80))
