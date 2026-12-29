"""World speed x1, new calculation."""
from balance import run_power


def run(sim):
    run_power(sim, 1, humans=("melee",), cell="skill", skills=(0.4, 0.8))
