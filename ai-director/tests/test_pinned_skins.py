"""Tests for immutable pinned NPC skins, offline tick-0 pre-seeding, and Bram skin fix."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from src.config import Settings
from src.memory_store import MemoryStore
from src.world_director import WorldDirector
from tests.fakes import PERSONAS_DIR, FakeBrain, FakeRcon


SKINS_DIR = Path(__file__).resolve().parents[1] / "skins"
PINNED_PATH = PERSONAS_DIR / "pinned_skins.json"


def _all_yaml_npcs() -> list[tuple[str, str, str]]:
    items: list[tuple[str, str, str]] = []
    seen_ids: set[str] = set()
    god = yaml.safe_load((PERSONAS_DIR / "god_aetherion.yaml").read_text(encoding="utf-8"))
    items.append(("aetherion", str(god["mc_name"]), str(god.get("skin_source", god["mc_name"]))))
    seen_ids.add("aetherion")
    for fname in ("special_roles.yaml", "roaming_npcs.yaml"):
        data = yaml.safe_load((PERSONAS_DIR / fname).read_text(encoding="utf-8"))
        for cfg in data["npcs"]:
            nid = str(cfg["id"])
            if nid not in seen_ids:
                items.append((nid, str(cfg["mc_name"]), str(cfg.get("skin_source", cfg["mc_name"]))))
                seen_ids.add(nid)
    workers_data = yaml.safe_load((PERSONAS_DIR / "workers.yaml").read_text(encoding="utf-8"))
    for ch in workers_data.get("characters", []):
        wid = str(ch["id"]).lower()
        if wid not in seen_ids:
            items.append((wid, str(ch["mc_name"]), str(ch.get("skin_source", ch["mc_name"]))))
            seen_ids.add(wid)
    return items


async def _make_real_skin_director(tmp_dir: Path) -> tuple[WorldDirector, MemoryStore, FakeRcon, Path]:
    mc_dir = tmp_dir / "mc-data"
    db_path = tmp_dir / "test_skins.db"
    settings = Settings(
        db_path=db_path,
        personas_dir=PERSONAS_DIR,
        mc_data_dir=mc_dir,
        ops_users={"AdminOp"},
        whitelist_users={"P01", "P02", "AdminOp"},
        chat_cooldown_sec=0.0,
    )
    mem = MemoryStore(db_path)
    await mem.init()
    rcon = FakeRcon()
    brain = FakeBrain()
    director = WorldDirector(settings, rcon, mem, brain)  # type: ignore[arg-type]
    return director, mem, rcon, mc_dir


class TestPinnedSkinsManifest(unittest.TestCase):
    def test_all_52_npcs_have_unique_signed_pinned_entries_and_valid_pngs(self) -> None:
        self.assertTrue(PINNED_PATH.is_file(), "pinned_skins.json must exist")
        manifest = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
        npcs = _all_yaml_npcs()
        self.assertEqual(len(npcs), 52)
        seen_urls: set[str] = set()
        for npc_id, mc_name, skin_source in npcs:
            self.assertIn(npc_id, manifest, f"Missing pinned skin for {npc_id}")
            entry = manifest[npc_id]
            self.assertEqual(entry["mc_name"], mc_name)
            self.assertEqual(entry["skin_source"].lower(), skin_source.lower(), f"Mismatch skin_source for {npc_id}")
            self.assertIn(entry["model"], ("classic", "slim"))
            url = entry["texture_url"]
            if entry.get("drawn"):  # own artwork: SkinRestorer has it signed from the repository
                self.assertTrue(url.endswith(f"/ai-director/skins/{npc_id}.png"), url)
                self.assertTrue(skin_source.startswith("TBD_"), "never looked up as somebody's account")
            else:
                self.assertTrue(url.startswith("https://textures.minecraft.net/texture/"), f"Bad URL for {npc_id}: {url}")
                self.assertTrue(entry.get("value"), f"Empty value for {npc_id}")
                self.assertTrue(entry.get("signature"), f"Empty signature for {npc_id}")
            self.assertNotIn(url, seen_urls, f"Duplicate texture_url for {npc_id}: {url}")
            seen_urls.add(url)
            png_path = SKINS_DIR / f"{npc_id}.png"
            self.assertTrue(png_path.is_file(), f"Missing PNG {png_path}")
            self.assertEqual(png_path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n", f"Invalid PNG header for {npc_id}")
        self.assertEqual(len(seen_urls), 52)


class TestPinnedSkinsRuntime(unittest.IsolatedAsyncioTestCase):
    async def test_preseed_uses_frozen_signed_json_without_http(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, _rcon, mc_dir = await _make_real_skin_director(Path(td))
            try:
                manifest = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
                with patch("src.world_director.httpx.AsyncClient", side_effect=AssertionError("Must not call HTTP")):
                    await director._preseed_skinrestorer_file("Bram", "lumberjack", npc_id="bram")
                    await director._preseed_skinrestorer_file("Thalassa", "Corsair", npc_id="thalassa")

                for mc_name, npc_id in (("Bram", "bram"), ("Thalassa", "thalassa")):
                    uid = director._offline_uuid_str(mc_name)
                    p = mc_dir / "world" / "skinrestorer" / f"{uid}.json"
                    self.assertTrue(p.is_file(), f"Expected pre-seeded file {p}")
                    saved = json.loads(p.read_text(encoding="utf-8"))
                    self.assertEqual(saved["provider"], "web")
                    self.assertEqual(saved["argument"], manifest[npc_id]["texture_url"])
                    self.assertEqual(saved["value"]["name"], "textures")
                    self.assertEqual(saved["value"]["value"], manifest[npc_id]["value"])
                    self.assertEqual(saved["value"]["signature"], manifest[npc_id]["signature"])
                    self.assertEqual(saved["version"], 1)
            finally:
                await mem.close()

    async def test_apply_and_skin_set_command_use_web_for_all_pinned_npcs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, rcon, _mc_dir = await _make_real_skin_director(Path(td))
            try:
                manifest = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
                for npc_id, mc_name, skin_source in _all_yaml_npcs():
                    cmd = director._skin_set_command(mc_name, skin_source, npc_id=npc_id)
                    expected = f'skin set web {manifest[npc_id]["model"]} "{manifest[npc_id]["texture_url"]}" {mc_name}'
                    self.assertEqual(cmd, expected)
                    self.assertNotIn("skin set mojang", cmd)

                await director._apply_fake_player_skin("Thalassa", "Corsair", npc_id="thalassa")
                self.assertIn(
                    f'skin set web {manifest["thalassa"]["model"]} "{manifest["thalassa"]["texture_url"]}" Thalassa',
                    rcon.log,
                )

                fallback_cmd = director._skin_set_command("CustomTestBot", "Notch")
                self.assertEqual(fallback_cmd, "skin set mojang Notch CustomTestBot")
            finally:
                await mem.close()

    async def test_hire_builder_locked_preseeds_and_applies_bram_pinned_skin(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, rcon, mc_dir = await _make_real_skin_director(Path(td))
            try:
                manifest = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
                with patch("src.world_director.httpx.AsyncClient", side_effect=AssertionError("Must not call HTTP")):
                    ok, _msg = await director._hire_builder_locked("P01", "journeyman")
                self.assertTrue(ok)
                bram_uid = director._offline_uuid_str("Bram")
                seed_file = mc_dir / "world" / "skinrestorer" / f"{bram_uid}.json"
                self.assertTrue(seed_file.is_file(), "Bram skinrestorer JSON must be pre-seeded before spawn")
                saved = json.loads(seed_file.read_text(encoding="utf-8"))
                self.assertEqual(saved["argument"], manifest["bram"]["texture_url"])
                expected_cmd = f'skin set web {manifest["bram"]["model"]} "{manifest["bram"]["texture_url"]}" Bram'
                self.assertIn(expected_cmd, rcon.log)
                spawn_idx = next(i for i, c in enumerate(rcon.log) if c.startswith("player Bram spawn"))
                skin_idx = rcon.log.index(expected_cmd)
                self.assertLess(spawn_idx, skin_idx)
            finally:
                await mem.close()

    async def test_worker_preseed_10x_zero_http(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            director, mem, _rcon, mc_dir = await _make_real_skin_director(Path(td))
            try:
                manifest = json.loads(PINNED_PATH.read_text(encoding="utf-8"))
                workers = (
                    ("mira", "Mira"),
                    ("isolde", "Isolde"),
                    ("tomas", "Tomas"),
                    ("alder", "Alder"),
                    ("odette", "Odette"),
                    ("lucan", "Lucan"),
                    ("dorin", "Dorin"),
                    ("brokk", "Brokk"),
                    ("kestrel", "Kestrel"),
                    ("wren", "Wren"),
                    ("rurik", "Rurik"),
                )
                with patch("src.world_director.httpx.AsyncClient", side_effect=AssertionError("Must not call HTTP")):
                    for _ in range(10):
                        for wid, mc_name in workers:
                            src = str(manifest[wid]["skin_source"])
                            await director._preseed_skinrestorer_file(mc_name, src, npc_id=wid)
                for wid, mc_name in workers:
                    uid = director._offline_uuid_str(mc_name)
                    seed_file = mc_dir / "world" / "skinrestorer" / f"{uid}.json"
                    self.assertTrue(seed_file.is_file(), f"Missing pre-seeded file for {mc_name}")
                    saved = json.loads(seed_file.read_text(encoding="utf-8"))
                    self.assertEqual(saved["argument"], manifest[wid]["texture_url"])
                    self.assertEqual(saved["value"]["signature"], manifest[wid]["signature"])
            finally:
                await mem.close()


if __name__ == "__main__":
    unittest.main()
