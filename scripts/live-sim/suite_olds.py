"""The existing acceptance scripts of the fight phases, run as they are (director off)."""

import os
import re
import subprocess
import time
from pathlib import Path


def script(sim, name, args, limit):
    t = time.time()
    try:
        r = subprocess.run(["python3", f"scripts/{name}", *args], capture_output=True, text=True, timeout=limit)
        out, code = r.stdout + "\n" + r.stderr[-1500:], r.returncode
    except subprocess.TimeoutExpired as exc:
        out, code = (exc.stdout or b"").decode("utf-8", "replace") + "\nTIMEOUT", -1
    pw = os.environ["RCON_PASSWORD"]
    (sim.out / f"{name}.txt").write_text(out.replace(pw, "<hidden>"), encoding="utf-8")
    sim.check(name, code == 0, {"code": code, "secs": round(time.time() - t), "tail": out.replace(pw, "<hidden>")[-400:],
                                "failed": re.findall(r"^FAILED: .*", out, re.M)})


def run(sim):
    pw = Path("/tmp/pw")
    pw.write_text(os.environ["RCON_PASSWORD"])
    box = subprocess.run("docker ps --format '{{.Names}}' | grep -- '-mc-' | head -1", shell=True, capture_output=True, text=True).stdout.strip()
    common = ["--host", "127.0.0.1", "--port", "25575", "--confirm-non-production"]
    files = ["--password-file", str(pw), "--log", str(sim.log_path)]
    script(sim, "test-phase-ht.py", common + files, 240)
    script(sim, "test-phase-h5.py", common + ["--password", os.environ["RCON_PASSWORD"], "--container", box], 420)
    script(sim, "test-phase-hp.py", common + files + ["--mode", "full", "--duels-per-tier", "8"], 1150)
