"""Tricks against NPCs, first half (see tricks.py)."""
from tricks import run_tricks


def run(sim):
    run_tricks(sim, "Ta", {
        "garrett": ("iron_door", "moat_bow", "fence_bow"), "riven": ("fence_bow", "slab_gap", "snipe45"), "bjorn": ("snipe45", "moat_bow", "open_bow"),
        "zahir": ("moat_bow", "snipe45", "pillar_bow"), "sylas": ("slab_gap", "fence_bow", "snipe45"), "corvus": ("pillar_bow", "fence_bow", "moat_bow")})
