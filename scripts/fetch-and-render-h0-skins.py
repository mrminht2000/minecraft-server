#!/usr/bin/env python3
"""Fetch candidate Mojang skins for the 11 new H0.7 workers and render labeled front+back sheets.

Zero third-party dependencies (pure Python stdlib PNG decoder/encoder).
Outputs:
  - Candidate manifest: /tmp/h0_skin_candidates.json (raw value, signature, texture_url, model, png_b64)
  - Visual sheets: docs/living-world-npc/skin-candidates/<worker>.png (up to 3 candidates per worker)
"""

from __future__ import annotations

import base64
import json
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib
from pathlib import Path
from typing import Any

REPO = Path("/home/ubuntu/projects/minecraft-server")
PINNED_PATH = REPO / "ai-director" / "personas" / "pinned_skins.json"
OUT_DIR = REPO / "docs" / "living-world-npc" / "skin-candidates"
META_PATH = Path("/tmp/h0_skin_candidates.json")

# Compound medieval / Western High Fantasy pools (avoids 1-word OG meme/anime accounts).
CANDIDATES: dict[str, list[str]] = {
    "mira": [
        "MedievalScribe", "RoyalClerk", "HighPriestess", "ElvenQueen",
        "LadyGaladriel", "ArwenEvenstar", "JainaProudmoore", "TrissMerigold",
        "CiriOfCintra", "RoyalMage", "CourtMage", "RoyalLibrarian",
        "GuildScribe", "ArcaneScholar", "MedievalLady", "QueenElara",
    ],
    "isolde": ["Chronicler"],
    "tomas": ["Herbalist"],
    "alder": [
        "WoodlandElf", "ForestDruid", "MedievalFarmer", "GreenKnight",
        "NatureDruid", "CelticDruid", "ForestRanger", "ElvenDruid",
        "GroveKeeper", "OakWarden", "MedievalPeasant", "VillageFarmer",
        "Radagast", "WoodElfRanger", "ForestKeeper", "WildDruid",
    ],
    "odette": ["Countess"],
    "lucan": [
        "TywinLannister", "TyrionLannister", "JaimeLannister", "OberynMartell",
        "Varys", "LordVarys", "KingRobert", "KingJoffrey",
        "DukeLeto", "MedievalTrader", "FantasyMerchant", "GuildTrader",
        "GoldenKnight", "CrimsonKnight", "LordEddard", "EddardStark",
        "MedievalPrince", "RoyalTreasurer", "GuildMaster", "RoyalAlchemist",
    ],
    "dorin": [
        "DwarfMiner", "DwarfWarrior", "DwarvenKing", "DwarfKing",
        "DwarfSmith", "DwarvenSmith", "DwarfGuard", "MedievalMiner",
        "Muradin", "Magni", "Bruenor", "DwarvenGuard",
        "CaveMiner", "IronDwarf", "ThorinOak", "DwarfLord",
    ],
    "brokk": [
        "MedievalSmith", "IronSmith", "ForgeDwarf", "DwarfBlacksmith",
        "DwarvenWarrior", "StoneDwarf", "BattleDwarf", "MountainDwarf",
        "VikingDwarf", "NorseDwarf", "DwarvenLord", "HammerDwarf",
        "DwarfFighter", "Blacksmithing", "ForgeKnight", "IronHammer",
    ],
    "kestrel": ["Cartographer"],
    "wren": [
        "ElvenArcher", "ElvenScout", "ElvenRanger", "WoodElfArcher",
        "HighElf", "SylvanElf", "NightElf", "Thranduil",
        "Elrond", "Celeborn", "RangerElf", "ForestScout",
        "ElvenHunter", "ElfArcher", "ElvenWarrior", "GreenElf",
    ],
    "rurik": [
        "GimliSonOfGloin", "ThorinOakenshield", "DwarfCraftsman", "DwarfMason",
        "StoneWorker", "ForgeMaster", "IronForge", "DwarfEngineer",
        "DwarvenBlacksmith", "BlacksmithDwarf", "MedievalBlacksmith", "NordBlacksmith",
        "DwarfBuilder", "NordWarrior", "StoneMasonMC", "GuildSmith",
        "NorseBlacksmith", "VikingBuilder", "IronHammer", "BronzeDwarf",
    ],
}

