"""The Old Trading Hall, facing south, on uneven ground."""

from halllib import build


def run(sim):
    build(sim, "south", hill=True)
