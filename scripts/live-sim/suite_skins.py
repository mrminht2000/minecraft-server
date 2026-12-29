"""What skin does each NPC really have on a player's screen, is it signed, and what does the server ask outside for it?"""

import base64
import json
import re
import struct
import subprocess
import tempfile
import time
import urllib.request
import zlib
from pathlib import Path

from mcclient import Buf, SimPlayer
from worklib import G, calm, ground, merchants

ROOT = Path(__file__).resolve().parents[2]
PINNED = json.loads((ROOT / "ai-director/personas/pinned_skins.json").read_text(encoding="utf-8"))
SEEN = {}  # NPC -> [(second, texture, value, signature)] as told to SimAnna
RAW = []
T0 = time.time()
_packet = SimPlayer._play_packet


def _spy(self, name, buf):
    if name == "player_info_update" and self.name == "SimAnna":
        raw = bytes(buf.d[buf.i:])  # what is before is the number of the packet
        RAW.append(raw[:60].hex())
        for who, value, sign in profiles(raw):
            SEEN.setdefault(who, []).append((round(time.time() - T0, 1), texture(value), value, sign))
    _packet(self, name, buf)


def profiles(raw):
    """Name, skin and signature of whoever is added to the list. The first byte says what is told: 1 = who he is."""
    buf = Buf(raw)
    told = buf.take(1)[0]
    if not told & 1:
        return []
    out = []
    try:
        for _ in range(buf.varint()):
            buf.take(16)
            who, value, sign = buf.string(), "", ""
            for _ in range(buf.varint()):
                kind, val = buf.string(), buf.string()
                sig = buf.string() if buf.take(1)[0] else ""
                if kind == "textures":
                    value, sign = val, sig
            out.append((who, value, sign))
            if told != 1:  # the rest of this one is of no interest: look for the next by his skin
                rest = buf.d[buf.i:]
                for m in re.finditer(rb"[\x01-\x10]([A-Za-z0-9_]{2,16})\x01\x08textures", rest):
                    b = Buf(rest[m.start():])
                    name = b.string()
                    b.varint(), b.string()
                    val = b.string()
                    out.append((name, val, b.string() if b.take(1)[0] else ""))
                break
    except EOFError:
        pass
    return out


PIXELS = {}


def looks(url):
    """The drawing itself: the same picture may have another address."""
    if url not in PIXELS:
        raw = fetch(url)[1]
        try:
            w, h, data, i = 0, 0, b"", 8
            pal, alpha, depth, color = b"", b"", 8, 6
            while i < len(raw):
                n, kind = struct.unpack(">I4s", raw[i:i + 8])
                body = raw[i + 8:i + 8 + n]
                if kind == b"IHDR":
                    w, h, depth, color = struct.unpack(">IIBB", body[:10])
                pal, alpha, data = body if kind == b"PLTE" else pal, body if kind == b"tRNS" else alpha, data + body if kind == b"IDAT" else data
                i += 12 + n
            PIXELS[url] = unfilter(zlib.decompress(data), w, h, depth, color, pal, alpha)
        except Exception as exc:  # noqa: BLE001
            PIXELS[url] = repr(exc)
    return PIXELS[url]


