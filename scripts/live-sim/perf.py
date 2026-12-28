"""Measuring tools: tick time, memory, CPU, network and where the server thread spends its time (JFR)."""

from __future__ import annotations

import re
import subprocess
import time
from collections import Counter


def sh(cmd: str, timeout: float = 120) -> str:
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "TIMEOUT"


def box(service: str) -> str:
    return sh(f"docker ps --format '{{{{.Names}}}}' | grep -- '-{service}-' | head -1")


def tick(rcon) -> dict:
    out = rcon("tick query")
    got = {k.lower(): float(v) for k, v in re.findall(r"(P50|P95|P99): ([\d.]+)", out)}
    got["avg"] = float((re.search(r"per tick: ([\d.]+)", out) or [0, 0])[1])
    return got


def usage(service: str) -> str:
    return sh("docker stats --no-stream --format '{{.CPUPerc}} {{.MemUsage}} net {{.NetIO}}' " + box(service))


JAVA = "$(ls -d /usr/lib/jvm/temurin-25* /usr/lib/jvm/temurin-21* 2>/dev/null | head -1)/bin"
PID = "$(pgrep -x java | tail -1)"
JCMD = f"sudo -u \\#$(stat -c %u /proc/{PID}) {JAVA}/jcmd {PID}"     # attaching needs the user of the server process


def heap() -> str:
    """Live heap after a full GC."""
    sh(f"{JCMD} GC.run")
    time.sleep(2)
    out = sh(f"{JCMD} GC.heap_info")
    m = re.search(r"used (\d+)K", out)
    return f"{int(m[1]) // 1024} MB" if m else out[-300:]


def jfr(sim, tag: str, secs: float = 30, top: int = 30) -> dict:
    """Share of the server thread's samples per mod method (inclusive) and per hottest frame."""
    a = sh(f"{JCMD} JFR.start name=s settings=profile")
    time.sleep(secs)
    b = sh(f"{JCMD} JFR.dump name=s filename=/data/{tag}.jfr; {JCMD} JFR.stop name=s")
    text = sh(f"sudo {JAVA}/jfr print --events jdk.ExecutionSample --stack-depth 64 {sim.data}/{tag}.jfr", 200)
    sh(f"sudo rm -f {sim.data}/{tag}.jfr")
    total, own, mc, hot = 0, Counter(), Counter(), Counter()
    for ev in text.split("jdk.ExecutionSample")[1:]:
        if 'sampledThread = "Server thread"' not in ev:
            continue
        frames = re.findall(r"^\s+([\w.$/]+)\(.*?\)\s+line: \d+", ev, re.M)
        if not frames:
            continue
        total += 1
        hot[frames[0]] += 1
        for f in set(frames):
            (own if "nguyenngocminh" in f else mc)[f.split("/")[-1]] += 1
    if not total:
        return {"error": (a + b + text)[-600:]}
    pct = lambda c, n: {k.replace("dev.nguyenngocminh.mc1.humanai.", "").replace("net.minecraft.", ""): round(100 * v / total, 1) for k, v in c.most_common(n)}  # noqa: E731
    return {"samples": total, "mod": pct(own, top), "all": pct(mc, 60), "hot": pct(hot, 25)}