# Exact keeper picks approved visually from pass 1 & pass 2.
KEEPERS: dict[str, str] = {
    "mira": "Elvenqueen",
    "isolde": "Chronicler",
    "tomas": "Herbalist",
    "alder": "Oakwarden",
    "odette": "Countess",
    "dorin": "DwarvenSmith",
    "brokk": "Dwarffighter",
    "kestrel": "Cartographer",
    "wren": "WoodelfArcher",
}

# Rejected default/off-theme texture URL suffixes observed in pass 1 (Alex, Steve, Sunny, penguin, etc.).
BLOCKED_URL_SUFFIXES: set[str] = {
    # Pass 1 rejected entries (Alex/Sunny/Steve/meme/anime/horror)
    "84d4b60bdfa7", "b6b24f49d2c3", "091dd1c756c5",
    "fd1a2ae44137", "48c74c67f7b6",
    "7d991bc77e1f", "865acdad55b7",
    "674217721892", "cfdf45be6981", "d1afc708518f",
    "3263c9c2e41d", "ac2f02bebc4e",
    "769a31f03efe", "cf271f81aa44", "dec4df8b2b41",
    "64b77420e3ab", "dc245e493095", "1e2f122a78fc",
    "c8b1764042ef", "ca6a17e88236", "999f78bb118e",
    "6dec74e9edaa", "d174c7d6a6af",
    "c0bacba0e504", "4a947275cc97", "8348178bbfdf",
    "01f4adab2fcd", "f584d66fe747", "43acdf1b60cb",
}

# Compact 5x7 uppercase/digit bitmap font for crisp candidate labels.
FONT: dict[str, list[str]] = {
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"],
    "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"],
    "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"],
    "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01110"],
    "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["11111", "00100", "00100", "00100", "00100", "00100", "11111"],
    "J": ["00111", "00010", "00010", "00010", "10010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"],
    "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"],
    "N": ["10001", "11001", "10101", "10011", "10001", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"],
    "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"],
    "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"],
    "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"],
    "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "11011", "10001"],
    "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"],
    "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
    "0": ["01110", "10011", "10101", "10101", "11001", "10001", "01110"],
    "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00110", "01000", "10000", "11111"],
    "3": ["11110", "00001", "00001", "01110", "00001", "00001", "11110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"],
    "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["01110", "10000", "11110", "10001", "10001", "10001", "01110"],
    "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"],
    "9": ["01110", "10001", "10001", "01111", "00001", "00001", "01110"],
    ":": ["00000", "00100", "00100", "00000", "00100", "00100", "00000"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"],
    "_": ["00000", "00000", "00000", "00000", "00000", "00000", "11111"],
    "(": ["00010", "00100", "01000", "01000", "01000", "00100", "00010"],
    ")": ["01000", "00100", "00010", "00010", "00010", "00100", "01000"],
    " ": ["00000", "00000", "00000", "00000", "00000", "00000", "00000"],
}


def decode_png(data: bytes) -> tuple[int, int, list[list[tuple[int, int, int, int]]]]:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("Not a PNG")
    pos = 8
    w = h = bit_depth = color_type = 0
    idat = bytearray()
    palette: list[tuple[int, int, int]] = []
    trns: bytes = b""
    while pos < len(data):
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        ctype = data[pos + 4 : pos + 8]
        chunk = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bit_depth, color_type = struct.unpack(">IIBB", chunk[:10])
        elif ctype == b"PLTE":
            palette = [(chunk[i], chunk[i + 1], chunk[i + 2]) for i in range(0, len(chunk), 3)]
        elif ctype == b"tRNS":
            trns = chunk
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if bit_depth != 8:
        raise ValueError(f"Unsupported bit_depth={bit_depth}")
    bpp = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color_type]
    raw = zlib.decompress(bytes(idat))
    stride = w * bpp
    recon = bytearray(h * stride)
    src = 0
    for y in range(h):
        ftype = raw[src]
        src += 1
        row_start = y * stride
        for x in range(stride):
            v = raw[src]
            src += 1
            a = recon[row_start + x - bpp] if x >= bpp else 0
            b = recon[row_start - stride + x] if y > 0 else 0
            c = recon[row_start - stride + x - bpp] if (y > 0 and x >= bpp) else 0
            if ftype == 1:
                v = (v + a) & 0xFF
            elif ftype == 2:
                v = (v + b) & 0xFF
            elif ftype == 3:
                v = (v + ((a + b) >> 1)) & 0xFF
            elif ftype == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                v = (v + pr) & 0xFF
            recon[row_start + x] = v
    grid: list[list[tuple[int, int, int, int]]] = []
    for y in range(h):
        row: list[tuple[int, int, int, int]] = []
        row_start = y * stride
        for x in range(w):
            i = row_start + x * bpp
            if color_type == 6:
                row.append((recon[i], recon[i + 1], recon[i + 2], recon[i + 3]))
            elif color_type == 2:
                row.append((recon[i], recon[i + 1], recon[i + 2], 255))
            elif color_type == 3:
                idx = recon[i]
                r, g, b = palette[idx]
                a = trns[idx] if idx < len(trns) else 255
                row.append((r, g, b, a))
            elif color_type == 4:
                g = recon[i]
                row.append((g, g, g, recon[i + 1]))
            else:
                g = recon[i]
                row.append((g, g, g, 255))
        grid.append(row)
    return w, h, grid


