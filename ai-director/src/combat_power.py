"""Combat power: one number for how strong a fighter's kit is, and how strong an opponent has to be for it.

power = sqrt(damage per second x effective health). It predicts the measured fights (2,792 of them, see
SIM_WIN_*): the odds depend on the ratio of the two powers only. Iron armour without enchantments, an iron sword
and a shield are 100. A player's power is his gear alone: golden apples, totems and potions he carries change nothing. The
better the gear, the more of them people bring; GEAR_GROWTH stands for the usual supply (one in iron, three in diamond, five in netherite).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# Win chance of a fair player, fitted on fights in CI: logit = SIM_WIN_A + SIM_WIN_B * ln(player power / NPC power)
SIM_WIN_A = -2.10
SIM_WIN_B = 6.24
TARGET_WIN = {"easy": 0.70, "medium": 0.58, "hard": 0.45, "boss": 0.35}
FOLLOW = 0.96  # an opponent follows this share of the player's growth, so a better kit always pays
FOLLOW_AT = 322.0  # diamond, Protection III, Sharpness IV: here the targets hold exactly
FORM_LIMIT = 0.08
_REF_HIT = 9.0  # a typical blow, for what armour lets through
_HEALTH = 28.0
GEAR_GROWTH = 1.3

_PIECES = ("helmet", "chestplate", "leggings", "boots")
# material -> armour points per piece, toughness per piece, durability factor
_ARMOR = {
    "leather": ((1, 3, 2, 1), 0, 5), "copper": ((2, 4, 3, 1), 0, 11), "golden": ((2, 5, 3, 1), 0, 7),
    "chainmail": ((2, 5, 4, 1), 0, 15), "iron": ((2, 6, 5, 2), 0, 15), "turtle": ((2, 0, 0, 0), 0, 25),
    "diamond": ((3, 8, 6, 3), 2, 33), "netherite": ((3, 8, 6, 3), 3, 37),
}
_PIECE_DURABILITY = (11, 16, 15, 13)
_TOOL_DURABILITY = {"wooden": 59, "stone": 131, "copper": 190, "golden": 32, "iron": 250, "diamond": 1561, "netherite": 2031}
_DURABILITY = {"trident": 250, "mace": 500, "bow": 384, "crossbow": 465, "shield": 336}
# damage of a full blow and blows per second
_SWORD = {"wooden": 4, "golden": 4, "stone": 5, "copper": 5, "iron": 6, "diamond": 7, "netherite": 8}
_AXE = {"wooden": (7, 0.8), "golden": (7, 1.0), "stone": (9, 0.8), "copper": (9, 0.8), "iron": (9, 0.9), "diamond": (9, 1.0), "netherite": (10, 1.0)}
_SPEAR = {"wooden": (2, 1.5), "golden": (2, 1.05), "stone": (3, 1.3), "copper": (3, 1.2), "iron": (3, 1.05), "diamond": (4, 0.95), "netherite": (5, 0.87)}
# A mace lives from its fall damage; about what a wind charge smash every few seconds gives
_OTHER = {"trident": (9, 1.1), "mace": (14, 1.0)}

_TOKEN = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[{}]''')
_ID = re.compile(r'\bid:\s*"minecraft:([a-z0-9_]+)"')
_COUNT = re.compile(r"\bcount:\s*(\d+)")
_DAMAGE = re.compile(r'"minecraft:damage":\s*(\d+)')
_SLOT = re.compile(r"\bSlot:\s*(-?\d+)b")
_LEVEL = re.compile(r'"minecraft:([a-z_]+)":\s*(\d+)')


@dataclass
class Item:
    id: str
    count: int = 1
    damage: int = 0
    slot: int | None = None
    enchants: dict[str, int] = field(default_factory=dict)
    text: str = ""  # its data as the server wrote it

    @property
    def worn_out(self) -> bool:
        """Below 10% of its durability: it may break in this fight, so it does not count."""
        total = _max_durability(self.id)
        return total > 0 and self.damage > 0.9 * total


def _max_durability(item: str) -> int:
    if item in _DURABILITY:
        return _DURABILITY[item]
    material, _, kind = item.rpartition("_")
    if kind in _PIECES and material in _ARMOR:
        return _PIECE_DURABILITY[_PIECES.index(kind)] * _ARMOR[material][2]
    return _TOOL_DURABILITY.get(material, 0) if kind in {"sword", "axe", "spear"} else 0


def parse_items(nbt: str, depth: int) -> list[Item]:
    """The items of `equipment` (depth 2: a compound of slots) or `Inventory` (depth 1: a list). What lies inside a
    shulker box or bundle is not in use, so those are left out."""
    items: list[Item] = []
    level = start = 0
    for tok in _TOKEN.finditer(nbt or ""):
        if tok.group() == "{":
            level += 1
            if level == depth:
                start = tok.start()
        elif tok.group() == "}":
            if level == depth:
                text = nbt[start:tok.end()]
                if (m := _ID.search(text)) and "minecraft:container" not in text and "minecraft:bundle_contents" not in text:
                    count, damage, slot = _COUNT.search(text), _DAMAGE.search(text), _SLOT.search(text)
                    items.append(Item(
                        m[1], int(count[1]) if count else 1, int(damage[1]) if damage else 0, int(slot[1]) if slot else None,
                        {k: int(v) for k, v in _LEVEL.findall(text) if k != "damage"},
                        text,
                    ))
            level -= 1
    return items


def weapon_dps(item: str, enchants: dict[str, int], bonus: float = 0.0) -> float:
    """`bonus`: damage of the arm that swings it, above a player's."""
    material, _, kind = item.rpartition("_")
    if kind == "sword" and material in _SWORD:
        damage, speed = _SWORD[material], 1.6
    elif kind == "axe" and material in _AXE:
        damage, speed = _AXE[material]
    elif kind == "spear" and material in _SPEAR:
        damage, speed = _SPEAR[material]
    elif item in _OTHER:
        damage, speed = _OTHER[item]
    else:
        return 0.0
    sharp = enchants.get("sharpness", 0)
    fire = {0: 0.0, 1: 0.7}.get(enchants.get("fire_aspect", 0), 1.0)
    return (damage + bonus + (0.5 * sharp + 0.5 if sharp else 0.0)) * speed + fire


