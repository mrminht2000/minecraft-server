"""What the director takes from the server's folder, and what it only does there when asked."""

from __future__ import annotations

import json
import logging
import re
import tempfile
import unittest
import uuid
from pathlib import Path

from src.server_files import is_offline_server, operator_uuids, server_property, world_dir
from tests.fakes import FakeRcon, default_rcon_replies, make_director

ANN, BOB = uuid.UUID("069a79f4-44e9-4726-a5be-fca90e38aaf5"), uuid.UUID("61699b2e-d327-4a01-9f1e-0ea8c3f06bc6")


def nbt(uid: uuid.UUID) -> str:
    return "[I; " + ", ".join(str(int.from_bytes(uid.bytes[i:i + 4], "big", signed=True)) for i in range(0, 16, 4)) + "]"


class TestServerFiles(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()

    def _properties(self, text: str) -> None:
        (self.dir / "server.properties").write_text(text, encoding="utf-8")

    def test_the_folder_of_the_world(self) -> None:
        self.assertEqual(world_dir(self.dir), self.dir / "world", "no file")
        for line, name in (("level-name=world", "world"), ("level-name = My Realm ", "My Realm"), ("level-name=a\\:b\\u0063", None),
                           ("#level-name=old\nlevel-name=new", "new"), ("level-name=", "world"), ("level-name=../../etc", "world"),
                           ("level-name=..", "world"), ("level-name=.", "world"), ("level-name=C\\:/Windows", "world"), ("level-name=/etc", "world")):
            self._properties(f"motd=x\r\n{line}\r\npvp=true\r\n")
            with self.subTest(line=line):
                self.assertEqual(server_property(self.dir, "level-name"), "a:bc") if name is None else self.assertEqual(world_dir(self.dir), self.dir / name)

    def test_offline_only_when_it_says_so(self) -> None:
        self.assertFalse(is_offline_server(self.dir))
        for text, offline in (("online-mode=false", True), ("online-mode=FALSE", True), ("online-mode=true", False), ("online-mode=", False),
                              ("#online-mode=false", False), ("x-online-mode=false", False), ("motd=online-mode=false", False)):
            self._properties(text)
            self.assertEqual(is_offline_server(self.dir), offline, text)

    def test_broken_operator_files_name_nobody(self) -> None:
        self.assertEqual(operator_uuids(self.dir), set())
        for text in ("", "{", "{}", "null", "[1, null]", '[{"name": "Ann"}]', json.dumps([{"uuid": str(ANN), "level": 1}]),
                     json.dumps([{"uuid": str(ANN)}]), json.dumps([{"uuid": str(ANN), "level": True}]), json.dumps([{"uuid": "x", "level": 4}])):
            (self.dir / "ops.json").write_text(text, encoding="utf-8")
            self.assertEqual(operator_uuids(self.dir), set(), text)
        (self.dir / "ops.json").write_text(json.dumps([{"uuid": str(ANN), "level": 4}, {"uuid": str(BOB), "level": 2}]), encoding="utf-8")
        self.assertEqual(operator_uuids(self.dir), {ANN, BOB})


class TestConfigDoc(unittest.TestCase):
    def test_every_setting_is_in_the_guide(self) -> None:
        root = Path(__file__).resolve().parents[2]
        doc = root / "docs/living-world-npc/CONFIG.md"
        java = root / "mods-src/mc1-human-ai/src/main/java/dev/nguyenngocminh/mc1/humanai/ModConfig.java"
        if not doc.is_file() or not java.is_file():
            self.skipTest("only the director is here")
        text = doc.read_text(encoding="utf-8")
        for key, default in re.findall(r'(?:onOff|number)\("(\w+)", (\w+),', java.read_text(encoding="utf-8")):
            self.assertIn(f"| `{key}` | `{default}` |", text)
        source = "".join((root / "ai-director/src" / f).read_text(encoding="utf-8") for f in ("config.py", "combat_kits.py", "world_director.py"))
        keys = set(re.findall(r'(?:_env_\w+|environ\.get|getenv|_load_secret_or_file)\(\s*"([A-Z0-9_]+)"', source)) - {"LLM_ROUTING_ORDER"}  # an old name
        self.assertGreater(len(keys), 60)
        self.assertEqual({k for k in keys if f"`{k}`" not in text}, set())


class TestOnTheServer(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.mc = Path(tmp.name) / "mc"
        self.mc.mkdir()
        self.says: dict[str, str] = {}
        self.rcon = FakeRcon(replies={**default_rcon_replies(), "data get entity ": lambda cmd: self.says.get(cmd, "No entity was found")})
        self.tmp = Path(tmp.name)

    async def _director(self, **settings: object) -> object:
        d, mem, _, _ = await make_director(self.tmp, rcon=self.rcon, settings_overrides={"mc_data_dir": self.mc, **settings})
        self.addAsyncCleanup(mem.close)
        return d

    def _plays(self, name: str, uid: uuid.UUID, shown: str = "") -> None:
        self.says[f"data get entity {name} UUID"] = f"{shown or name} has the following entity data: {nbt(uid)}"

    async def test_an_operator_of_the_server_is_one_here(self) -> None:
        d = await self._director()
        self._plays("Ann", ANN)
        self.assertTrue(await d._is_op("adminop"), "named in OPS_USERS, as ever")
        self.assertFalse(await d._is_op("Ann"), "no ops.json")
        (self.mc / "ops.json").write_text(json.dumps([{"uuid": str(ANN), "name": "Ann", "level": 4}]), encoding="utf-8")
        self.assertTrue(await d._is_op("Ann"))
        self._plays("Ann", ANN, shown="[VIP] Ann")
        self.assertTrue(await d._is_op("Ann"), "with the prefix of a team")
        self._plays("Ann", BOB)
        self.assertFalse(await d._is_op("Ann"), "the name of an operator under another UUID")
        for other in ("Zed", "Annabel", "JoAnn", ".Ann", "Ann.B", "[Ann-x] Zed"):
            self._plays("Ann", ANN, shown=other)
            self.assertFalse(await d._is_op("Ann"), f"the reply about {other}")
        self._plays(".Ann", ANN)
        self.assertTrue(await d._is_op(".Ann"), "a name with a dot")
        for reply in ("", "No entity was found", "Ann has the following entity data: [I; 1, 2, 3]", "Ann has the following entity data: [I; 99999999999, 2, 3, 4]"):
            self.says["data get entity Ann UUID"] = reply
            self.assertFalse(await d._is_op("Ann"), reply)
        for name in ("@a", "Ann UUID", "", "@e[limit=1]"):
            self.assertFalse(await d._is_op(name), name)

    async def test_no_answer_makes_nobody_operator(self) -> None:
        d = await self._director()
        (self.mc / "ops.json").write_text(json.dumps([{"uuid": str(ANN), "level": 4}]), encoding="utf-8")

        def broken(_cmd: str) -> str:
            raise OSError("connection lost")

        self.rcon.replies["data get entity "] = broken
        self.assertFalse(await d._is_op("Ann"))

    async def test_lists_are_written_only_when_asked_and_offline(self) -> None:
        listed = {"whitelist_users": ("P01",), "ops_users": ("P01",)}
        for asked, properties, written in ((False, "online-mode=false", False), (True, "online-mode=true", False), (True, "", False), (True, "online-mode=false", True)):
            (self.mc / "server.properties").write_text(properties, encoding="utf-8")
            d = await self._director()
            d.settings = d.settings.__class__(mc_data_dir=self.mc, sync_whitelist_ops=asked, **listed)
            await d.sync_offline_whitelist_and_ops()
            with self.subTest(asked=asked, properties=properties):
                self.assertEqual([(self.mc / f).is_file() for f in ("whitelist.json", "ops.json")], [written, written])
        self.assertEqual({str(u) for u in operator_uuids(self.mc)}, {d._offline_uuid_str("P01")}, "and who stands there is operator")

    async def test_the_gamerule_is_left_alone_unless_asked(self) -> None:
        for asked in (False, True):
            d = await self._director(sync_sleep_percentage=asked)
            self.rcon.log.clear()
            await d._sync_real_player_sleep_percentage()
            self.assertEqual(any(c.startswith("gamerule") for c in self.rcon.log), asked)


if __name__ == "__main__":
    unittest.main()
