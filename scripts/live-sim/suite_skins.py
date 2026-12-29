"""What skin does each NPC really have on a player's screen, is it signed, and what does the server ask outside for it?"""

import base64
import json
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from mcclient import SimPlayer
from worklib import G, calm, ground, merchants

ROOT = Path(__file__).resolve().parents[2]
PINNED = json.loads((ROOT / "ai-director/personas/pinned_skins.json").read_text(encoding="utf-8"))
SEEN = {}  # NPC -> [(second, texture, value, signature)] as told to SimAnna
T0 = time.time()
_packet = SimPlayer._play_packet


def _spy(self, name, buf):
    if name == "player_info_update" and self.name == "SimAnna":
        for m in re.finditer(rb"[\x01-\x10]([A-Za-z0-9_]{2,16})(\x00|\x01\x08textures(.{2,3}?)(ey[A-Za-z0-9+/=]+)(\x00|\x01..([A-Za-z0-9+/=]+)))", bytes(buf.d), re.S):
            who = m[1].decode()
            value, sign = (m[4] or b"").decode(), (m[6] or b"").decode()
            SEEN.setdefault(who, []).append((round(time.time() - T0, 1), texture(value), value, sign))
    _packet(self, name, buf)


def texture(value):
    try:
        return json.loads(base64.b64decode(value + "=="))["textures"]["SKIN"]["url"].rsplit("/", 1)[-1]
    except Exception:  # noqa: BLE001
        return ""


def fetch(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "skin-check"}), timeout=20) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as exc:
        return exc.code, b""
    except Exception as exc:  # noqa: BLE001
        return repr(exc), b""


def keys():
    code, raw = fetch("https://api.minecraftservices.com/publickeys")
    return code, [k["publicKey"] for k in json.loads(raw or b"{}").get("profilePropertyKeys", [])]


def signed(value, sign, pubs):
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "v").write_bytes(value.encode())
        (d / "s").write_bytes(base64.b64decode(sign or ""))
        for pub in pubs:
            (d / "k").write_text("-----BEGIN PUBLIC KEY-----\n" + "\n".join(re.findall(".{1,64}", pub)) + "\n-----END PUBLIC KEY-----\n")
            if subprocess.run(["openssl", "dgst", "-sha1", "-verify", d / "k", "-signature", d / "s", d / "v"], capture_output=True).returncode == 0:
                return True
    return False


def stored(sim):
    out = {}
    subprocess.run(["sudo", "chmod", "-R", "a+rwX", str(sim.data)], check=False, capture_output=True)
    for f in sorted(sim.data.rglob("skinrestorer/**/*")):
        if f.is_file():
            out[str(f.relative_to(sim.data))] = f.read_text(errors="replace")[:3000]
    return out


def table(sim, cid, pubs):
    want = {e["mc_name"]: texture(e.get("value", "")) for e in PINNED.values()}
    rows = {}
    for who, told in sorted(SEEN.items()):
        if who in want:
            rows[who] = [[t, "PINNED" if h and h == want[who] else h[:12] or "NONE", "signed" if signed(v, s, pubs) else "UNSIGNED"] for t, h, v, s in told]
    sim.check(cid, None, rows)
    last = {w: r[-1] for w, r in rows.items()}
    sim.check(cid + "-wrong", None, {w: r for w, r in last.items() if r[1] != "PINNED" or r[2] != "signed"})
    return rows


def run(sim):
    SimPlayer._play_packet = _spy
    code, pubs = keys()
    sim.check("mojang-keys", bool(pubs), [code, len(pubs)])
    bad = {k: fetch(e["texture_url"].replace("http:", "https:"))[0] for k, e in PINNED.items()}
    sim.check("pictures-there", all(c == 200 for c in bad.values()), {k: c for k, c in bad.items() if c != 200})
    sim.check("pinned-signatures", None, {k: signed(e["value"], e["signature"], pubs) for k, e in PINNED.items() if e.get("value") and not signed(e["value"], e["signature"], pubs)})
    calm(sim)
    ground(sim, -30, -30, 30, 30)
    sim.player("SimAnna", 3.5, G, 3.5)
    merchants(sim)
    time.sleep(30)
    table(sim, "after-spawn", pubs)
    files = stored(sim)
    sim.check("files", None, {k: [json.loads(v).get("provider"), texture((json.loads(v).get("value") or {}).get("value", ""))[:12]] if k.endswith(".json") and '"value"' in v else v[:1500] for k, v in files.items()})
    sim.player("SimBinh", 5.5, G, 3.5)  # every login has all skins set again
    time.sleep(40)
    table(sim, "after-a-login", pubs)
    new = {}
    for n, e in enumerate(e for e in PINNED.values() if not e.get("value")):
        who = e["mc_name"]
        sim.rcon(f"player {who} spawn at {n * 2} {G} 9 facing 0 0 in minecraft:overworld in survival")
        time.sleep(2)
        said = sim.rcon(f'skin set web {e["model"]} "{e["texture_url"]}" {who}')
        time.sleep(12)
        got = SEEN.get(who, [(0, "", "", "")])[-1]
        new[who] = {"said": said, "texture": got[1], "value": got[2], "signature": got[3], "valid": signed(got[2], got[3], pubs)}
    (sim.out / "signed.json").write_text(json.dumps(new, indent=1))
    sim.check("own-artwork", None, {k: [v["said"], v["texture"][:12], v["valid"]] for k, v in new.items()})
    table(sim, "at-the-end", pubs)
    sim.check("log", None, [line.strip()[:260] for line in (sim.data / "logs/latest.log").read_text(errors="replace").splitlines() if "kin" in line and re.search("skin", line, re.I)][:60])
