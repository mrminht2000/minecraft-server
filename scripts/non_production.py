"""Shared start-up guard: the live test scripts kill containers and items, so they must never meet production."""

from __future__ import annotations

import argparse

PRODUCTION_CONTAINER = "minecraft-server-k9wwdh"


def parse_args(ap: argparse.ArgumentParser) -> argparse.Namespace:
    """Parse the arguments, or exit unless this is a confirmed, local, isolated server."""
    ap.add_argument("--confirm-non-production", action="store_true")
    args = ap.parse_args()
    container = str(getattr(args, "container", "") or "")
    if not args.confirm_non_production:
        ap.error("pass --confirm-non-production")
    if args.host != "127.0.0.1":
        ap.error("only an isolated server on 127.0.0.1 is allowed")
    if PRODUCTION_CONTAINER in container or container == "mc-1":
        ap.error("target container appears to be production")
    return args