def encode_png(w: int, h: int, buf: bytearray) -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    rows = bytearray()
    stride = w * 4
    for y in range(h):
        rows.append(0)
        rows.extend(buf[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b"")


def blend_px(buf: bytearray, cw: int, ch: int, x: int, y: int, rgba: tuple[int, int, int, int]) -> None:
    if not (0 <= x < cw and 0 <= y < ch):
        return
    r, g, b, a = rgba
    if a == 0:
        return
    idx = (y * cw + x) * 4
    if a == 255:
        buf[idx] = r
        buf[idx + 1] = g
        buf[idx + 2] = b
        buf[idx + 3] = 255
    else:
        inv = 255 - a
        buf[idx] = (r * a + buf[idx] * inv) // 255
        buf[idx + 1] = (g * a + buf[idx + 1] * inv) // 255
        buf[idx + 2] = (b * a + buf[idx + 2] * inv) // 255
        buf[idx + 3] = 255


def draw_rect_scaled(
    buf: bytearray,
    cw: int,
    ch: int,
    skin: list[list[tuple[int, int, int, int]]],
    sw: int,
    sh: int,
    sx: int,
    sy: int,
    rw: int,
    rh: int,
    dx: int,
    dy: int,
    scale: int,
    flip_x: bool = False,
) -> None:
    if sy + rh > sh or sx + rw > sw:
        return
    for yy in range(rh):
        for xx in range(rw):
            px_x = sx + (rw - 1 - xx if flip_x else xx)
            rgba = skin[sy + yy][px_x]
            if rgba[3] == 0:
                continue
            for oy in range(scale):
                for ox in range(scale):
                    blend_px(buf, cw, ch, dx + xx * scale + ox, dy + yy * scale + oy, rgba)


def draw_text(buf: bytearray, cw: int, ch: int, text: str, x: int, y: int, scale: int, color: tuple[int, int, int, int]) -> None:
    cx = x
    for ch_raw in text.upper():
        glyph = FONT.get(ch_raw, FONT[" "])
        for ry, row in enumerate(glyph):
            for rx, bit in enumerate(row):
                if bit == "1":
                    for oy in range(scale):
                        for ox in range(scale):
                            blend_px(buf, cw, ch, cx + rx * scale + ox, y + ry * scale + oy, color)
        cx += 6 * scale


def render_skin_view(
    buf: bytearray,
    cw: int,
    ch: int,
    skin: list[list[tuple[int, int, int, int]]],
    sw: int,
    sh: int,
    model: str,
    ox: int,
    oy: int,
    scale: int,
    back: bool,
) -> None:
    arm_w = 3 if model == "slim" else 4
    modern = sh >= 64
    arm_off = 0 if arm_w == 4 else 1

    # Head
    draw_rect_scaled(buf, cw, ch, skin, sw, sh, 24 if back else 8, 8, 8, 8, ox + 4 * scale, oy, scale)
    draw_rect_scaled(buf, cw, ch, skin, sw, sh, 56 if back else 40, 8, 8, 8, ox + 4 * scale, oy, scale)
    # Torso
    draw_rect_scaled(buf, cw, ch, skin, sw, sh, 32 if back else 20, 20, 8, 12, ox + 4 * scale, oy + 8 * scale, scale)
    if modern:
        draw_rect_scaled(buf, cw, ch, skin, sw, sh, 32 if back else 20, 36, 8, 12, ox + 4 * scale, oy + 8 * scale, scale)
    # Arms
    if not back:
        # Viewer left = character right arm
        draw_rect_scaled(buf, cw, ch, skin, sw, sh, 44, 20, arm_w, 12, ox + arm_off * scale, oy + 8 * scale, scale)
        if modern:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 44, 36, arm_w, 12, ox + arm_off * scale, oy + 8 * scale, scale)
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 36, 52, arm_w, 12, ox + 12 * scale, oy + 8 * scale, scale)
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 52, 52, arm_w, 12, ox + 12 * scale, oy + 8 * scale, scale)
        else:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 44, 20, 4, 12, ox + 12 * scale, oy + 8 * scale, scale, flip_x=True)
        # Legs
        draw_rect_scaled(buf, cw, ch, skin, sw, sh, 4, 20, 4, 12, ox + 4 * scale, oy + 20 * scale, scale)
        if modern:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 4, 36, 4, 12, ox + 4 * scale, oy + 20 * scale, scale)
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 20, 52, 4, 12, ox + 8 * scale, oy + 20 * scale, scale)
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 4, 52, 4, 12, ox + 8 * scale, oy + 20 * scale, scale)
        else:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 4, 20, 4, 12, ox + 8 * scale, oy + 20 * scale, scale, flip_x=True)
    else:
        # Back view: viewer left = character left arm
        if modern:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 36 + arm_w + 4, 52, arm_w, 12, ox + arm_off * scale, oy + 8 * scale, scale)
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 52 + arm_w + 4, 52, arm_w, 12, ox + arm_off * scale, oy + 8 * scale, scale)
        else:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 52, 20, 4, 12, ox, oy + 8 * scale, scale, flip_x=True)
        draw_rect_scaled(buf, cw, ch, skin, sw, sh, 44 + arm_w + 4, 20, arm_w, 12, ox + 12 * scale, oy + 8 * scale, scale)
        if modern:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 44 + arm_w + 4, 36, arm_w, 12, ox + 12 * scale, oy + 8 * scale, scale)
        # Back legs
        if modern:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 28, 52, 4, 12, ox + 4 * scale, oy + 20 * scale, scale)
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 12, 52, 4, 12, ox + 4 * scale, oy + 20 * scale, scale)
        else:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 12, 20, 4, 12, ox + 4 * scale, oy + 20 * scale, scale, flip_x=True)
        draw_rect_scaled(buf, cw, ch, skin, sw, sh, 12, 20, 4, 12, ox + 8 * scale, oy + 20 * scale, scale)
        if modern:
            draw_rect_scaled(buf, cw, ch, skin, sw, sh, 12, 36, 4, 12, ox + 8 * scale, oy + 20 * scale, scale)


