"""Localized concise Fantasy message catalog backed by `personas/messages.yaml` (HT.1 / HT.2)."""

from __future__ import annotations

import logging
import random
from pathlib import Path
from typing import Any, Callable

import yaml

log = logging.getLogger("mc1.messages")


def _normalize_lang(lang: str | None) -> str:
    return "vi" if str(lang or "").strip().lower() == "vi" else "en"


class MessageCatalog:
    """Loads `messages.yaml`, formats EN/VI notices safely, and falls back to EN with WARNING."""

    def __init__(
        self,
        raw: dict[str, Any],
        default_lang: str = "en",
    ) -> None:
        self.default_lang = _normalize_lang(default_lang)
        self.messages: dict[str, dict[str, Any]] = dict(raw.get("messages") or {})
        self.weaknesses: dict[str, dict[str, str]] = dict(raw.get("weaknesses") or {})
        self.welcome_new: dict[str, list[str]] = dict(raw.get("welcome_new") or {})
        self.guide_lines: dict[str, list[str]] = dict(raw.get("guide_lines") or {})
        raw_banned = raw.get("banned_bark_words") or {}
        self.banned_bark_words: dict[str, list[str]] = {
            "en": [str(w).lower() for w in (raw_banned.get("en") or [])],
            "vi": [str(w).lower() for w in (raw_banned.get("vi") or [])],
        }

    @classmethod
    def load(cls, path: Path, default_lang: str = "en") -> "MessageCatalog":
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception as exc:  # noqa: BLE001
            log.warning("Failed to load messages catalog %s (%s); using empty catalog.", path, exc)
            data = {}
        return cls(data, default_lang=default_lang)

    def _eff_lang(self, lang: str | None) -> str:
        return self.default_lang if lang is None else _normalize_lang(lang)

    def format(
        self,
        key: str,
        *,
        lang: str | None = None,
        picker: Callable[[str, list[str]], str] | None = None,
        **kwargs: Any,
    ) -> str:
        eff = self._eff_lang(lang)
        entry = self.messages.get(key)
        if not entry:
            log.warning("Missing message key %r in messages.yaml", key)
            return key.replace("_", " ").capitalize()

        chosen_lang = eff
        val = entry.get(chosen_lang)
        if not val and chosen_lang != "en":
            log.warning("Missing '%s' translation for message key %r; falling back to 'en'.", chosen_lang, key)
            chosen_lang = "en"
            val = entry.get("en")
        if not val:
            log.warning("Missing 'en' template for message key %r", key)
            return key.replace("_", " ").capitalize()

        variants = [val] if isinstance(val, str) else [str(v) for v in val if str(v)]
        if not variants:
            log.warning("Empty variant list for message key %r (%s)", key, chosen_lang)
            return key.replace("_", " ").capitalize()

        tmpl = picker(f"msg:{key}:{chosen_lang}", variants) if picker is not None else random.choice(variants)
        try:
            return tmpl.format(**kwargs)
        except KeyError as exc:
            log.warning("Missing placeholder %s for message key %r (%s); falling back safely.", exc, key, chosen_lang)
            if chosen_lang != "en" and entry.get("en"):
                en_val = entry["en"]
                en_tmpl = en_val[0] if isinstance(en_val, list) else str(en_val)
                try:
                    return en_tmpl.format(**kwargs)
                except KeyError:
                    return en_tmpl
            return tmpl

    def lines(self, section: str, *, lang: str | None = None, **kwargs: Any) -> list[str]:
        eff = self._eff_lang(lang)
        mapping = self.welcome_new if section == "welcome_new" else self.guide_lines
        raw_lines = mapping.get(eff) or mapping.get("en") or []
        if not mapping.get(eff) and eff != "en":
            log.warning("Missing '%s' lines for section %r; falling back to 'en'.", eff, section)
        out: list[str] = []
        for ln in raw_lines:
            try:
                out.append(str(ln).format(**kwargs))
            except KeyError as exc:
                log.warning("Missing placeholder %s in section %r (%s)", exc, section, eff)
                out.append(str(ln))
        return out

    def weakness_phrase(self, code: str | None, lang: str | None = None) -> str:
        if not code:
            return ""
        eff = self._eff_lang(lang)
        entry = self.weaknesses.get(str(code).strip().lower())
        if not entry:
            return str(code).strip().lower()
        phrase = entry.get(eff) or entry.get("en")
        if not phrase:
            return str(code).strip().lower()
        return str(phrase)
