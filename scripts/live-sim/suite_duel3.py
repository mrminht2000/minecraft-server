"""What would make a fight fair? The same NPCs with a slower arm (attack speed; vanilla 4.0), average player, iron and netherite."""
from duel import run_shard, tasks

NPCS = ("garrett", "riven", "corvus", "thalassa", "bjorn", "zahir", "sylas", "morrigan")


def run(sim):
    base = tasks(8, (0.6,), ("iron", "netherite"), NPCS)
    run_shard(sim, "Dc", [(*t, {"attack_speed": s}) for t in base for s in (3.2, 2.9)], ("overworld",) * 8)