def unfilter(data, w, h, depth, color, pal, alpha):
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    line, bpp = (w * ch * depth + 7) // 8, max(1, ch * depth // 8)
    prev, out, at = bytearray(line), [], 0
    for _ in range(h):
        kind, row = data[at], bytearray(data[at + 1:at + 1 + line])
        at += 1 + line
        for x in range(line):
            a, b, c = row[x - bpp] if x >= bpp else 0, prev[x], prev[x - bpp] if x >= bpp else 0
            p = a + b - c
            near = min((abs(p - a), 0, a), (abs(p - b), 1, b), (abs(p - c), 2, c))[2]
            row[x] = (row[x] + (0, a, b, (a + b) // 2, near)[kind]) & 255
        prev = row
        for x in range(w):
            if color == 3:
                v = row[x * depth // 8] >> (8 - depth - x * depth % 8) & (1 << depth) - 1
                px = (*pal[3 * v:3 * v + 3], alpha[v] if v < len(alpha) else 255)
            else:
                v = row[x * ch:x * ch + ch]
                px = (*v, 255) if ch == 3 else tuple(v) if ch == 4 else (v[0], v[0], v[0], v[1] if ch == 2 else 255)
            out.append(px if px[3] else (0, 0, 0, 0))
    return out


def same(url, npc):
    """How much of the picture is as in the repository, in percent."""
    a, b = looks(url), looks(npc["texture_url"].replace("http:", "https:"))
    return round(100 * sum(x == y for x, y in zip(a, b)) / 4096) if isinstance(a, list) and isinstance(b, list) and len(a) == len(b) == 4096 else f"{len(a)} {len(b)} {a if isinstance(a, str) else ''}"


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
    by = {e["mc_name"]: e for e in PINNED.values()}
    url = lambda w: "https://textures.minecraft.net/texture/" + SEEN[w][-1][1]  # noqa: E731
    sim.check(cid + "-not-as-pinned", None, {w: [*r, f"{same(url(w), by[w])}% same picture" if SEEN[w][-1][1] else "no skin"] for w, r in last.items() if r[1] != "PINNED" or r[2] != "signed"})
    sim.check(cid + "-count", None, {"told": len(last), "pinned": sum(r[1] == "PINNED" for r in last.values()), "no skin": sum(r[1] == "NONE" for r in last.values())})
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
    last = {w: v[-1][1] for w, v in SEEN.items()}
    want = {e["mc_name"]: texture(e.get("value", "")) for e in PINNED.values()}
    told = {w: len(v) for w, v in SEEN.items() if w in want}
    sim.check("each-npc-as-pinned", len(told) >= 8 and all(last[w] == want[w] for w in told), {w: last[w][:12] for w in told if last[w] != want[w]})
    sim.check("told-once-and-never-again", len(told) >= 8 and set(told.values()) == {1}, told)
    for n, e in enumerate(e for e in PINNED.values() if e.get("drawn")):
        sim.rcon(f"player {e['mc_name']} spawn at {n * 2} {G} 12 facing 0 0 in minecraft:overworld in survival")
        time.sleep(3)
        sim.check(f"own-artwork-{e['mc_name']}", [v[1] for v in SEEN.get(e["mc_name"], [])] == [want[e["mc_name"]]], SEEN.get(e["mc_name"], [])[:3] and [v[:2] for v in SEEN[e["mc_name"]]])
    new = {}
    for n, e in enumerate(e for e in PINNED.values() if not e.get("value")):
        who = e["mc_name"]
        sim.rcon(f"player {who} spawn at {n * 2} {G} 9 facing 0 0 in minecraft:overworld in survival")
        time.sleep(2)
        said = sim.rcon(f'skin set web {e["model"]} "{e["texture_url"]}" {who}')
        time.sleep(12)
        kept = next((v["value"] for v in map(json.loads, (t for k, t in stored(sim).items() if k.startswith("world"))) if v.get("argument") == e["texture_url"]), {})
        new[who] = {"said": said, "texture": texture(kept.get("value", "")), "value": kept.get("value", ""), "signature": kept.get("signature", ""),
                    "valid": signed(kept.get("value", ""), kept.get("signature", ""), pubs), "same": same("https://textures.minecraft.net/texture/" + texture(kept.get("value", "")), e),
                    "seen": texture(SEEN[who][-1][2])[:12] if who in SEEN else "nothing told"}
    (sim.out / "signed.json").write_text(json.dumps(new, indent=1))
    sim.check("own-artwork", None, {k: [v["said"], v["texture"][:12], v["valid"], v["same"], v["seen"]] for k, v in new.items()})
    table(sim, "at-the-end", pubs)
    sim.check("raw", None, [len(RAW), RAW[:6]])
    sim.check("log", None, [line.strip()[:260] for line in (sim.data / "logs/latest.log").read_text(errors="replace").splitlines() if "kin" in line and re.search("skin", line, re.I)][:60])
