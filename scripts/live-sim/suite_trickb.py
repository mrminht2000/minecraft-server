"""Tricks against NPCs, second half (see tricks.py)."""
from tricks import run_tricks


def run(sim):
    run_tricks(sim, "Tb", {
        "garrett": ("snipe45", "pillar_bow", "open_bow"), "riven": ("moat_bow", "open_bow", "iron_door"), "morrigan": ("oak_door", "fence_bow", "moat_bow"),
        "bjorn": ("fence_bow", "oak_door", "pillar_bow"), "vexia": ("snipe45", "moat_bow", "slab_gap"), "zahir": ("fence_bow", "open_bow", "snipe45")})
