#!/usr/bin/env python3
"""Draw the skins of the NPCs that have no player's skin: own artwork, 64x64, only the Python standard library.

    python scripts/draw-npc-skins.py          writes ai-director/skins/<npc>.png

A changed drawing has to be signed once, or players see somebody else: on a test server with SkinRestorer say
`skin set web classic "<address of the png>" <npc>`, copy value and signature from world/skinrestorer/<uuid>.json into
`pinned_skins.json` and run scripts/pack-npc-skins.py.
"""

from __future__ import annotations

import random
import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "ai-director" / "skins"
Color = tuple[int, int, int]
# left edge and top edge of each box on the sheet, and its width, height, depth
HEAD, HAT = (0, 0, 8, 8, 8), (32, 0, 8, 8, 8)
BODY, COAT = (16, 16, 8, 12, 4), (16, 32, 8, 12, 4)
RIGHT_ARM, LEFT_ARM = (40, 16, 4, 12, 4), (32, 48, 4, 12, 4)
RIGHT_LEG, LEFT_LEG = (0, 16, 4, 12, 4), (16, 48, 4, 12, 4)
ARMS, LEGS = (RIGHT_ARM, LEFT_ARM), (RIGHT_LEG, LEFT_LEG)


class Skin:
    def __init__(self, seed: str) -> None:
        self.px: list[list[tuple[int, int, int, int]]] = [[(0, 0, 0, 0)] * 64 for _ in range(64)]
        self.rng = random.Random(seed)

    def dot(self, x: int, y: int, c: Color, grain: int = 7) -> None:
        d = self.rng.randint(-grain, grain)
        self.px[y][x] = (*(max(0, min(255, v + d)) for v in c), 255)

    def rect(self, x: int, y: int, w: int, h: int, c: Color, grain: int = 7) -> None:
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.dot(xx, yy, c, grain)

    def box(self, part: tuple[int, int, int, int, int], c: Color, top: int = 0, rows: int = 99) -> None:
        """All sides of a box, from row `top` on; the lid as well when it starts at the top."""
        x, y, w, h, d = part
        if top == 0:
            self.rect(x + d, y, 2 * w, d, c)
        self.rect(x, y + d + top, 2 * (w + d), min(rows, h - top), c)

    def front(self, part: tuple[int, int, int, int, int], x: int, y: int, w: int, h: int, c: Color, grain: int = 3) -> None:
        self.rect(part[0] + part[4] + x, part[1] + part[4] + y, w, h, c, grain)

    def back(self, part: tuple[int, int, int, int, int], x: int, y: int, w: int, h: int, c: Color) -> None:
        self.rect(part[0] + 2 * part[4] + part[2] + x, part[1] + part[4] + y, w, h, c)

    def face(self, skin: Color, hair: Color, eyes: Color, fringe: int = 2, beard: Color | None = None) -> None:
        self.box(HEAD, skin)
        self.rect(8, 0, 8, 8, hair)
        self.rect(0, 8, 32, fringe, hair)
        self.rect(24, 8, 8, 7, hair)
        self.rect(0, 8, 3, 5, hair)
        self.rect(21, 8, 3, 5, hair)
        for x in (1, 5):
            self.front(HEAD, x, 4, 2, 1, (245, 245, 245))
            self.front(HEAD, x + (x == 1), 4, 1, 1, eyes)
        self.front(HEAD, 3, 5, 2, 1, tuple(max(0, v - 25) for v in skin))
        self.front(HEAD, 3, 6, 2, 1, (150, 80, 75))
        if beard:
            self.front(HEAD, 1, 6, 6, 2, beard)
            self.front(HEAD, 3, 6, 2, 1, (120, 60, 55))

    def clothes(self, shirt: Color, trousers: Color, boots: Color, skin: Color, belt: Color, sleeve: int = 8, boot: int = 8) -> None:
        self.box(BODY, shirt)
        self.box(BODY, belt, 9, 1)
        for arm in ARMS:
            self.box(arm, shirt)
            self.box(arm, skin, sleeve)
        for leg in LEGS:
            self.box(leg, trousers)
            self.box(leg, boots, boot)

    def png(self) -> bytes:
        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        raw = b"".join(b"\0" + b"".join(bytes(p) for p in row) for row in self.px)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 6, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def pip() -> Skin:
    """Straw hair, a green tabard with a hand-painted crown, sleeves too long."""
    s, fair, straw, green, gold = Skin("pip"), (236, 196, 160), (206, 164, 84), (72, 122, 62), (222, 184, 70)
    s.face(fair, straw, (70, 120, 70), 3)
    for x in (2, 5):
        s.front(HEAD, x, 6, 1, 1, (206, 146, 116))  # freckles
    s.clothes((196, 184, 156), (110, 84, 58), (74, 52, 36), fair, (84, 58, 38), 10)
    for side in (s.front, s.back):
        side(BODY, 1, 0, 6, 9, green)
    s.front(BODY, 2, 3, 4, 2, gold)
    for x in (2, 5):
        s.front(BODY, x, 2, 1, 1, gold)
    return s


