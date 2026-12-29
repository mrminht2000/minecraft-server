"""Bram's catalogue on the director's side: who asks for it, and what he looks for.

The mod makes the book (BlueprintCatalog). It knows the designs, Bram's own discount and the pictures; only the discount
of Cedric's friends is told to it from here.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .worker_chat import _clean, strip_tags

if TYPE_CHECKING:
    from .world_director import WorldDirector

_ASKED_FOR = re.compile(
    r"\b(?:catalog(?:ue)?|folio|blueprints?|designs?|ban ve|mau nha)\s+(?:(?:for|of|with|about|named|called|like|ve|co|ten|kieu|loai|cho|is|in it|a|an|the|please|di|nhe|nha)\s+)*([a-z0-9 ]+)$"
)
_NO_NAMES = {
    "please", "now", "list", "book", "again", "here", "me", "us", "you", "have", "do", "are", "there", "can", "build", "all", "for", "my", "your", "and", "new",
    "di", "nhe", "nha", "nao", "gi", "cho", "toi", "minh", "ta", "cua", "ban", "em", "anh", "voi", "xem", "duoc", "co", "la", "nay", "do", "hien", "moi", "khong", "thoi", "lai",
}


def catalog_filter(message: str) -> str:
    """ "catalog castle", "bản vẽ lâu đài tower": the words after it that may be a name; "" for the whole catalogue."""
    m = _ASKED_FOR.search(_clean(strip_tags(message)))
    words = m[1].split() if m else []
    return " ".join(words) if words and len(words) <= 4 and not set(words) & _NO_NAMES else ""


class CatalogDeskMixin:
    """Mixed into WorldDirector."""

    async def _give_catalog(self: WorldDirector, p: str, message: str) -> str:
        """Hands over the book and says so; "" when the server mod has none (then he reads out his list)."""
        wanted = catalog_filter(message)
        cmd = f"humanai builder catalog {p} {await self._cedric_discount(p)} {wanted}".strip()
        m = re.match(r"CATALOG (given|held|none) n=(\d+) shown=(\d+)", await self.rcon.command(cmd) or "")
        if not m:
            return ""
        if m[1] == "none":
            return self._msg("catalog_none", name=wanted, count=m[2])
        if wanted:
            return self._msg("catalog_filtered", name=wanted, count=m[3])
        return self._msg(f"catalog_{m[1]}", count=m[2])