def http_get_bytes(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "MC1-SkinFetcher/1.0"})
    with urllib.request.urlopen(req, timeout=12) as resp:
        return resp.read()


def fetch_mojang_skin(username: str) -> dict[str, Any] | None:
    try:
        prof = json.loads(http_get_bytes(f"https://api.mojang.com/users/profiles/minecraft/{username}").decode("utf-8"))
        uid = prof["id"]
        sess = json.loads(http_get_bytes(f"https://sessionserver.mojang.com/session/minecraft/profile/{uid}?unsigned=false").decode("utf-8"))
        tex_prop = next((p for p in sess.get("properties", []) if p.get("name") == "textures"), None)
        if not tex_prop or not tex_prop.get("value") or not tex_prop.get("signature"):
            return None
        decoded = json.loads(base64.b64decode(tex_prop["value"]).decode("utf-8"))
        skin_info = decoded.get("textures", {}).get("SKIN", {})
        url = str(skin_info.get("url", "")).strip()
        if url.startswith("http://textures.minecraft.net/"):
            url = "https://" + url[len("http://") :]
        if not url.startswith("https://textures.minecraft.net/texture/"):
            return None
        model = str(skin_info.get("metadata", {}).get("model", "classic")).strip().lower()
        if model not in ("classic", "slim"):
            model = "classic"
        png_bytes = http_get_bytes(url)
        return {
            "skin_source": prof.get("name", username),
            "model": model,
            "texture_url": url,
            "value": tex_prop["value"],
            "signature": tex_prop["signature"],
            "png_b64": base64.b64encode(png_bytes).decode("ascii"),
        }
    except (urllib.error.HTTPError, urllib.error.URLError, KeyError, ValueError, TimeoutError):
        return None


