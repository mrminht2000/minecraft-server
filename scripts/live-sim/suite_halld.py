"""The Old Trading Hall, facing west, on uneven ground."""

from halllib import build


def run(sim):
    build(sim, "west", hill=True)
