"""Only in the simulation: the director's clock runs SIM_RATE times as fast, like the world (`tick rate`) and the players."""
import os

rate = float(os.environ.get("SIM_RATE") or 1)
if rate != 1:
    import asyncio
    import time

    _real, _sleep = time.time, asyncio.sleep
    _start = _real()
    time.time = lambda: _start + (_real() - _start) * rate
    asyncio.sleep = lambda delay, result=None: _sleep(delay / rate, result)
