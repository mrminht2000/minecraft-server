"""Validated worker configuration & pricing catalog (`personas/workers.yaml`, H0.6)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("mc1.workers")

_BUILTIN_DEFAULTS: dict[str, dict[str, int]] = {
    "mira": {"stacks_per_emerald": 54},
    "tomas": {"crops_per_emerald": 128, "animals_per_emerald": 16},
    "odette": {"fee_pct_default": 30, "fee_pct_trusted": 20, "fee_pct_sworn": 15},
    "dorin": {"blocks_per_emerald": 128, "caving_emeralds": 6},
    "kestrel": {
        "scout_hint_emeralds": 4,
        "explorer_map_emeralds": 10,
        "treasure_map_emeralds": 12,
        "map_fill_emeralds": 8,
        "guide_blocks_per_emerald": 500,
    },
    "bram": {
        "apprentice_blocks_per_emerald": 40,
        "journeyman_blocks_per_emerald": 25,
        "grandmaster_blocks_per_emerald": 14,
    },
}


_ODETTE_DEFAULT_TIERS: list[dict[str, int]] = [
    {"min_points": 0, "fee_pct": 30, "daily_cap": 32},
    {"min_points": 500, "fee_pct": 30, "daily_cap": 64},
    {"min_points": 2000, "fee_pct": 20, "daily_cap": 128},
    {"min_points": 8000, "fee_pct": 20, "daily_cap": 256},
    {"min_points": 25000, "fee_pct": 15, "daily_cap": 0},
]


def _validate_odette_tiers(raw_tiers: Any) -> list[dict[str, int]]:
    if not isinstance(raw_tiers, list) or not raw_tiers:
        log.warning("workers.yaml invalid odette.tiers (empty/not list) — using defaults")
        return [dict(t) for t in _ODETTE_DEFAULT_TIERS]
    out: list[dict[str, int]] = []
    prev_min = -1
    for i, item in enumerate(raw_tiers):
        if not isinstance(item, dict):
            log.warning("workers.yaml invalid odette.tiers[%d] — using defaults", i)
            return [dict(t) for t in _ODETTE_DEFAULT_TIERS]
        mp, fp, dc = item.get("min_points"), item.get("fee_pct"), item.get("daily_cap")
        if (
            isinstance(mp, bool) or not isinstance(mp, int)
            or isinstance(fp, bool) or not isinstance(fp, int)
            or isinstance(dc, bool) or not isinstance(dc, int)
            or (i == 0 and mp != 0)
            or (i > 0 and mp <= prev_min)
            or fp < 0 or fp > 90
            or dc < 0
        ):
            log.warning("workers.yaml invalid odette.tiers[%d]=%r — using defaults", i, item)
            return [dict(t) for t in _ODETTE_DEFAULT_TIERS]
        out.append({"min_points": mp, "fee_pct": fp, "daily_cap": dc})
        prev_min = mp
    return out


class WorkerConfigCatalog:
    """Loads, validates, formats quotes, and tracks price changes for H0-H6 workers."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.worker_types: dict[str, dict[str, Any]] = {}
        self.characters: dict[str, dict[str, Any]] = {}
        self.by_mc_name: dict[str, dict[str, Any]] = {}
        self.odette_cfg: dict[str, Any] = {}
        self.reload()

    def reload(self) -> list[str]:
        """Reload workers.yaml; returns list of worker_type keys whose prices changed."""
        prev_prices: dict[str, dict[str, int]] = {
            wt: dict(cfg.get("prices", {})) for wt, cfg in self.worker_types.items()
        }
        raw: dict[str, Any] = {}
        if self.path.is_file():
            loaded = yaml.safe_load(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        else:
            log.warning("workers.yaml missing at %s — using built-in defaults", self.path)

        raw_types = raw.get("worker_types") if isinstance(raw.get("worker_types"), dict) else {}
        new_types: dict[str, dict[str, Any]] = {}
        changed_types: list[str] = []

        for wt, builtins in _BUILTIN_DEFAULTS.items():
            entry = raw_types.get(wt) if isinstance(raw_types.get(wt), dict) else {}
            entry_defaults = entry.get("defaults") if isinstance(entry.get("defaults"), dict) else {}
            raw_prices = entry.get("prices") if isinstance(entry.get("prices"), dict) else {}
            valid_prices: dict[str, int] = {}
            for field_name, builtin_val in builtins.items():
                fallback_val = builtin_val
                dv = entry_defaults.get(field_name)
                if isinstance(dv, int) and not isinstance(dv, bool) and dv >= 1:
                    fallback_val = dv
                val = raw_prices.get(field_name)
                if val is None:
                    log.warning("workers.yaml missing field %s.prices.%s — using default %d", wt, field_name, fallback_val)
                    valid_prices[field_name] = fallback_val
                elif isinstance(val, bool) or not isinstance(val, int) or val < 1:
                    log.warning(
                        "workers.yaml invalid field %s.prices.%s=%r (must be int >= 1) — using default %d",
                        wt, field_name, val, fallback_val,
                    )
                    valid_prices[field_name] = fallback_val
                else:
                    valid_prices[field_name] = val
            new_types[wt] = {
                "hired_from": str(entry.get("hired_from", "")),
                "prices": valid_prices,
            }
            if wt in prev_prices and prev_prices[wt] != valid_prices:
                changed_types.append(wt)

        raw_chars = raw.get("characters") if isinstance(raw.get("characters"), list) else []
        new_chars: dict[str, dict[str, Any]] = {}
        new_by_mc: dict[str, dict[str, Any]] = {}
        for ch in raw_chars:
            if not isinstance(ch, dict):
                continue
            cid = str(ch.get("id", "")).strip().lower()
            mc_name = str(ch.get("mc_name", "")).strip()
            if not cid or not mc_name:
                continue
            new_chars[cid] = dict(ch)
            new_by_mc[mc_name.lower()] = dict(ch)

        od_raw = raw_types.get("odette") if isinstance(raw_types.get("odette"), dict) else {}
        tiers_raw = od_raw.get("tiers")
        valid_tiers = _validate_odette_tiers(tiers_raw) if tiers_raw is not None else [dict(t) for t in _ODETTE_DEFAULT_TIERS]

        def _od_int(k: str, default: int, lo: int, hi: int) -> int:
            v = od_raw.get(k)
            if v is None:
                return default
            if isinstance(v, bool) or not isinstance(v, int) or v < lo or v > hi:
                log.warning("workers.yaml invalid odette.%s=%r — using default %d", k, v, default)
                return default
            return v

        self.odette_cfg = {
            "encounter_chance_pct": _od_int("encounter_chance_pct", 10, 0, 100),
            "decline_cooldown_days": _od_int("decline_cooldown_days", 3, 1, 30),
            "ignore_cooldown_days": _od_int("ignore_cooldown_days", 1, 1, 30),
            "max_price_pct": _od_int("max_price_pct", 150, 100, 500),
            "max_villagers": _od_int("max_villagers", 40, 1, 200),
            "daily_quests": self._validate_daily_quests(od_raw.get("daily_quests")),
            "tiers": valid_tiers,
        }
        self.worker_types = new_types
        self.characters = new_chars
        self.by_mc_name = new_by_mc
        return changed_types

    @staticmethod
    def _validate_daily_quests(raw: Any) -> dict[str, Any]:
        cfg = raw if isinstance(raw, dict) else {}
        out: dict[str, Any] = {"enabled": cfg.get("enabled") is not False}
        for key, default in (("deliver_count", 32), ("villager_trades_count", 5), ("market_guard_kills", 8)):
            val = cfg.get(key, default)
            if isinstance(val, bool) or not isinstance(val, int) or not 1 <= val <= 200:
                log.warning("workers.yaml invalid odette.daily_quests.%s=%r — using default %d", key, val, default)
                val = default
            out[key] = val
        return out

    def get_price(self, worker_type: str, field_name: str, default: int = 1) -> int:
        wt = self.worker_types.get(worker_type.lower())
        if not wt:
            return default
        return int(wt.get("prices", {}).get(field_name, default))

    def get_odette_tiers(self) -> list[dict[str, int]]:
        tiers = self.odette_cfg.get("tiers") if isinstance(self.odette_cfg, dict) else None
        if isinstance(tiers, list) and tiers:
            return [dict(t) for t in tiers]
        return [dict(t) for t in _ODETTE_DEFAULT_TIERS]

    def to_odette_synccfg_str(self) -> str:
        c = self.odette_cfg or {}
        tiers = self.get_odette_tiers()
        tiers_s = ",".join(f"{t['min_points']}:{t['fee_pct']}:{t['daily_cap']}" for t in tiers)
        return (
            f"chance={int(c.get('encounter_chance_pct', 10))} "
            f"declineDays={int(c.get('decline_cooldown_days', 3))} "
            f"ignoreDays={int(c.get('ignore_cooldown_days', 1))} "
            f"maxPrice={int(c.get('max_price_pct', 150))} "
            f"maxVillagers={int(c.get('max_villagers', 40))} "
            f"tiers={tiers_s}"
        )

    def to_java_sync_json(self) -> str:
        # The caving fee is quoted and sent with each trip: as a rate here it would be announced as a changed wage.
        payload = {wt: {k: v for k, v in cfg["prices"].items() if k != "caving_emeralds"} for wt, cfg in self.worker_types.items()}
        return json.dumps(payload, separators=(",", ":"), sort_keys=True)

    def to_dorin_synccfg_str(self) -> str:
        bpe = self.get_price("dorin", "blocks_per_emerald", 128)
        return f"bpe={max(1, int(bpe))}"
