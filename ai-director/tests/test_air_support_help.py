"""Help text only: activation/identity are authoritative Java connection checks."""
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock
from src.world_director import WorldDirector


class AirSupportHelpTest(IsolatedAsyncioTestCase):
    async def test_exact_profile_receives_install_hint(self):
        director = SimpleNamespace(
            messages=SimpleNamespace(lines=lambda _: ["NPC guide"]),
            rcon=SimpleNamespace(send_lines=AsyncMock(), system_notice=AsyncMock()),
            settings=SimpleNamespace(ops_users=[]),
        )
        await WorldDirector._send_help(director, "MoonGrumKnight")
        director.rcon.system_notice.assert_awaited_once()
        text = director.rcon.system_notice.call_args.args[1]
        self.assertIn("!airsupport [status|cancel]", text)
        self.assertIn("client companion + resource pack", text)

    async def test_unrelated_and_different_case_help_unchanged(self):
        for player in ("OtherPlayer", "moongrumknight"):
            director = SimpleNamespace(
                messages=SimpleNamespace(lines=lambda _: ["NPC guide"]),
                rcon=SimpleNamespace(send_lines=AsyncMock(), system_notice=AsyncMock()),
                settings=SimpleNamespace(ops_users=[]),
            )
            await WorldDirector._send_help(director, player)
            director.rcon.send_lines.assert_awaited_once_with(player, ["NPC guide"])
            director.rcon.system_notice.assert_not_awaited()
