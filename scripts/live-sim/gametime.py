"""One time scale for the server and its simulated players. After set_rate(rc, 4) the server runs 80 ticks a second and
every time() and sleep() here counts game seconds, so bodies, reactions and cooldowns keep their proportions.
The director's clock runs along when the suite's env file sets the same SIM_RATE (director-clock/)."""

import time as _t

real, real_sleep = _t.time, _t.sleep     # for the budget of a run, not for anything in the game
scale = 1.0
_real0 = _game0 = _t.time()


def time() -> float:
    return _game0 + (_t.time() - _real0) * scale


def sleep(seconds: float) -> None:
    _t.sleep(seconds / scale)


def set_rate(rc, factor: float) -> None:
    global scale, _real0, _game0
    _game0, _real0 = time(), _t.time()
    scale = float(factor)
    rc(f"tick rate {20 * factor:g}")


if __name__ == "__main__":
    set_rate(lambda text: None, 4)
    a, b = time(), real()
    sleep(0.4)
    assert 0.35 < time() - a < 0.6 and real() - b < 0.15
    print("ok")
