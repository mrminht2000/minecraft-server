"""One-sided fights: which trick beat an NPC, who has heard of it, and what such a victory is worth.

The mod books every blow under the reason why the NPC could or could not hit back at that moment (`dmgByState`) and counts
the seconds of each (`states`). Running away while shooting, a shield, a totem or a mace dive happen while the NPC can hit
or chase: they are good play. A trick is damage from where it has no answer at all.
"""

from __future__ import annotations

from typing import Any, Iterable

ONE_SIDED = ("NO_PATH", "NO_LINE", "HELD", "TOO_FAR", "BUSY_WITH_MOB")
MIN_DAMAGE = 6.0
ONE_SIDED_DAMAGE = 0.60
CAN_HIT_TIME = 0.25

WEEK = 7 * 86400.0
GAME_DAY = 1200.0  # real seconds: news travels through a faction overnight
STRANGERS_AFTER = 2.5  # uses, counted with their age: three within a week or so


def judge(report: dict[str, Any]) -> tuple[str, bool]:
    """(main trick or "", is the fight a trick as a whole). Reports of an older mod say nothing about it: ("", False)."""
    damage = {str(k): float(v) for k, v in (report.get("dmgByState") or {}).items()}
    seconds = {str(k): float(v) for k, v in (report.get("states") or {}).items()}
    total, time = sum(damage.values()), sum(seconds.values())
    if total < MIN_DAMAGE or time <= 0:
        return "", False
    by_trick: dict[str, float] = {}
    for key, amount in damage.items():
        state = key.split(":", 1)[0]
        if state in ONE_SIDED:
            by_trick[state] = by_trick.get(state, 0.0) + amount
    if sum(by_trick.values()) < MIN_DAMAGE:
        return "", False
    main = max(by_trick, key=lambda k: by_trick[k])
    share = sum(by_trick.values()) / total
    return main, share > ONE_SIDED_DAMAGE and seconds.get("CAN_HIT", 0.0) / time < CAN_HIT_TIME


def known(rows: Iterable[tuple[str, str, str, float]], npc_id: str, faction: str, now: float) -> list[str]:
    """Tricks this NPC is ready for. rows = (trick, npc_id, faction, used_at) of one player; every use halves in weight each week.

    It remembers its own fights, its faction tells it after a game day, strangers only hear of what happens again and again.
    """
    own: dict[str, float] = {}
    told: dict[str, float] = {}
    everybody: dict[str, float] = {}
    for trick, by, by_faction, at in rows:
        age = max(0.0, now - at)
        weight = 0.5 ** (age / WEEK)
        everybody[trick] = everybody.get(trick, 0.0) + weight
        if by == npc_id:
            own[trick] = own.get(trick, 0.0) + weight
        if faction and by_faction == faction and age >= GAME_DAY:
            told[trick] = told.get(trick, 0.0) + weight
    return sorted(
        t for t in everybody
        if own.get(t, 0.0) >= 0.5 or told.get(t, 0.0) >= 0.5 or everybody[t] >= STRANGERS_AFTER
    )


def gear_share(uses_this_week: int) -> float:
    """What a victory by the same trick leaves of the gear: all of it the first time, half the second, then scraps only (0)."""
    return 1.0 if uses_this_week <= 1 else 0.5 if uses_this_week == 2 else 0.0
