"""Win rates of the Ascension Trials, see trialbench.py."""

from trialbench import run_trials


def run(sim) -> None:
    run_trials(sim, (3, 4,), 25, way="waves")
