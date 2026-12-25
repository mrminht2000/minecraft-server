"""HT.3 tests: combat bark YAML audit, log parsing, rate limits, non-blocking dispatch, and silence gates."""

from __future__ import annotations

import json
import re
import tempfile
import time
import unittest
from pathlib import Path

import yaml

from tests.fakes import FakeRcon, PERSONAS_DIR, default_rcon_replies, make_director


CUE_CODES = (
    "KITED",
    "FLEEING",
    "RETURNED",
    "HIGH_GROUND",
    "HIDING",
    "TRAPPED",
    "SHIELDED",
    "PLAYER_HEALS",
    "BIG_HIT",
    "COMBO",
    "NPC_LOW",
    "ALLY_DOWN",
    "LONG_FIGHT",
)

ARCHETYPES = ("rogue", "knight", "archer", "magic", "eldritch", "miniboss", "boss")

FORBIDDEN_VI_PRONOUN_RE = re.compile(r"(?<!\w)(hắn|ả)(?!\w)", re.IGNORECASE)
FORBIDDEN_STAT_RE = re.compile(r"%|\d|\bHP\b|\bArmor\b|Lv\.|\bRank\s*\d|\bTier\s*\d", re.IGNORECASE)


class TestPhaseHtBarks(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._td.name)

    def tearDown(self) -> None:
        self._td.cleanup()

    def test_roaming_yaml_combat_lines_audit(self) -> None:
        from src.messages import MessageCatalog

        cat = MessageCatalog.load(PERSONAS_DIR / "messages.yaml", default_lang="en")
        data = yaml.safe_load((PERSONAS_DIR / "roaming_npcs.yaml").read_text(encoding="utf-8"))
        archetypes = data.get("combat_bark_archetypes") or {}

        for arch in ARCHETYPES:
            self.assertIn(arch, archetypes, f"Missing combat_bark_archetypes.{arch}")
            for code in CUE_CODES:
                self.assertIn(code, archetypes[arch], f"Missing {arch}.{code}")
                min_lines = 4 if code in {"KITED", "FLEEING"} else 2
                for lang in ("en", "vi"):
                    lines = archetypes[arch][code].get(lang) or []
                    self.assertGreaterEqual(
                        len(lines),
                        min_lines,
                        f"{arch}.{code}.{lang} needs >= {min_lines} lines, got {len(lines)}",
                    )
                    banned = set(cat.banned_bark_words.get(lang, []))
                    for ln in lines:
                        rendered = ln.replace("{player}", "").strip()
                        self.assertLessEqual(
                            len(rendered),
                            80,
                            f"{arch}.{code}.{lang} >80 chars ({len(rendered)}): {ln!r}",
                        )
                        self.assertIsNone(FORBIDDEN_STAT_RE.search(rendered), f"Stat/digit in {arch}.{code}.{lang}: {ln!r}")
                        if lang == "vi":
                            self.assertIsNone(FORBIDDEN_VI_PRONOUN_RE.search(ln), f"Forbidden VI pronoun in {arch}.{code}: {ln!r}")
                        low_ln = ln.lower()
                        for bw in banned:
                            if bw in {"hắn", "ả"} and lang == "en":
                                continue
                            self.assertIsNone(
                                re.search(rf"(?<!\w){re.escape(bw)}(?!\w)", low_ln),
                                f"Banned word {bw!r} in {ln!r}",
                            )

        # Audit any per-NPC bespoke combat_lines overrides too
        for npc in data.get("npcs") or []:
            cl = npc.get("combat_lines")
            if not cl:
                continue
            for code, langs in cl.items():
                self.assertIn(code, CUE_CODES, f"{npc['id']}.combat_lines invalid code {code}")
                for lang, lines in langs.items():
                    self.assertIn(lang, {"en", "vi"})
                    for ln in lines:
                        rendered = ln.replace("{player}", "").strip()
                        self.assertLessEqual(len(rendered), 80, f"{npc['id']}.{code}.{lang} >80 chars: {ln!r}")
                        self.assertIsNone(FORBIDDEN_STAT_RE.search(rendered), f"Stat/digit in {npc['id']}.{code}.{lang}: {ln!r}")
                        if lang == "vi":
                            self.assertIsNone(FORBIDDEN_VI_PRONOUN_RE.search(ln), f"Forbidden VI pronoun in {npc['id']}.{code}: {ln!r}")

    async def test_log_watcher_parses_combat_cue_and_snapshot(self) -> None:
        from src.log_watcher import LogEvent, MinecraftLogWatcher

        events: list[LogEvent] = []

        async def _capture(ev: LogEvent) -> None:
            events.append(ev)

        watcher = MinecraftLogWatcher(self.tmp_dir / "latest.log", _capture)
        await watcher._handle_line("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] COMBAT_CUE Riven P01 KITED")
        await watcher._handle_line(
            '[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] COMBAT_SNAPSHOT {"bot":"Riven","player":"P01","duration":10.0}'
        )
        await watcher._handle_line("[12:00:00] [Server thread/INFO]: [MC1-HUMAN-AI] UNKNOWN_FUTURE_EVENT foo bar")

        self.assertEqual(len(events), 2)
        self.assertEqual(events[0].kind, "combat_cue")
        self.assertEqual(events[0].player, "P01")
        self.assertEqual(events[0].text, "Riven|KITED")
        self.assertEqual(events[1].kind, "combat_snapshot")
        self.assertEqual(json.loads(events[1].text)["bot"], "Riven")

    async def test_ht6_non_repeat_last_two_and_ht8_chat_silence(self) -> None:
        from src.world_director import ActiveRoamingNpc

        rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=rcon)
        try:
            director.online_players = {"P01"}
            director.player_positions["P01"] = (0.0, 70.0, 0.0, "minecraft:overworld")
            director.active_roaming["riven"] = ActiveRoamingNpc(
                npc_id="riven",
                mc_name="Riven",
                display_name="Riven Nightstalker",
                tag="mc1_roam_riven",
                dimension="minecraft:overworld",
                tier=2,
                is_bandit=True,
                stance="hostile",
                spawned_at=1.0,
                last_interaction=1.0,
                x=6.0,
                y=70.0,
                z=0.0,
            )

            # HT-6: 12 consecutive KITED barks -> never repeats either of last 2 lines
            spoken: list[str] = []
            for _ in range(12):
                line = await director.combat_barks.dispatch_cue(
                    bot_name="Riven",
                    player="P01",
                    cue_code="KITED",
                    active=director.active_roaming["riven"],
                    cfg=director.roaming_cfgs["riven"],
                    player_pos=director.player_positions["P01"],
                    is_afk=False,
                    now=time.time(),
                )
                self.assertIsNotNone(line)
                assert line is not None
                if len(spoken) >= 2:
                    self.assertNotIn(line, spoken[-2:], f"Repeated one of last 2 lines: {line!r} in {spoken[-2:]}")
                elif len(spoken) == 1:
                    self.assertNotEqual(line, spoken[-1])
                spoken.append(line)

            # HT-8: Chat quiet window (10s)
            now = time.time()
            director.combat_barks.note_player_npc_chat("P01", now)
            suppressed = await director.combat_barks.dispatch_cue(
                bot_name="Riven",
                player="P01",
                cue_code="SHIELDED",
                active=director.active_roaming["riven"],
                cfg=director.roaming_cfgs["riven"],
                player_pos=director.player_positions["P01"],
                is_afk=False,
                now=now + 5.0,
            )
            self.assertIsNone(suppressed)
            after_quiet = await director.combat_barks.dispatch_cue(
                bot_name="Riven",
                player="P01",
                cue_code="SHIELDED",
                active=director.active_roaming["riven"],
                cfg=director.roaming_cfgs["riven"],
                player_pos=director.player_positions["P01"],
                is_afk=False,
                now=now + 10.5,
            )
            self.assertIsNotNone(after_quiet)

            # Zero side effects on conversations / memories / relationship grudge/trust
            turns = await mem.get_recent_turns("riven", "P01", limit=10)
            self.assertEqual(turns, [])
            rel = await mem.get_relationship("riven", "P01")
            self.assertEqual(rel["interactions"], 0)
            self.assertEqual(rel["grudge_score"], 0)
            self.assertEqual(director.active_roaming["riven"].stance, "hostile")
        finally:
            await mem.close()

    async def test_ht9_slow_rcon_drops_at_2s_and_ht10_afk_and_distance_and_flag(self) -> None:
        from src.world_director import ActiveRoamingNpc

        # HT-9: slow RCON (3.0s) must time out & drop cleanly at ~2.0s
        slow_rcon = FakeRcon(latency=3.0, replies=default_rcon_replies(players=["P01"]))
        director, mem, _, _ = await make_director(self.tmp_dir, rcon=slow_rcon)
        try:
            director.online_players = {"P01"}
            director.player_positions["P01"] = (0.0, 70.0, 0.0, "minecraft:overworld")
            act = ActiveRoamingNpc(
                npc_id="garrett",
                mc_name="Garrett",
                display_name="Garrett the Cutpurse",
                tag="mc1_roam_garrett",
                dimension="minecraft:overworld",
                tier=1,
                is_bandit=True,
                stance="hostile",
                spawned_at=1.0,
                last_interaction=1.0,
                x=6.0,
                y=70.0,
                z=0.0,
            )
            director.active_roaming["garrett"] = act
            t0 = time.monotonic()
            res = await director.combat_barks.dispatch_cue(
                bot_name="Garrett",
                player="P01",
                cue_code="KITED",
                active=act,
                cfg=director.roaming_cfgs["garrett"],
                player_pos=director.player_positions["P01"],
                is_afk=False,
                now=time.time(),
            )
            elapsed = time.monotonic() - t0
            self.assertIsNone(res, "3s RCON stall must drop bark at 2s timeout")
            self.assertLess(elapsed, 2.6, f"Expected ~2.0s timeout, took {elapsed:.2f}s")

            # HT-10: AFK player -> silent
            fast_rcon = FakeRcon(replies=default_rcon_replies(players=["P01"]))
            director.combat_barks.rcon = fast_rcon
            director.rcon = fast_rcon
            self.assertIsNone(
                await director.combat_barks.dispatch_cue(
                    bot_name="Garrett",
                    player="P01",
                    cue_code="KITED",
                    active=act,
                    cfg=director.roaming_cfgs["garrett"],
                    player_pos=director.player_positions["P01"],
                    is_afk=True,
                    now=time.time(),
                )
            )
            self.assertEqual(fast_rcon.log, [])

            # Distance 50m -> target still receives private tellraw (<= 64m)
            fast_rcon.log.clear()
            line_50 = await director.combat_barks.dispatch_cue(
                bot_name="Garrett",
                player="P01",
                cue_code="FLEEING",
                active=act,
                cfg=director.roaming_cfgs["garrett"],
                player_pos=(56.0, 70.0, 0.0, "minecraft:overworld"),
                is_afk=False,
                now=time.time(),
            )
            self.assertIsNotNone(line_50)
            self.assertTrue(any(c.startswith("tellraw P01 ") for c in fast_rcon.log), fast_rcon.log)

            # Distance 70m -> dropped (> 64m)
            fast_rcon.log.clear()
            line_70 = await director.combat_barks.dispatch_cue(
                bot_name="Garrett",
                player="P01",
                cue_code="FLEEING",
                active=act,
                cfg=director.roaming_cfgs["garrett"],
                player_pos=(76.0, 70.0, 0.0, "minecraft:overworld"),
                is_afk=False,
                now=time.time(),
            )
            self.assertIsNone(line_70)
            self.assertEqual(fast_rcon.log, [])

            # MC1_COMBAT_BARKS=false -> silent
            director.combat_barks.enabled = False
            self.assertIsNone(
                await director.combat_barks.dispatch_cue(
                    bot_name="Garrett",
                    player="P01",
                    cue_code="KITED",
                    active=act,
                    cfg=director.roaming_cfgs["garrett"],
                    player_pos=(10.0, 70.0, 0.0, "minecraft:overworld"),
                    is_afk=False,
                    now=time.time(),
                )
            )

            # Bespoke combat_lines override archetype lines for Garrett
            director.combat_barks.enabled = True
            director.combat_barks.rcon = fast_rcon
            director.rcon = fast_rcon
            bespoke = await director.combat_barks.dispatch_cue(
                bot_name="Garrett",
                player="P01",
                cue_code="KITED",
                active=act,
                cfg=director.roaming_cfgs["garrett"],
                player_pos=(10.0, 70.0, 0.0, "minecraft:overworld"),
                is_afk=False,
                now=time.time(),
            )
            self.assertIsNotNone(bespoke)
            garrett_pool = [
                ln.replace("{player}", "P01")
                for ln in director.roaming_cfgs["garrett"]["combat_lines"]["KITED"]["en"]
            ]
            self.assertIn(bespoke, garrett_pool, f"Expected bespoke Garrett line, got: {bespoke!r}")

            # Non-blocking handle_log_event: 3s-stalled bark returns immediately (<0.2s)
            from src.log_watcher import LogEvent

            director.combat_barks.rcon = slow_rcon
            director.rcon = slow_rcon
            t_ev = time.monotonic()
            await director.handle_log_event(LogEvent("combat_cue", "P01", "Garrett|BIG_HIT"))
            ev_elapsed = time.monotonic() - t_ev
            self.assertLess(ev_elapsed, 0.25, f"handle_log_event blocked for {ev_elapsed:.2f}s on slow bark!")
            for t in list(director._aux_tasks):
                t.cancel()
            if director._aux_tasks:
                import asyncio
                await asyncio.gather(*list(director._aux_tasks), return_exceptions=True)
        finally:
            await mem.close()