def let_through(hit: float, armor: float, toughness: float, protection: float) -> float:
    """Share of a blow that armour and Protection let through."""
    held = max(armor / 5.0, min(20.0, armor - hit / (2.0 + toughness / 4.0))) / 25.0
    return (1.0 - held) * (1.0 - min(20.0, protection) / 25.0)


def raw_power(dps: float, health: float, armor: float, toughness: float, protection: float) -> float:
    return math.sqrt(max(0.1, dps) * max(1.0, health) / let_through(_REF_HIT, armor, toughness, protection))


_UNIT = 100.0 / raw_power(6 * 1.6, _HEALTH, 15, 0, 0)


def power_of(dps: float, health: float, armor: float, toughness: float, protection: float) -> float:
    """raw_power on the scale where plain iron is 100."""
    return _UNIT * raw_power(dps, health, armor, toughness, protection)


def piece_points(material: str, piece: str) -> tuple[int, int]:
    """(armour, toughness) of one piece; an unknown material protects nothing."""
    points, tough, _ = _ARMOR.get(material, ((0, 0, 0, 0), 0, 0))
    return points[_PIECES.index(piece)], tough


_GRADES = {"leather": 0, "golden": 1, "copper": 1, "chainmail": 1, "turtle": 1, "iron": 2, "diamond": 3, "netherite": 4}


def with_own_chestplate(worn: list[Item], carried: list[Item]) -> list[Item]:
    """On the way he wears an Elytra; for a fight he puts on the chestplate he carries, so that one counts."""
    if not any(i.id == "elytra" for i in worn):
        return worn
    plates = [i for i in carried if i.id.endswith("_chestplate") and not i.worn_out]
    best = max(plates, key=lambda i: (_GRADES.get(i.id.rpartition("_")[0], 0), i.enchants.get("protection", 0)), default=None)
    return [best if i.id == "elytra" else i for i in worn] if best else worn


def armor_grade(worn: list[Item]) -> int:
    """What his armour looks like: 0 leather or none, 1 chainmail, 2 iron, 3 diamond, 4 netherite. Three pieces of a kind
    make it, or all the others beside an Elytra."""
    grades = {kind: _GRADES[material] for material, _, kind in (i.id.rpartition("_") for i in worn) if kind in _PIECES and material in _GRADES}
    if any(i.id == "elytra" for i in worn):
        grades.setdefault("chestplate", max(grades.values(), default=0))
    return sorted((grades.get(piece, 0) for piece in _PIECES), reverse=True)[2]


def kit_power(worn: list[Item], hotbar: list[Item]) -> float:
    """Power of a player's worn armour, shield and weapons."""
    armor = toughness = protection = 0.0
    for it in worn:
        material, _, kind = it.id.rpartition("_")
        if kind in _PIECES and material in _ARMOR and not it.worn_out:
            points, tough = piece_points(material, kind)
            armor += points
            toughness += tough
            protection += it.enchants.get("protection", 0)
    ready = [i for i in (*worn, *hotbar) if not i.worn_out]
    dps = max((weapon_dps(i.id, i.enchants) for i in ready), default=0.0) or 4.0  # bare fists: 1 damage, 4 times a second
    power = power_of(dps, _HEALTH, armor, toughness, protection)
    if not any(i.id == "shield" for i in ready):
        power *= 0.92
    if any(i.id in {"bow", "crossbow"} for i in ready) and any(i.id.endswith("arrow") for i in (*worn, *hotbar)):
        power *= 1.16
    return round(100.0 * (power / 100.0) ** GEAR_GROWTH, 1)


def win_chance(player_power: float, npc_power: float) -> float:
    return 1.0 / (1.0 + math.exp(-(SIM_WIN_A + SIM_WIN_B * math.log(player_power / npc_power))))


def ratio_for(win: float) -> float:
    """NPC power / player power at which a fair player wins this often."""
    return math.exp((SIM_WIN_A - math.log(win / (1.0 - win))) / SIM_WIN_B)


def npc_power(player_power: float, group: str, *, form: float = 0.0, nudge: float = 0.0, share: float = 1.0) -> float:
    """Power an opponent of this group needs. `form`: -8%..+8% for this meeting; `nudge`: slow correction; `share`: part of a squad."""
    follow = (player_power / FOLLOW_AT) ** (FOLLOW - 1.0)
    form = max(-FORM_LIMIT, min(FORM_LIMIT, form))
    return player_power * follow * ratio_for(TARGET_WIN[group]) * (1.0 + form) * (1.0 + nudge) * share
