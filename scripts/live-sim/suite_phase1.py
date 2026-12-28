"""The phase H acceptance scripts of this repository, on this server (director off)."""

import os
import re
import subprocess
import sys
import time

from worklib import container

SCRIPTS = {"1": ("h0", "h1"), "2": ("h2", "h3"), "3": ("h4",), "4": ("bram-move-f3",), "5": ("h5", "h6", "ht"), "6": ("bram-move-f3",), "7": ("bram-move-f3",)}
ONLY = {"4": "F-1,F-2,F-3,F-4", "6": "F-8", "7": "F-10,F-10b,F-11"}  # F-5 alone takes an hour


def run(sim):
    part = sim.suite[-1]
    env = {**os.environ, "COMPOSE_FILE": "docker-compose.yml:sim-compose.yml", "PYTHONUNBUFFERED": "1"}
    pw = os.environ["RCON_PASSWORD"]
    (sim.out.parent.parent / "sim-pw").write_text(pw)
    sim.rcon("gamerule random_tick_speed 0" if part in "467" else "list")  # grass must not creep over the test dirt
    for name in SCRIPTS[part]:
        path = f"scripts/test-{name}.py" if name.startswith("bram") else f"scripts/test-phase-{name}.py"
        text = open(path, encoding="utf-8").read()
        args = ["--port", "25575", "--confirm-non-production"]
        if name.startswith("bram"):
            args += ["--only", ONLY[part], "--tick-rate", "100", "--base-y", "-60"]  # the flat world's own ground: its houses lie far apart
        if "--password-file" in text:
            args += ["--password-file", "sim-pw", "--log", str(sim.log_path)]
        else:
            args += ["--password", pw]
        if '"--container"' in text:
            args += ["--container", container("mc")]
        if '"--compose-dir"' in text:
            args += ["--compose-dir", "."]
        t = time.time()
        try:
            r = subprocess.run([sys.executable, path, *args], capture_output=True, text=True, env=env, timeout=1980)
            out, code = r.stdout + "\n--- stderr\n" + r.stderr, r.returncode
        except subprocess.TimeoutExpired as exc:
            out, code = str((exc.stdout or b"").decode() if isinstance(exc.stdout, bytes) else exc.stdout), "TIMEOUT"
        out = out.replace(pw, "<hidden>")
        (sim.out / f"{name}.txt").write_text(out, encoding="utf-8")
        bad = [ln.strip()[:260] for ln in out.splitlines() if re.search(r"\bFAIL|\"pass\": false|Traceback|REFUSED|error:", ln)][:20]
        sim.check(f"script-{name}", code == 0, {"exit": code, "sec": round(time.time() - t), "bad": bad, "tail": out[-300:]})
