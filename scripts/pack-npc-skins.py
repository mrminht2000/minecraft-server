#!/usr/bin/env python3
"""Put the signed skins of ai-director/personas/pinned_skins.json into the server mod.

    python scripts/pack-npc-skins.py          writes mods-src/.../resources/mc1-npc-skins.json

Run it after a skin was changed. The mod gives them to the NPCs; it needs only the name, the skin and Mojang's signature.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINNED = ROOT / "ai-director" / "personas" / "pinned_skins.json"
PACKED = ROOT / "mods-src" / "mc1-human-ai" / "src" / "main" / "resources" / "mc1-npc-skins.json"


def packed() -> str:
    skins = json.loads(PINNED.read_text(encoding="utf-8")).values()
    return json.dumps({s["mc_name"]: {"value": s["value"], "signature": s["signature"]} for s in skins if s.get("signature")}, indent=1) + "\n"


if __name__ == "__main__":
    PACKED.write_text(packed(), encoding="utf-8", newline="\n")
    print(f"{len(json.loads(packed()))} skins in {PACKED.relative_to(ROOT)}")
