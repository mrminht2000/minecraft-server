"""What the director reads in the folder of the Minecraft server: two lines of server.properties, and who is operator.

server.properties also holds the RCON password: only the key that is asked for leaves this file, and nothing is logged."""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

_OP_LEVEL = 2  # what the mod asks for its own /humanai commands


def server_property(data_dir: Path, key: str) -> str:
    """The value as the server reads it, "" when the line or the file is missing."""
    try:
        text = (data_dir / "server.properties").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    found = re.findall(rf"^[ \t]*{re.escape(key)}[ \t]*[=:][ \t]*(.*?)[ \t]*$", text, re.MULTILINE)
    if not found:
        return ""
    return re.sub(r"\\(?:u([0-9a-fA-F]{4})|(.))", lambda m: chr(int(m[1], 16)) if m[1] else m[2], found[-1])


def is_offline_server(data_dir: Path) -> bool:
    """Only when the server says so itself: in doubt no."""
    return server_property(data_dir, "online-mode").lower() == "false"


def world_dir(data_dir: Path) -> Path:
    """The folder of the world by its real name, never one outside the server."""
    base = data_dir.resolve()
    world = (base / (server_property(data_dir, "level-name") or "world")).resolve()
    return world if base in world.parents else base / "world"


def operator_uuids(data_dir: Path) -> set[uuid.UUID]:
    """Who may use operator commands according to ops.json; nobody when it cannot be read."""
    try:
        entries = json.loads((data_dir / "ops.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    out = set()
    for e in entries if isinstance(entries, list) else ():
        level = e.get("level") if isinstance(e, dict) else None
        if isinstance(level, int) and not isinstance(level, bool) and level >= _OP_LEVEL:
            try:
                out.add(uuid.UUID(str(e.get("uuid"))))
            except ValueError:
                continue
    return out
