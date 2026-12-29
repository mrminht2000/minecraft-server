"""Odette brings villagers somewhere else: what the player says, the price, and what she reports.

The player points at villagers and places with the Surveyor's Wand; the mod shows both and keeps the choice and the work
(VillagerMoveManager). Here words become begin, ready or cancel, and nothing moves before a yes to the price.
"""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING

from .worker_chat import _clean, is_asking, is_consent, is_declining, is_polite_request, mentions, strip_tags
from .worker_desk import WorkerUnreachable, parse_record

if TYPE_CHECKING:
    from .world_director import WorldDirector

CHOICE_SEC = 900.0  # VillagerMovePolicy.CHOICE_TICKS
_MOVES = ("move", "bring", "take", "carry", "transport", "relocate", "transfer", "lead", "chuyển", "di chuyển", "đưa", "dời", "mang", "dẫn")
_FOLK = ("villager", "villagers", "village folk", "dân làng", "dân", "con dân")
_READY = re.compile(
    r"(?:(?:ok|okay|yes|now|please|all|i m|im|we re|that s|thats|toi|da|chon|dat|roi|thi)\s+)*"
    r"(?:ready|done|finished|all|it|go(?: ahead)?|start|begin|move (?:them|him|her|it|all)|bring (?:them|him|her|it)|"
    r"xong(?: het)?|du roi|bat dau|chuyen(?: ho| no| chung)?(?: di)?|dua(?: ho| no| chung)?(?: di)?|di thoi)"
    r"(?:\s+(?:now|please|roi|di|nhe|nha|luon|ngay|thoi))*"
)
_CANCEL = re.compile(r"\b(?:cancel|never mind|forget it|stop|abort|huy|thoi khoi|bo di|dung lai|khong chuyen nua)\b")


def parse_villager_order(message: str, choosing: bool) -> str:
    """begin | price | ready | cancel, or "". Without an open choice only the first two can be meant."""
    text = strip_tags(message)
    plain = _clean(text)
    about = mentions(text, *_MOVES) and mentions(text, *_FOLK) and not mentions(text, "to me about", "sell", "bán")
    if choosing:
        if _CANCEL.search(plain):
            return "cancel"
        if _READY.fullmatch(plain) or is_consent(text):
            return "ready"
    if not about or (is_declining(text) and not is_polite_request(text)):
        return ""
    return "price" if is_asking(text) and not is_polite_request(text) else "begin"


class VillagerDeskMixin:
    """Mixed into WorldDirector beside the worker desk, whose helpers it uses."""

    async def _villager_turn(self: WorldDirector, p: str, cid: str, text: str) -> str:
        """The answer to anything about moving villagers, or "" when the message is about something else."""
        since = self._villager_choices.get(p.lower(), 0.0)
        order = parse_villager_order(text, time.time() - since < CHOICE_SEC)
        if not order:
            return ""
        if order == "price":
            return self._wmsg("villagers_price")
        if order == "begin":
            await self._worker_cmd(f"humanai odette move begin {cid} {p}")
            self._villager_choices[p.lower()] = time.time()
            wand = await self._give_surveyor_wand(p)
            return f"{wand} {self._wmsg('villagers_begin')}".strip()
        if order == "cancel":
            self._villager_choices.pop(p.lower(), None)
            await self._worker_cmd(f"humanai odette move cancel {cid} {p}")
            return self._wmsg("villagers_cancelled")
        st = parse_record(await self._worker_cmd(f"humanai odette move quote {cid} {p}"))
        count, placed = int(st.get("n", 0)), int(st.get("placed", 0))
        if not count:
            return self._wmsg("villagers_none")
        if placed < count:
            return self._wmsg("villagers_no_place", count=count - placed)
        cost = int(st["fee"])
        self._arm_worker_confirm(p, "odette", "villagers", cost=cost, count=count)
        asks = self._wmsg("villagers_ask", count=count, cost=cost)
        return f"{asks}\n{self._wmsg('villagers_untraded')}" if int(st.get("untraded", 0)) else asks

    async def _villagers_go(self: WorldDirector, p: str, cid: str, cost: int) -> str:
        """After the yes. The mod takes the choice as it is now, and only for the price that was named."""
        if refusal := await self._pay_and_start(p, cost, f"humanai odette move start {cid} {p} {cost}", "villagers", "odette"):
            return refusal
        self._villager_choices.pop(p.lower(), None)
        return self._wmsg("villagers_going")

    async def _handle_villager_event(self: WorldDirector, player: str, wid: str, args: str) -> None:
        """ "moved=3 failed=1 refund=5": told now, or at the next login."""
        res = parse_record(args)
        failed = int(res.get("failed", 0))
        line = self._wmsg("villagers_some" if failed else "villagers_done", count=res.get("moved", "0"), failed=failed, refund=res.get("refund", "0"))
        if player in self.online_players:
            await self._worker_say(player, wid, line)
        else:
            await self.memory.set_kv(f"villager_news:{player.lower()}", line)

    async def _tell_villager_news(self: WorldDirector, p: str) -> None:
        if news := await self.memory.get_kv(f"villager_news:{p.lower()}"):
            await self.memory.set_kv(f"villager_news:{p.lower()}", None)
            await self._worker_say(p, "odette", news)


__all__ = ["VillagerDeskMixin", "WorkerUnreachable", "parse_villager_order"]
