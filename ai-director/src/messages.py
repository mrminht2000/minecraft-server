"""Concise Fantasy message catalog backed by `personas/messages.yaml` (HT.1 / HT.2). Always English."""

from __future__ import annotations

import logging
import random
import re
from pathlib import Path
from typing import Any, Callable

import yaml

log = logging.getLogger("mc1.messages")

_ONE = re.compile(r"(?<![\w.,-])1 (Emerald|block|stack|crop|item|minute|piece|animal|turn|chest)s\b")


def _fill(template: str, where: str, values: dict[str, Any]) -> str:
    try:
        return template.format(**values)
    except KeyError as exc:
        log.warning("Missing placeholder %s in %s", exc, where)
        return template


class MessageCatalog:
    """Loads `messages.yaml`. A message is one text or a list of variants."""

    def __init__(self, raw: dict[str, Any]) -> None:
        self.messages: dict[str, str | list[str]] = dict(raw.get("messages") or {})
        self.weaknesses: dict[str, str] = dict(raw.get("weaknesses") or {})
        self.welcome_new: list[str] = list(raw.get("welcome_new") or [])
        self.guide_lines: list[str] = list(raw.get("guide_lines") or [])
        self.banned_bark_words: list[str] = [str(w).lower() for w in (raw.get("banned_bark_words") or [])]

    @classmethod
    def load(cls, path: Path) -> "MessageCatalog":
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:  # noqa: BLE001
            log.warning("Failed to load messages catalog %s (%s); using empty catalog.", path, exc)
            data = {}
        return cls(data)

    def format(self, key: str, *, picker: Callable[[str, list[str]], str] | None = None, **kwargs: Any) -> str:
        entry = self.messages.get(key) or []
        variants = [entry] if isinstance(entry, str) else [str(v) for v in entry if str(v)]
        if not variants:
            log.warning("Missing message key %r in messages.yaml", key)
            return key.replace("_", " ").capitalize()
        template = picker(f"msg:{key}", variants) if picker is not None else random.choice(variants)
        return _ONE.sub(r"1 \1", _fill(template, f"message {key!r}", kwargs))

    def lines(self, section: str, **kwargs: Any) -> list[str]:
        raw = self.welcome_new if section == "welcome_new" else self.guide_lines
        return [_fill(str(ln), f"section {section!r}", kwargs) for ln in raw]

    def weakness_phrase(self, code: str | None) -> str:
        key = str(code or "").strip().lower()
        return str(self.weaknesses.get(key) or key)