def render_sheet(worker_id: str, entries: list[dict[str, Any]], out_path: Path, pick_first: bool = False) -> None:
    scale = 5
    cols = min(3, max(1, len(entries)))
    rows = (len(entries) + cols - 1) // cols if entries else 1
    col_w = 16 * scale * 2 + 20 + 28
    row_h = 32 * scale + 64
    cw = max(col_w * cols + 32, 420)
    ch = 56 + rows * row_h + 12
    buf = bytearray(cw * ch * 4)
    # Dark slate background so both bright & dark fantasy outfits read cleanly
    for i in range(0, len(buf), 4):
        buf[i : i + 4] = bytes((38, 44, 56, 255))
    draw_text(buf, cw, ch, f"WORKER: {worker_id}", 20, 14, 3, (240, 215, 130, 255))
    for idx, entry in enumerate(entries):
        r_i, c_i = divmod(idx, cols)
        bx = 24 + c_i * col_w
        by = 52 + r_i * row_h
        is_pick = pick_first and idx == 0
        bg = (64, 78, 68, 255) if is_pick else (52, 60, 76, 255)
        for y in range(by - 6, by + 32 * scale + 50):
            for x in range(bx - 8, bx + 16 * scale * 2 + 20 + 8):
                if 0 <= x < cw and 0 <= y < ch:
                    ii = (y * cw + x) * 4
                    buf[ii : ii + 4] = bytes(bg)
        sw, sh, grid = decode_png(base64.b64decode(entry["png_b64"]))
        render_skin_view(buf, cw, ch, grid, sw, sh, entry["model"], bx, by, scale, back=False)
        render_skin_view(buf, cw, ch, grid, sw, sh, entry["model"], bx + 16 * scale + 16, by, scale, back=True)
        suffix = " PICK" if is_pick else ""
        label = f"{idx + 1}: {entry['skin_source'][:15]}{suffix}"
        draw_text(buf, cw, ch, label, bx, by + 32 * scale + 8, 2, (165, 250, 185, 255) if is_pick else (235, 240, 250, 255))
        draw_text(buf, cw, ch, f"({entry['model']}) {entry['texture_url'][-8:]}", bx, by + 32 * scale + 26, 2, (160, 185, 220, 255))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(encode_png(cw, ch, buf))


def main() -> int:
    only_workers = set(sys.argv[1:]) if len(sys.argv) > 1 else set()
    pinned = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
    used_urls = {str(v.get("texture_url", "")) for v in pinned.values()}
    existing_meta: dict[str, list[dict[str, Any]]] = {}
    if META_PATH.is_file():
        existing_meta = json.loads(META_PATH.read_text(encoding="utf-8"))
        # Preserve approved keepers and their URLs
        for wk, keeper_name in KEEPERS.items():
            kept = [it for it in existing_meta.get(wk, []) if it.get("skin_source", "").lower() == keeper_name.lower()]
            if kept:
                existing_meta[wk] = kept[:1]
        for wk, lst in existing_meta.items():
            if wk not in only_workers:
                for it in lst:
                    used_urls.add(it["texture_url"])

    for worker_id, names in CANDIDATES.items():
        if only_workers and worker_id not in only_workers:
            continue
        found: list[dict[str, Any]] = []
        max_want = 1 if worker_id in KEEPERS else 6
        for uname in names:
            if len(found) >= max_want:
                break
            time.sleep(0.25)
            info = fetch_mojang_skin(uname)
            if not info:
                print(f"  [{worker_id}] miss {uname}")
                continue
            url = info["texture_url"]
            if url in used_urls or url[-12:] in BLOCKED_URL_SUFFIXES:
                print(f"  [{worker_id}] skip/dup/blocked {uname} ({url[-12:]})")
                continue
            used_urls.add(url)
            found.append(info)
            print(f"  [{worker_id}] OK #{len(found)}: {info['skin_source']} ({info['model']}) {url[-12:]}")
        existing_meta[worker_id] = found
        if found:
            render_sheet(worker_id, found, OUT_DIR / f"{worker_id}.png")
    META_PATH.write_text(json.dumps(existing_meta), encoding="utf-8")
    print(f"Saved metadata to {META_PATH} and sheets to {OUT_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
