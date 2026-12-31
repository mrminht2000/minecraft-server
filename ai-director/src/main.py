"""Entrypoint for MC1 Living World AI Director."""

from __future__ import annotations

import asyncio
import logging
import signal
import sys

from .config import load_settings
from .llm_brain import LLMBrain
from .log_watcher import MinecraftLogWatcher
from .memory_store import MemoryStore
from .rcon_client import AsyncRconClient
from .world_director import WorldDirector


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )


async def run() -> None:
    configure_logging()
    log = logging.getLogger("mc1.main")
    settings = load_settings()

    if not settings.ai_enabled:
        log.info("AI_DIRECTOR_ENABLED=false; sleeping indefinitely.")
        await asyncio.Event().wait()
        return

    memory = MemoryStore(settings.db_path)
    await memory.init()

    rcon = AsyncRconClient(
        host=settings.rcon_host,
        port=settings.rcon_port,
        password=settings.rcon_password,
    )
    brain = LLMBrain(settings)
    director = WorldDirector(settings, rcon, memory, brain)
    watcher = MinecraftLogWatcher(settings.mc_log_path, director.handle_log_event, rcon)

    loop = asyncio.get_running_loop()

    def _request_shutdown() -> None:
        log.info("Shutdown signal received; stopping AI Director gracefully...")
        watcher.stop()
        director.stop()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _request_shutdown)
        except NotImplementedError:
            pass

    log.info(
        "MC1 Living World AI Director started | model=%s | roaming_max=%d | personas=%d",
        settings.mllm_model,
        settings.roaming_max_active,
        1 + len(director.roaming_cfgs) + len(director.role_cfgs),
    )

    await director.startup_cleanup()

    try:
        await asyncio.gather(
            watcher.run(),
            director.run_director_loop(),
        )
    finally:
        await director.dismiss_god(silent=True)
        await rcon.close()
        await memory.close()
        log.info("MC1 AI Director stopped cleanly.")


if __name__ == "__main__":
    asyncio.run(run())