def rosalind() -> Skin:
    """Dark red hair, a wine-coloured fencing coat with silver buttons, white gloves and a rose."""
    s, fair, red, wine, silver = Skin("rosalind"), (242, 208, 184), (120, 42, 34), (112, 28, 52), (206, 210, 220)
    s.face(fair, red, (60, 100, 150))
    s.box(HAT, red, 0, 2)
    s.back(HAT, 1, 2, 6, 6, red)
    s.front(HEAD, 3, 6, 2, 1, (186, 60, 70))
    s.clothes(wine, (52, 46, 58), (34, 28, 34), (238, 236, 232), silver, 9, 6)
    s.front(BODY, 3, 0, 2, 2, (238, 236, 232))
    for y in (3, 5, 7):
        s.front(BODY, 3, y, 1, 1, silver)
    s.front(BODY, 5, 2, 2, 2, (206, 40, 58))
    return s


def talon() -> Skin:
    """Weathered face, grey hood, a cloak of feathers, bound forearms."""
    s, tan, grey, slate, bone = Skin("talon"), (184, 136, 102), (92, 96, 104), (66, 72, 84), (216, 206, 184)
    s.face(tan, (58, 50, 46), (190, 150, 40), 2, (74, 66, 60))
    s.box(HAT, grey, 0, 3)
    s.back(HAT, 0, 3, 8, 5, grey)
    s.clothes(slate, (78, 70, 64), (54, 46, 42), tan, (110, 86, 60), 4)
    for y in range(0, 9, 2):
        for x in range(y // 2 % 2, 8, 2):
            s.back(BODY, x, y, 1, 2, bone)
    for arm in ARMS:
        s.box(arm, bone, 6, 1)
        s.box(arm, bone, 8, 1)
    s.front(BODY, 3, 2, 2, 3, bone)
    return s


def brute() -> Skin:
    """Bald, broken nose, one shoulder strap and a stained apron."""
    s, ruddy, hide, iron = Skin("brute"), (206, 146, 118), (112, 76, 48), (126, 128, 134)
    s.face(ruddy, ruddy, (60, 44, 36), 1, (96, 62, 40))
    s.front(HEAD, 1, 3, 6, 1, (88, 58, 40))
    s.front(HEAD, 5, 2, 1, 3, (166, 92, 82))  # a scar
    s.clothes(ruddy, (74, 62, 56), (50, 40, 36), ruddy, (60, 44, 34))
    s.front(BODY, 1, 2, 6, 10, hide)
    s.front(BODY, 3, 5, 2, 2, (98, 40, 34))
    s.box(RIGHT_ARM, iron, 0, 3)
    for arm in ARMS:
        s.box(arm, hide, 8, 2)
    return s


def doc() -> Skin:
    """Thin grey hair, round spectacles, a pale coat with a red satchel strap."""
    s, pale, grey, coat, brass = Skin("doc"), (226, 194, 170), (150, 148, 144), (222, 216, 200), (184, 150, 66)
    s.face(pale, grey, (70, 80, 90), 1)
    for x in (1, 5):
        s.front(HEAD, x, 3, 2, 1, brass)
        s.front(HEAD, x, 5, 2, 1, brass)
    s.front(HEAD, 3, 4, 2, 1, brass)
    s.clothes(coat, (64, 62, 72), (44, 38, 38), pale, (96, 72, 50), 10)
    s.box(COAT, coat, 10, 2)
    s.front(BODY, 3, 0, 2, 9, (120, 128, 118))
    for i in range(8):
        s.front(BODY, i, i, 1, 2, (150, 40, 40))
    return s


if __name__ == "__main__":
    for draw in (pip, rosalind, talon, brute, doc):
        (OUT / f"{draw.__name__}.png").write_bytes(draw().png())
        print(draw.__name__)
