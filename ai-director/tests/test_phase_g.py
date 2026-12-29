"""Unit tests for Phase G (G1 clustering, G2 group clocks, G3 elastic caps, G4 MSPT brake & 15p/6g/4h sim)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from src.log_watcher import LogEvent
from src.world_director import cluster_players
from tests.fakes import make_director


class TestG1Clustering(unittest.TestCase):
    def test_empty_and_single(self) -> None:
        self.assertEqual(cluster_players({}), [])
        self.assertEqual(cluster_players({"A": (0.0, 64.0, 0.0, "minecraft:overworld")}), [["A"]])

    def test_transitive_chain_within_radius(self) -> None:
        positions = {
            "A": (0.0, 64.0, 0.0, "minecraft:overworld"),
            "B": (80.0, 64.0, 0.0, "minecraft:overworld"),
            "C": (160.0, 64.0, 0.0, "minecraft:overworld"),
            "D": (256.0, 64.0, 0.0, "minecraft:overworld"),  # exactly 96 blocks from C -> separate!
        }
        groups = [sorted(g) for g in cluster_players(positions, radius=96.0)]
        self.assertIn(["A", "B", "C"], groups)
        self.assertIn(["D"], groups)
        self.assertEqual(len(groups), 2)

    def test_different_dimensions_never_cluster(self) -> None:
        positions = {
            "OW": (0.0, 64.0, 0.0, "minecraft:overworld"),
            "Nether": (0.0, 64.0, 0.0, "minecraft:the_nether"),
            "End": (0.0, 64.0, 0.0, "minecraft:the_end"),
        }
        groups = [sorted(g) for g in cluster_players(positions, radius=96.0)]
        self.assertEqual(sorted(groups), [["End"], ["Nether"], ["OW"]])


class TestG2GroupClocks(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_group_uses_most_recent_member_and_selects_most_overdue(self) -> None:
        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {
                "A": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "B": (20.0, 64.0, 0.0, "minecraft:overworld"),  # same group as A
                "C": (500.0, 64.0, 0.0, "minecraft:overworld"),  # separate group
            }
            director.online_players = {"A", "B", "C"}
            now = 5000.0
            # A is very old, B just joined/got spawned recently -> group {A,B} MUST wait!
            director.roaming_spawn_times = {
                "a": now - 3000.0,
                "b": now - 100.0,
                "c": now - 1500.0,
            }
            director._last_global_roaming_spawn_at = now - 120.0
            picked = await director._select_due_roaming_group(now, ["A", "B", "C"])
            self.assertIsNotNone(picked)
            assert picked is not None
            group, chosen, _ = picked
            self.assertEqual(group, ["C"])
            self.assertEqual(chosen, "C")

            # Mark C spawned -> updates clock & global gap blocks next spawn for 60s
            director._mark_roaming_spawn_clock("C", now)
            director.roaming_spawn_times["a"] = now - 3000.0
            director.roaming_spawn_times["b"] = now - 3000.0
            # 59s later -> MUST be blocked by 60s global spacing!
            self.assertIsNone(await director._select_due_roaming_group(now + 59.0, ["A", "B", "C"]))
            # 60s later -> {A, B} becomes eligible!
            picked2 = await director._select_due_roaming_group(now + 60.0, ["A", "B", "C"])
            self.assertIsNotNone(picked2)
            assert picked2 is not None
            self.assertEqual(sorted(picked2[0]), ["A", "B"])

            # Marking A also marks B (same group)
            director._mark_roaming_spawn_clock("A", now + 60.0)
            self.assertEqual(director.roaming_spawn_times["a"], now + 60.0)
            self.assertEqual(director.roaming_spawn_times["b"], now + 60.0)
        finally:
            await mem.close()

    async def test_reset_sites_update_group_members(self) -> None:
        from src.world_director import ActiveRoamingNpc

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {
                "P01": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "P02": (30.0, 64.0, 0.0, "minecraft:overworld"),
                "Solo": (900.0, 64.0, 0.0, "minecraft:overworld"),
            }
            director.online_players = {"P01", "P02", "Solo"}
            director.roaming_spawn_times = {"p01": 1.0, "p02": 1.0, "solo": 1.0}

            for kind, text in (
                ("npc_disengage", "Garrett"),
                ("npc_killed", "Garrett|NONE"),
                ("npc_victory", "Garrett"),
                ("npc_victory_afk", "Garrett"),
            ):
                with self.subTest(event=kind):
                    director.roaming_spawn_times = {"p01": 1.0, "p02": 1.0, "solo": 1.0}
                    director.active_roaming["garrett"] = ActiveRoamingNpc(
                        npc_id="garrett",
                        mc_name="Garrett",
                        display_name="Garrett",
                        tag="mc1_roaming_garrett",
                        dimension="minecraft:overworld",
                        tier=1,
                        is_bandit=True,
                        stance="hostile",
                        spawned_at=1.0,
                        last_interaction=1.0,
                        x=5.0,
                        y=64.0,
                        z=5.0,
                    )
                    await director.handle_log_event(LogEvent(kind, "P01", text))
                    self.assertGreater(director.roaming_spawn_times["p01"], 1.0)
                    self.assertGreater(director.roaming_spawn_times["p02"], 1.0)
                    self.assertEqual(director.roaming_spawn_times["solo"], 1.0)
        finally:
            await mem.close()

    async def test_kv_persist_restore_and_24h_offline_prune(self) -> None:
        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            now = 200_000.0
            director.online_players = {"OnlineP"}
            director.roaming_spawn_times = {"onlinep": now - 500.0, "recentoff": now - 1000.0, "oldoff": now - 90_000.0}
            director.special_spawn_times = {"onlinep": now - 300.0, "oldoff": now - 90_000.0}
            director.player_last_seen_at = {
                "onlinep": now,
                "recentoff": now - 3600.0,
                "oldoff": now - 86401.0,
            }
            director.player_last_spawn_was_nemesis = {"onlinep": True, "oldoff": True}
            await director._persist_spawn_clocks(now)

            # New director restores clocks and prunes offline > 24h
            director2, mem2, _, _ = await make_director(self.tmp_dir)
            try:
                director2.online_players = set()
                await director2._load_and_prune_spawn_clocks(now)
                self.assertIn("onlinep", director2.roaming_spawn_times)
                self.assertIn("recentoff", director2.roaming_spawn_times)
                self.assertNotIn("oldoff", director2.roaming_spawn_times)
                self.assertNotIn("oldoff", director2.special_spawn_times)
                self.assertNotIn("oldoff", director2.player_last_spawn_was_nemesis)
                self.assertTrue(director2.player_last_spawn_was_nemesis["onlinep"])
            finally:
                await mem2.close()
        finally:
            await mem.close()


class TestG3ElasticCaps(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_encounter_counting_and_hard_caps(self) -> None:
        from src.config import Settings
        from src.world_director import ActiveRoamingNpc

        self.assertEqual(Settings().roaming_hard_cap, 6)
        self.assertEqual(Settings().special_hard_cap, 4)

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            def mk(nid: str, *, squad: str = "", trial: str = "", comp: bool = False) -> ActiveRoamingNpc:
                return ActiveRoamingNpc(
                    npc_id=nid, mc_name=nid.title(), display_name=nid, tag=f"mc1_{nid}",
                    dimension="minecraft:overworld", tier=1, is_bandit=not comp, stance="hostile",
                    spawned_at=1.0, last_interaction=1.0, x=0.0, y=64.0, z=0.0,
                    squad_id=squad, trial_id=trial, is_companion=comp,
                )

            # 1 squad of 2 + 1 trial of 3 + 1 companion -> 2 encounters, 5 non-companion NPCs
            director.active_roaming = {
                "a": mk("a", squad="crimson_1"),
                "b": mk("b", squad="crimson_1"),
                "c": mk("c", trial="t1"),
                "d": mk("d", trial="t1"),
                "e": mk("e", trial="t1"),
                "sera": mk("sera", comp=True),
            }
            self.assertEqual(director._count_active_roaming_encounters(), 2)
            # With 6 groups, 1 slot left under hard cap 6 -> 1 NPC allowed, 2 NPCs rejected!
            self.assertTrue(director._can_spawn_roaming(group_count=6, npc_needed=1))
            self.assertFalse(director._can_spawn_roaming(group_count=6, npc_needed=2))

            # Solo group keeps AI_ROAMING_MAX_ACTIVE (2) and AI_SPECIAL_MAX_ACTIVE (2) minimums
            self.assertEqual(director._effective_roaming_encounter_cap(1), 2)
            self.assertEqual(director._effective_roaming_encounter_cap(10), 6)
            self.assertEqual(director._effective_special_cap(1), 2)
            self.assertEqual(director._effective_special_cap(3), 3)
            self.assertEqual(director._effective_special_cap(10), 4)

            # World event prioritizes longest-unvisited player
            director.roaming_spawn_times = {"p1": 900.0, "p2": 100.0, "p3": 500.0}
            picked = director._pick_longest_unvisited_player([
                ("P1", (0.0, 64.0, 0.0, "minecraft:overworld")),
                ("P2", (200.0, 64.0, 0.0, "minecraft:overworld")),
                ("P3", (400.0, 64.0, 0.0, "minecraft:overworld")),
            ])
            self.assertEqual(picked[0], "P2")
        finally:
            await mem.close()


class TestG4MsptBrakeAndSim(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_mspt_brake_pauses_at_40_and_sheds_farthest_idle_after_30s_above_45(self) -> None:
        from src.world_director import ActiveRoamingNpc

        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {"P01": (0.0, 64.0, 0.0, "minecraft:overworld")}
            director.online_players = {"P01"}

            def mk(nid: str, x: float, stance: str = "warning") -> ActiveRoamingNpc:
                return ActiveRoamingNpc(
                    npc_id=nid, mc_name=nid.title(), display_name=nid, tag=f"mc1_{nid}",
                    dimension="minecraft:overworld", tier=1, is_bandit=True, stance=stance,
                    spawned_at=1.0, last_interaction=1.0, x=x, y=64.0, z=0.0,
                )

            director.active_roaming = {
                "close": mk("close", 20.0, "warning"),
                "far_idle": mk("far_idle", 300.0, "warning"),
                "far_hostile": mk("far_hostile", 500.0, "hostile"),
            }

            # Missing MSPT skips brake cleanly
            director._latest_mspt = None
            paused, shed = await director._check_mspt_brake(1000.0)
            self.assertFalse(paused)
            self.assertIsNone(shed)

            # MSPT 42.0 pauses new spawns, does NOT shed
            director._latest_mspt = 42.0
            paused, shed = await director._check_mspt_brake(1010.0)
            self.assertTrue(paused)
            self.assertIsNone(shed)
            self.assertIn("far_idle", director.active_roaming)

            # MSPT 46.5 starts high timer; after 29s no shed, at 30s sheds `far_idle` (NOT `far_hostile` or `close`!)
            director._latest_mspt = 46.5
            paused, shed = await director._check_mspt_brake(1100.0)
            self.assertTrue(paused)
            self.assertIsNone(shed)
            paused, shed = await director._check_mspt_brake(1129.0)
            self.assertTrue(paused)
            self.assertIsNone(shed)
            paused, shed = await director._check_mspt_brake(1130.0)
            self.assertTrue(paused)
            self.assertEqual(shed, "far_idle")
            self.assertNotIn("far_idle", director.active_roaming)
            self.assertIn("far_hostile", director.active_roaming)
            self.assertIn("close", director.active_roaming)
        finally:
            await mem.close()

    async def test_15_players_6_clusters_4_hours_simulation_and_solo_parity(self) -> None:
        from src.world_director import ActiveRoamingNpc

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            # 6 clusters x (3,3,3,2,2,2) = 15 players separated by 500 blocks each
            sizes = [3, 3, 3, 2, 2, 2]
            clusters: list[list[str]] = []
            positions: dict[str, tuple[float, float, float, str]] = {}
            idx = 0
            for ci, sz in enumerate(sizes):
                members: list[str] = []
                for j in range(sz):
                    name = f"P{idx:02d}"
                    idx += 1
                    members.append(name)
                    positions[name] = (ci * 500.0 + j * 15.0, 64.0, 0.0, "minecraft:overworld")
                clusters.append(members)
            director.player_positions = positions
            director.online_players = set(positions.keys())
            director.first_player_seen_at = 0.0
            director._latest_mspt = 15.0

            enc_times_by_group: list[list[float]] = [[] for _ in clusters]
            enc_times_by_player: dict[str, list[float]] = {p: [] for p in positions}
            max_active_seen = 0
            active_until: list[tuple[str, float]] = []

            for now in range(180, 14400 + 180, 3):
                # Expire finished simulated encounters after 10 min
                still: list[tuple[str, float]] = []
                for nid, end_ts in active_until:
                    if now >= end_ts:
                        director.active_roaming.pop(nid, None)
                    else:
                        still.append((nid, end_ts))
                active_until = still

                paused, _ = await director._check_mspt_brake(float(now))
                if not paused and director._can_spawn_roaming(len(clusters), npc_needed=1):
                    picked = await director._select_due_roaming_group(float(now), list(positions.keys()))
                    if picked is not None:
                        grp, chosen, _ = picked
                        nid = f"sim_{now}"
                        director.active_roaming[nid] = ActiveRoamingNpc(
                            npc_id=nid, mc_name=nid, display_name=nid, tag=nid,
                            dimension="minecraft:overworld", tier=1, is_bandit=True, stance="warning",
                            spawned_at=float(now), last_interaction=float(now), x=0.0, y=64.0, z=0.0,
                        )
                        active_until.append((nid, float(now) + 600.0))
                        director._mark_roaming_spawn_clock(chosen, float(now), set_global=True)
                        for ci, c_members in enumerate(clusters):
                            if chosen in c_members:
                                enc_times_by_group[ci].append(float(now))
                                for pm in c_members:
                                    enc_times_by_player[pm].append(float(now))
                                break
                max_active_seen = max(max_active_seen, len(director.active_roaming))

            self.assertLessEqual(max_active_seen, director.settings.roaming_hard_cap)
            for ci, ts_list in enumerate(enc_times_by_group):
                self.assertGreaterEqual(len(ts_list), 6, f"Cluster {ci} starved: {ts_list}")
                for a, b in zip(ts_list, ts_list[1:]):
                    self.assertGreaterEqual(b - a, 480.0, f"Cluster {ci} gap <8m: {b - a}")
            for p, ts_list in enc_times_by_player.items():
                all_pts = [180.0] + ts_list + [14580.0]
                for a, b in zip(all_pts, all_pts[1:]):
                    self.assertLessEqual(b - a, 2700.0, f"Player {p} waited >45m ({b - a}s)")

            # MSPT 42 -> 0 spawns!
            (self.tmp_dir / "mspt42").mkdir(exist_ok=True)
            director2, mem2, _, _ = await make_director(self.tmp_dir / "mspt42")
            try:
                director2.player_positions = positions
                director2.online_players = set(positions.keys())
                director2._latest_mspt = 42.0
                spawns_42 = 0
                for now in range(180, 3600, 3):
                    paused, _ = await director2._check_mspt_brake(float(now))
                    if not paused:
                        spawns_42 += 1
                self.assertEqual(spawns_42, 0)
            finally:
                await mem2.close()

            # Solo 1-player parity within <=10% of legacy baseline (1200s interval over 4h -> 12 spawns)
            (self.tmp_dir / "solo").mkdir(exist_ok=True)
            director3, mem3, _, _ = await make_director(self.tmp_dir / "solo")
            try:
                director3.player_positions = {"Solo": (0.0, 64.0, 0.0, "minecraft:overworld")}
                director3.online_players = {"Solo"}
                director3._latest_mspt = 15.0
                solo_spawns = 0
                for now in range(180, 14400 + 180, 3):
                    paused, _ = await director3._check_mspt_brake(float(now))
                    if not paused:
                        picked = await director3._select_due_roaming_group(float(now), ["Solo"])
                        if picked is not None:
                            solo_spawns += 1
                            director3._mark_roaming_spawn_clock("Solo", float(now), set_global=True)
                # Legacy: spawns at t=180, 1380, ..., 13380 (12 or 13 depending on inclusive end)
                legacy = 13
                self.assertLessEqual(abs(solo_spawns - legacy) / legacy, 0.10)
            finally:
                await mem3.close()
        finally:
            await mem.close()


class TestG2FailureBackoffAndDimensions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def _run_2h_spawn_sim(self, include_miner: bool) -> tuple[dict[str, int], dict[str, int], dict[str, float], dict[str, float]]:
        from unittest.mock import AsyncMock, patch
        from src.world_director import ActiveRoamingNpc

        sub = self.tmp_dir / ("with_miner" if include_miner else "baseline")
        sub.mkdir(exist_ok=True)
        director, mem, _, _ = await make_director(sub)
        try:
            positions = {
                "S1": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "S2": (500.0, 64.0, 0.0, "minecraft:overworld"),
                "S3": (1000.0, 64.0, 0.0, "minecraft:overworld"),
            }
            if include_miner:
                positions["Miner"] = (2000.0, 20.0, 0.0, "minecraft:overworld")
            director.player_positions = positions
            director.online_players = set(positions.keys())
            director.first_player_seen_at = 0.0
            director._snapshot_ts = 1e12

            roam_counts = {p: 0 for p in positions}
            role_counts = {p: 0 for p in positions}
            miner_attempts: list[float] = []
            roam_end: dict[str, float] = {}
            role_end: dict[str, float] = {}
            cur_t = [1000.0]
            orig_spawn_roam = director.spawn_roaming_near_player

            async def spy_spawn_roam(player, forced_id=None, *, now=None, **_):
                if player == "Miner":
                    miner_attempts.append(float(now if now is not None else cur_t[0]))
                return await orig_spawn_roam(player, forced_id=forced_id, now=now)

            async def fake_spawn_roam(player, cfg, dim, anchor, min_d, max_d, gear, **kw):
                roam_counts[player] += 1
                act = ActiveRoamingNpc(
                    npc_id=cfg["id"], mc_name=cfg["mc_name"], display_name=cfg["display_name"],
                    tag=f"mc1_{cfg['id']}", dimension=dim, tier=int(cfg.get("tier", 1)),
                    is_bandit=bool(cfg.get("is_bandit", True)), stance="warning",
                    spawned_at=cur_t[0], last_interaction=cur_t[0], x=anchor[0], y=anchor[1], z=anchor[2],
                )
                director.active_roaming[cfg["id"]] = act
                roam_end[cfg["id"]] = cur_t[0] + 240.0
                return act

            async def fake_spawn_body(npc_id, cfg, ex, ey, ez, dim, tag):
                role_counts[next(p for p, pos in positions.items() if abs(pos[0] - ex) < 1.0)] += 1
                role_end[npc_id] = cur_t[0] + 240.0
                return str(cfg.get("mc_name", npc_id))

            async def fake_ground(dim, px, py, pz, min_d, max_d, tag):
                return (px, py, pz)

            with (
                patch.object(director, "get_player_pos", new=AsyncMock(side_effect=lambda p: positions.get(p))),
                patch.object(director, "spawn_roaming_near_player", side_effect=spy_spawn_roam),
                patch.object(director, "_spawn_adaptive_fake_player", side_effect=fake_spawn_roam),
                patch.object(director, "_place_on_safe_ground", side_effect=fake_ground),
                patch.object(director, "_spawn_merchant_human_body", side_effect=fake_spawn_body),
                patch.object(director, "_query_daytime", new=AsyncMock(return_value=6000)),
                patch.object(director, "_query_world_difficulty", new=AsyncMock(return_value="normal")),
                patch.object(director, "_query_player_biome", new=AsyncMock(return_value="minecraft:plains")),
                patch.object(director, "_persist_spawn_clocks", new=AsyncMock()),
            ):
                for t in range(1000, 1000 + 7200, 60):
                    cur_t[0] = float(t)
                    for nid, end_ts in list(roam_end.items()):
                        if cur_t[0] >= end_ts:
                            director.active_roaming.pop(nid, None)
                            roam_end.pop(nid, None)
                    for nid, end_ts in list(role_end.items()):
                        if cur_t[0] >= end_ts:
                            director.active_roles.pop(nid, None)
                            role_end.pop(nid, None)
                    await director._maybe_spawn_roaming_npc(cur_t[0])
                    await director._maybe_spawn_natural_role_npc(cur_t[0])
                    if include_miner and t == 1000:
                        self.assertEqual(director.roaming_retry_after.get("miner"), 1300.0)
                        self.assertEqual(director.special_retry_after.get("miner"), 1300.0)

            if include_miner:
                # Failed Miner must NOT be retried before 5m (300s) backoff expires
                for a, b in zip(miner_attempts, miner_attempts[1:]):
                    self.assertGreaterEqual(b - a, 300.0, f"Miner retried before 5m backoff: {miner_attempts}")
                self.assertIn(1300.0, miner_attempts, f"Expected retry at t=1300s: {miner_attempts}")
                self.assertNotIn("miner", director.roaming_spawn_times)
                self.assertNotIn("miner", director.special_spawn_times)

            return roam_counts, role_counts, dict(director.roaming_spawn_times), dict(director.special_spawn_times)
        finally:
            await mem.close()

    async def test_underground_miner_does_not_starve_three_surface_players_over_2h(self) -> None:
        base_roam, base_role, _, _ = await self._run_2h_spawn_sim(include_miner=False)
        min_roam, min_role, roam_clocks, spec_clocks = await self._run_2h_spawn_sim(include_miner=True)
        self.assertEqual(min_roam["Miner"], 0)
        self.assertEqual(min_role["Miner"], 0)
        self.assertNotIn("miner", roam_clocks)
        self.assertNotIn("miner", spec_clocks)
        for p in ("S1", "S2", "S3"):
            self.assertGreaterEqual(min_roam[p], base_roam[p] - 1, f"Roaming starved for {p}: {min_roam} vs {base_roam}")
            self.assertGreaterEqual(min_role[p], base_role[p] - 1, f"Merchant starved for {p}: {min_role} vs {base_role}")

    async def test_nether_group_with_vesper_active_skips_to_overworld_group(self) -> None:
        from unittest.mock import AsyncMock, patch
        from src.world_director import ActiveRoleNpc

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {
                "NetherP": (0.0, 64.0, 0.0, "minecraft:the_nether"),
                "OwP": (500.0, 64.0, 0.0, "minecraft:overworld"),
            }
            director.online_players = {"NetherP", "OwP"}
            director.first_player_seen_at = 0.0
            director._snapshot_ts = 5000.0
            director.special_spawn_times = {"netherp": 1.0, "owp": 1000.0}
            director.active_roles["vesper"] = ActiveRoleNpc(
                npc_id="vesper", display_name="Vesper", tag="mc1_role_vesper",
                dimension="minecraft:the_nether", spawned_at=100.0, depart_at=9999.0,
                x=0.0, y=64.0, z=0.0, mc_name="Vesper",
            )
            spawned_for: list[tuple[str, str]] = []

            async def fake_spawn_role(player, npc_id, permanent=False, **kw):
                spawned_for.append((player, npc_id))
                return True

            with (
                patch.object(director, "spawn_single_role_npc_near", side_effect=fake_spawn_role),
                patch.object(director, "_query_daytime", new=AsyncMock(return_value=6000)),
            ):
                await director._maybe_spawn_natural_role_npc(5000.0)

            self.assertEqual(len(spawned_for), 1, f"Expected fallback spawn for OwP, got {spawned_for}")
            self.assertEqual(spawned_for[0][0], "OwP")
            self.assertNotEqual(spawned_for[0][1], "vesper")
        finally:
            await mem.close()

    async def test_group_prefers_surface_member_over_underground_miner_without_backoff(self) -> None:
        from unittest.mock import AsyncMock, patch

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            # Same 96-block cluster: 5 underground miners (y=20) + 1 surface player (y=64)
            positions = {
                "M1": (0.0, 20.0, 0.0, "minecraft:overworld"),
                "M2": (10.0, 20.0, 0.0, "minecraft:overworld"),
                "M3": (20.0, 20.0, 0.0, "minecraft:overworld"),
                "M4": (30.0, 20.0, 0.0, "minecraft:overworld"),
                "M5": (40.0, 20.0, 0.0, "minecraft:overworld"),
                "Surf": (50.0, 64.0, 0.0, "minecraft:overworld"),
            }
            director.player_positions = positions
            director.online_players = set(positions.keys())
            director.first_player_seen_at = 0.0
            director._snapshot_ts = 5000.0
            roam_targets: list[str] = []
            role_targets: list[str] = []

            async def fake_roam(player, forced_id=None, *, now=None, **_):
                roam_targets.append(player)
                return positions[player][1] >= 52.0

            async def fake_role(player, npc_id, permanent=False, *, now=None):
                role_targets.append(player)
                return positions[player][1] >= 52.0

            with (
                patch.object(director, "spawn_roaming_near_player", side_effect=fake_roam),
                patch.object(director, "spawn_single_role_npc_near", side_effect=fake_role),
                patch.object(director, "_query_daytime", new=AsyncMock(return_value=6000)),
            ):
                for _ in range(12):
                    director.roaming_retry_after.clear()
                    director.special_retry_after.clear()
                    director.roaming_spawn_times.clear()
                    director.special_spawn_times.clear()
                    director._last_global_roaming_spawn_at = 0.0
                    director._last_global_special_spawn_at = 0.0
                    ok_roam = await director._maybe_spawn_roaming_npc(5000.0)
                    ok_role = await director._maybe_spawn_natural_role_npc(5000.0)
                    self.assertTrue(ok_roam)
                    self.assertTrue(ok_role)
                    self.assertFalse(director.roaming_retry_after)
                    self.assertFalse(director.special_retry_after)

            self.assertEqual(set(roam_targets), {"Surf"}, f"Roaming must prefer surface member: {roam_targets}")
            self.assertEqual(set(role_targets), {"Surf"}, f"Merchant must prefer surface member: {role_targets}")
        finally:
            await mem.close()


class TestG2PerPlayerJoinGrace(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_180s_join_grace_is_per_player(self) -> None:
        from unittest.mock import AsyncMock, patch

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.online_players = {"A", "B"}
            director.player_positions = {
                "A": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "B": (500.0, 64.0, 0.0, "minecraft:overworld"),
            }
            director.player_joined_at = {"a": 1000.0, "b": 1300.0}
            with patch.object(director, "_query_player_activity", new=AsyncMock(return_value={"state": "ACTIVE"})):
                self.assertEqual(await director._is_player_protected_from_pvp_spawn("A", 1360.0), (False, ""))
                prot_b, reason_b = await director._is_player_protected_from_pvp_spawn("B", 1360.0)
                self.assertTrue(prot_b)
                self.assertEqual(reason_b, "join_grace")
                self.assertEqual(await director._is_player_protected_from_pvp_spawn("B", 1480.0), (False, ""))

                spawned: list[str] = []

                async def fake_spawn(p, forced_id=None, *, now=None, **_):
                    spawned.append(p)
                    return True

                with patch.object(director, "spawn_roaming_near_player", side_effect=fake_spawn):
                    await director._maybe_spawn_roaming_npc(1360.0)
                self.assertEqual(spawned, ["A"])
        finally:
            await mem.close()


class TestG3TrialHardCap(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_trial_evicts_non_combat_npcs_or_refuses_verbally(self) -> None:
        from unittest.mock import AsyncMock, patch
        from src.world_director import ActiveRoamingNpc

        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {"P01": (0.0, 64.0, 0.0, "minecraft:overworld")}
            director.online_players = {"P01"}
            await mem.record_ascension_clear("P01", 2)

            def mk(nid: str, stance: str, last_i: float) -> ActiveRoamingNpc:
                return ActiveRoamingNpc(
                    npc_id=nid, mc_name=nid.title(), display_name=nid, tag=f"mc1_{nid}",
                    dimension="minecraft:overworld", tier=1, is_bandit=True, stance=stance,
                    spawned_at=1.0, last_interaction=last_i, x=0.0, y=64.0, z=0.0,
                )

            async def fake_spawn(player, cfg, dim, anchor, min_d, max_d, gear, **kw):
                act = ActiveRoamingNpc(
                    npc_id=cfg["id"], mc_name=cfg["mc_name"], display_name=cfg["display_name"],
                    tag=f"mc1_{cfg['id']}", dimension=dim, tier=3, is_bandit=True, stance="hostile",
                    spawned_at=100.0, last_interaction=100.0, x=0.0, y=64.0, z=0.0,
                    squad_id=kw.get("squad_id", ""), trial_id=kw.get("trial_id", ""),
                )
                director.active_roaming[cfg["id"]] = act
                return act

            # Case 1: 4 hostile + 2 idle -> Tier 3 needs 3 slots, only 2 evictable -> refuse verbally, 0 evicted!
            director.active_roaming = {
                "h1": mk("h1", "hostile", 10.0),
                "h2": mk("h2", "hostile", 20.0),
                "h3": mk("h3", "hostile", 30.0),
                "h4": mk("h4", "hostile", 40.0),
                "i1": mk("i1", "warning", 5.0),
                "i2": mk("i2", "patrol", 6.0),
            }
            with (
                patch.object(director, "get_player_pos", new=AsyncMock(return_value=(0.0, 64.0, 0.0, "minecraft:overworld"))),
                patch.object(director, "_spawn_adaptive_fake_player", side_effect=fake_spawn),
            ):
                rcon.log.clear()
                await director.start_ascension_trial("P01", requested_tier=3, message="mở thử thách theo đợt")
                self.assertEqual(len(director.active_trials), 0)
                self.assertEqual(len(director.active_roaming), 6)
                self.assertTrue(any("too many foes" in c.lower() for c in rcon.log), f"Expected refusal: {rcon.log}")

                # Case 2: 3 hostile + 3 idle -> evict 3 idle, start Tier 3, total == 6 <= roaming_hard_cap!
                director.active_roaming = {
                    "h1": mk("h1", "hostile", 10.0),
                    "h2": mk("h2", "hostile", 20.0),
                    "h3": mk("h3", "hostile", 30.0),
                    "i1": mk("i1", "warning", 1.0),
                    "i2": mk("i2", "patrol", 2.0),
                    "i3": mk("i3", "warning", 3.0),
                }
                await director.start_ascension_trial("P01", requested_tier=3, message="in waves")
                self.assertEqual(len(director.active_trials), 1)
                non_comp = [a for a in director.active_roaming.values() if not a.is_companion]
                self.assertEqual(len(non_comp), 4, "the second wave is not here yet, its places are free")
                for evicted in ("i1", "i2", "i3"):
                    self.assertNotIn(evicted, director.active_roaming)
        finally:
            await mem.close()


class TestG4SnapshotMsptReset(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_snapshot_without_mspt_resets_latest_mspt_to_none(self) -> None:
        from unittest.mock import AsyncMock, patch

        director, mem, rcon, _ = await make_director(self.tmp_dir)
        try:
            with patch.object(rcon, "command", new=AsyncMock(return_value="SNAPSHOT page=1/1 players=0 bots=0 mspt=47.0")):
                await director.refresh_world_snapshot()
            self.assertEqual(director._latest_mspt, 47.0)

            with patch.object(rcon, "command", new=AsyncMock(return_value="SNAPSHOT page=1/1 players=0 bots=0")):
                await director.refresh_world_snapshot()
            self.assertIsNone(director._latest_mspt)
        finally:
            await mem.close()


class TestG3MerchantSpacingAndWorldEventCap(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)

    async def asyncTearDown(self) -> None:
        self._tmp.cleanup()

    async def test_special_merchant_60s_global_spacing(self) -> None:
        from unittest.mock import AsyncMock, patch

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {
                "G1": (0.0, 64.0, 0.0, "minecraft:overworld"),
                "G2": (500.0, 64.0, 0.0, "minecraft:overworld"),
            }
            director.online_players = {"G1", "G2"}
            director.first_player_seen_at = 0.0
            director.special_spawn_times = {"g1": 1.0, "g2": 2.0}
            spawned: list[tuple[str, float]] = []

            async def fake_spawn(player, npc_id, permanent=False, *, now=None):
                ts = float(now or 0.0)
                spawned.append((player, ts))
                director._mark_special_spawn_clock(player, ts, set_global=True)
                return True

            with (
                patch.object(director, "spawn_single_role_npc_near", side_effect=fake_spawn),
                patch.object(director, "_query_daytime", new=AsyncMock(return_value=6000)),
            ):
                self.assertTrue(await director._maybe_spawn_natural_role_npc(5000.0))
                self.assertEqual(spawned, [("G1", 5000.0)])
                self.assertFalse(await director._maybe_spawn_natural_role_npc(5059.0))
                self.assertEqual(len(spawned), 1)
                self.assertTrue(await director._maybe_spawn_natural_role_npc(5060.0))
                self.assertEqual(spawned, [("G1", 5000.0), ("G2", 5060.0)])
        finally:
            await mem.close()

    async def test_world_event_enforces_roaming_hard_cap(self) -> None:
        from unittest.mock import AsyncMock, patch
        from src.world_director import ActiveRoamingNpc

        director, mem, _, _ = await make_director(self.tmp_dir)
        try:
            director.player_positions = {"P01": (0.0, 64.0, 0.0, "minecraft:overworld")}
            director.online_players = {"P01"}
            director.first_player_seen_at = 0.0
            director.last_world_event_at = 0.0
            director._rank("P01").level = 1

            def mk(nid: str) -> ActiveRoamingNpc:
                return ActiveRoamingNpc(
                    npc_id=nid, mc_name=nid.title(), display_name=nid, tag=f"mc1_{nid}",
                    dimension="minecraft:overworld", tier=1, is_bandit=True, stance="warning",
                    spawned_at=1.0, last_interaction=1.0, x=0.0, y=64.0, z=0.0,
                )

            async def fake_spawn(player, cfg, dim, anchor, min_d, max_d, gear, **kw):
                act = ActiveRoamingNpc(
                    npc_id=cfg["id"], mc_name=cfg["mc_name"], display_name=cfg["display_name"],
                    tag=f"mc1_{cfg['id']}", dimension=dim, tier=3, is_bandit=True, stance="warning",
                    spawned_at=2000.0, last_interaction=2000.0, x=0.0, y=64.0, z=0.0,
                    squad_id=kw.get("squad_id", ""),
                )
                director.active_roaming[cfg["id"]] = act
                return act

            with (
                patch.object(director, "_is_player_protected_from_pvp_spawn", new=AsyncMock(return_value=(False, ""))),
                patch.object(director, "_query_daytime", new=AsyncMock(return_value=15000)),
                patch.object(director, "_spawn_adaptive_fake_player", side_effect=fake_spawn),
            ):
                # 5 active -> adding 2-NPC World Event would hit 7 > hard_cap(6) -> blocked!
                director.active_roaming = {f"n{i}": mk(f"n{i}") for i in range(5)}
                await director._maybe_trigger_world_event(2000.0)
                self.assertEqual(len(director.active_roaming), 5)
                self.assertIsNone(director.active_world_event)

                # 4 active -> adding 2-NPC Crimson Hunt hits 6 == hard_cap(6) -> allowed!
                director.active_roaming = {f"n{i}": mk(f"n{i}") for i in range(4)}
                await director._maybe_trigger_world_event(2000.0)
                self.assertEqual(len(director.active_roaming), 6)
                self.assertIsNotNone(director.active_world_event)
        finally:
            await mem.close()


if __name__ == "__main__":
    unittest.main()
