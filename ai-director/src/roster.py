"""Who is there to play with: the NPCs of personas/*.yaml. An owner may take NPCs out or add his own; what the others
cannot do without them is simply off, and the log says so once."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any

from .brawl_desk import ROLES
from .cast_desk import PAIRS, PRACTICE_PAIR
from .combat_kits import npc_goal
from .combat_power import FOLLOW_AT
from .trial_desk import _ROMAN, TRIALS
from .worker_desk import _COMPANIONS, _HIRED_THROUGH

if TYPE_CHECKING:
    from .world_director import WorldDirector

log = logging.getLogger("mc1.roster")

RAIDING_SQUAD = ("vanguard", "duskshot", "acolyte")
HUNTERS = (("vanguard", "riven", "kaelen"), ("duskshot", "vexia", "acolyte"))  # one of each comes for a master
CRIMSON_HUNT = ("vexia", "kaelen", "corvus", "duskshot", "riven")  # two of them
CARAVAN = ("lyra", "freya", "barnaby", "cedric", "aldric")  # two of them, or one who is ambushed
CARAVAN_GUARD = "rowan"
AMBUSHERS = ("garrett", "riven")
# No PvP NPC among the lawful: Vanguard hunts players in the same squad as Duskshot, Riven, Vexia or Kaelen
LAWFUL = frozenset({"rowan", "sera", "garrick", "elara", "finn"})
OUTLAWS = frozenset({"garrett", "riven", "vexia", "kaelen", "corvus", "duskshot", "malrec"})
_OWN_WORK = {  # what nobody else does
    "orin": "bounties", "aldric": "the task ledger in person", "eldrin": "curse cleansing", "valen": "trials, practice duels and brawls asked of him",
    "cedric": "Bells and blueprints", "vesper": "trade in the Nether", "xylar": "trade in the End", "thalassa": "boat races and shipwrecks",
}

_NEEDED = ("display_name", "title", "chat_color", "icon", "fallback_speech", "system_prompt")
_NEEDED_ROAMING = ("tier", "initial_stance", "equipment")
_NEEDED_ROLE = ("profession",)


def load_cast(raw: Any, *, roaming: bool, taken: dict[str, dict[str, Any]] | None = None) -> dict[str, dict[str, Any]]:
    """The NPCs of one file by id. An entry that would fail in the middle of the game is left out now, with a warning."""
    out: dict[str, dict[str, Any]] = {}
    ids, names = set(taken or ()), {str(c["mc_name"]).lower() for c in (taken or {}).values()}
    for item in (raw or {}).get("npcs") or []:
        cfg = item if isinstance(item, dict) else {}
        nid = str(cfg.get("id", ""))
        cfg.setdefault("mc_name", nid.capitalize())
        problem = ""
        if not re.fullmatch(r"[a-z0-9_]{2,16}", nid) or not re.fullmatch(r"[A-Za-z0-9_]{2,16}", str(cfg["mc_name"])):
            problem = "id (small letters, digits, _) and mc_name (letters, digits, _) need 2 to 16 characters"
        elif nid in ids or str(cfg["mc_name"]).lower() in names:
            problem = "another NPC has this id or mc_name"
        elif missing := [k for k in (*_NEEDED, *(_NEEDED_ROAMING if roaming else _NEEDED_ROLE)) if k not in cfg]:
            problem = f"missing {', '.join(missing)}"
        elif roaming and cfg.get("is_bandit", True):
            try:
                npc_goal(cfg, FOLLOW_AT)
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                problem = f"no strength can be worked out from difficulty and equipment.mainhand ({type(exc).__name__}: {exc})"
        if problem:
            log.warning("NPC %r left out: %s", nid or item, problem)
        else:
            out[nid] = cfg
            ids.add(nid)
            names.add(cfg["mc_name"].lower())
    return out


def what_is_off(d: WorldDirector) -> list[str]:
    """What this server does without because of the NPCs it does not have, [] with the whole cast."""
    foes, merchants, off = d.roaming_cfgs, d.role_cfgs, []

    def gone(ids: Any) -> list[str]:
        return [n for n in ids if n not in foes and n not in merchants]

    for tier, plan in TRIALS.items():
        names = list(dict.fromkeys(n for w in plan for n in (*w.foes, w.late) if n))
        if out := gone(names):
            off.append(f"trial {_ROMAN[tier]}" + (f" without {', '.join(out)}" if len(out) < len(names) else ""))
    empty = [role for role, ids in ROLES.items() if len(gone(ids)) == len(ids)]
    if empty:
        off.append("brawls" if len(empty) == len(ROLES) else f"brawls without {', '.join(empty)}")
    pairs = [*PAIRS, PRACTICE_PAIR, *((n, str(c["partner"])) for n, c in foes.items() if c.get("partner"))]
    off += [f"pair {a} and {b}" for a, b in pairs if gone((a, b))]
    if gone(RAIDING_SQUAD):
        off.append("raiding squad")
    if any(len(gone(side)) == len(side) for side in HUNTERS):
        off.append("bounty hunters")
    if len(CRIMSON_HUNT) - len(gone(CRIMSON_HUNT)) < 2:
        off.append("crimson hunt")
    traders = len(CARAVAN) - len(gone(CARAVAN))
    if traders < 2:
        off.append("grand caravan")
    if not traders or len(gone(AMBUSHERS)) == len(AMBUSHERS):
        off.append("merchant ambush")
    if len(gone(LAWFUL)) == len(LAWFUL) or len(gone(OUTLAWS)) == len(OUTLAWS):
        off.append("faction skirmishes")
    for hireling, merchant in _HIRED_THROUGH.items():
        there = "bram" in foes if hireling == "bram" else hireling == "companion" or hireling in d.worker_catalog.characters
        if merchant not in merchants or not there:
            off.append(f"hiring {'fighters' if hireling == 'companion' else hireling}")
    if "odette" not in d.worker_catalog.characters:
        off.append("hiring odette")
    off += [f"fighter {n}" for n in gone(_COMPANIONS)]
    off += [f"{work} ({n})" for n, work in _OWN_WORK.items() if gone((n,))]
    return off
