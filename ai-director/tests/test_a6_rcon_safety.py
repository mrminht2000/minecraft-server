"""A6 tests: RCON never retries side-effecting commands, enforces 1446B cap, ignores stale packets & reassembles fragments."""

from __future__ import annotations

import asyncio
import struct
import unittest

from src.rcon_client import PACKET_AUTH, PACKET_AUTH_RESPONSE, PACKET_RESPONSE, AsyncRconClient, RconError


def _pack(req_id: int, ptype: int, body: str) -> bytes:
    raw = struct.pack("<ii", req_id, ptype) + body.encode("utf-8") + b"\x00\x00"
    return struct.pack("<i", len(raw)) + raw


class TestA6RconSafety(unittest.IsolatedAsyncioTestCase):
    async def test_slow_give_runs_once_while_slow_list_retries(self) -> None:
        seen: list[str] = []
        list_calls = 0

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal list_calls
            try:
                while True:
                    raw_len = await reader.readexactly(4)
                    (plen,) = struct.unpack("<i", raw_len)
                    data = await reader.readexactly(plen)
                    rid, ptype = struct.unpack("<ii", data[:8])
                    cmd = data[8:-2].decode("utf-8")
                    if ptype == PACKET_AUTH:
                        writer.write(_pack(rid, PACKET_AUTH_RESPONSE, ""))
                        await writer.drain()
                        continue
                    seen.append(cmd)
                    if cmd.startswith("give "):
                        await asyncio.sleep(0.4)  # Exceeds client 0.15s timeout
                        writer.write(_pack(rid, PACKET_RESPONSE, "Gave 1"))
                        await writer.drain()
                    elif cmd == "list":
                        list_calls += 1
                        if list_calls == 1:
                            await asyncio.sleep(0.4)  # Timeout first attempt -> should retry!
                        else:
                            writer.write(_pack(rid, PACKET_RESPONSE, "There are 1 of 20: P01"))
                            await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionResetError):
                pass
            finally:
                writer.close()

        srv = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        client = AsyncRconClient("127.0.0.1", port, "pw", timeout=0.15)
        try:
            with self.assertRaises(RconError):
                await client.command("give P01 minecraft:emerald 5")
            self.assertEqual([c for c in seen if c.startswith("give ")], ["give P01 minecraft:emerald 5"])

            res = await client.command("list")
            self.assertIn("P01", res)
            self.assertEqual(list_calls, 2)
        finally:
            await client.close()
            srv.close()
            await srv.wait_closed()

    async def test_oversize_command_rejected_without_dropping_connection_and_fragments_reassembled(self) -> None:
        connects = 0

        async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            nonlocal connects
            connects += 1
            try:
                while True:
                    raw_len = await reader.readexactly(4)
                    (plen,) = struct.unpack("<i", raw_len)
                    data = await reader.readexactly(plen)
                    rid, ptype = struct.unpack("<ii", data[:8])
                    cmd = data[8:-2].decode("utf-8")
                    if ptype == PACKET_AUTH:
                        writer.write(_pack(rid, PACKET_AUTH_RESPONSE, ""))
                        await writer.drain()
                        continue
                    if cmd == "list":
                        # Send 1 stale packet from an earlier id, then 2 fragments of 3900B + 100B
                        writer.write(_pack(rid - 1, PACKET_RESPONSE, "STALE"))
                        writer.write(_pack(rid, PACKET_RESPONSE, "A" * 3900))
                        writer.write(_pack(rid, PACKET_RESPONSE, "B" * 100))
                        await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionResetError):
                pass
            finally:
                writer.close()

        srv = await asyncio.start_server(handle, "127.0.0.1", 0)
        port = srv.sockets[0].getsockname()[1]
        client = AsyncRconClient("127.0.0.1", port, "pw", timeout=1.0)
        try:
            res = await client.command("list")
            self.assertEqual(len(res), 4000)
            self.assertTrue(res.startswith("AAAA") and res.endswith("BBBB"))

            # Oversize command must raise RconError WITHOUT closing connection
            with self.assertRaises(RconError):
                await client.command("say " + "X" * 1500)
            # Subsequent command reuses existing connection (connects stays 1)
            res2 = await client.command("list")
            self.assertEqual(len(res2), 4000)
            self.assertEqual(connects, 1)
        finally:
            await client.close()
            srv.close()
            await srv.wait_closed()


if __name__ == "__main__":
    unittest.main()
