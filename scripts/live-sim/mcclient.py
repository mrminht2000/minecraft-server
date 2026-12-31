"""Minimal Minecraft client (offline mode, standard library only): a REAL player for the live simulation.

Carpet fake players count as NPCs for the mod, so they cannot stand in for people. This client logs in, stays
connected, chats and records what a player reads. The driver moves it with /tp over RCON.
Packet ids come from the server's own report (reports/packets.json), never from memory.
"""

from __future__ import annotations

import json
import math
import socket
import struct
import threading
import uuid
import zlib

import gametime as time


def varint(n: int) -> bytes:
    n &= 0xFFFFFFFF
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def mcstr(s: str) -> bytes:
    raw = s.encode("utf-8")
    return varint(len(raw)) + raw


def java_text(raw: bytes) -> str:
    """NBT strings are modified UTF-8: emoji arrive as two surrogates."""
    return raw.decode("utf-8", "surrogatepass").encode("utf-16", "surrogatepass").decode("utf-16", "replace")


class Buf:
    def __init__(self, data: bytes) -> None:
        self.d, self.i = data, 0

    def take(self, n: int) -> bytes:
        if self.i + n > len(self.d):
            raise EOFError
        self.i += n
        return self.d[self.i - n:self.i]

    def unpack(self, fmt: str):
        return struct.unpack(">" + fmt, self.take(struct.calcsize(">" + fmt)))

    def varint(self) -> int:
        n = shift = 0
        while True:
            b = self.take(1)[0]
            n |= (b & 0x7F) << shift
            if not b & 0x80:
                return n - (1 << 32) if n >= 1 << 31 else n
            shift += 7

    def string(self) -> str:
        return self.take(self.varint()).decode("utf-8", "replace")

    def nbt(self, tag: int | None = None):
        """Network NBT: the root has a type but no name."""
        t = self.take(1)[0] if tag is None else tag
        if t == 0:
            return None
        if t in (1, 2, 3, 4, 5, 6):
            return self.unpack("bhiqfd"[t - 1])[0]
        if t in (7, 11, 12):
            n = self.unpack("i")[0]
            return [self.unpack({7: "b", 11: "i", 12: "q"}[t])[0] for _ in range(n)]
        if t == 8:
            return java_text(self.take(self.unpack("H")[0]))
        if t == 9:
            et, n = self.take(1)[0], self.unpack("i")[0]
            return [self.nbt(et) for _ in range(n)]
        out = {}
        while (ct := self.take(1)[0]) != 0:
            key = java_text(self.take(self.unpack("H")[0]))
            out[key] = self.nbt(ct)
        return out


def plain(c) -> str:
    """Text of a chat component as the player reads it (translation keys keep their arguments)."""
    if c is None:
        return ""
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "".join(plain(x) for x in c)
    if not isinstance(c, dict):
        return str(c)
    s = plain(c.get("text", c.get("", "")))
    if "translate" in c:
        s += c["translate"] + "(" + ", ".join(plain(x) for x in c.get("with", []) or []) + ")"
    return s + "".join(plain(x) for x in c.get("extra", []) or [])


class SimPlayer:
    def __init__(self, name: str, packets: dict, host: str = "127.0.0.1", port: int = 25565) -> None:
        self.name, self.host, self.port = name, host, port
        self.ids = {
            (state, flow): {k.split(":", 1)[1]: v["protocol_id"] for k, v in flows.items()}
            for state, sides in packets.items() for flow, flows in sides.items()
        }
        self.names = {k: {v: n for n, v in ids.items()} for k, ids in self.ids.items()}
        self.state, self.threshold = "login", -1
        self.heard: list[tuple[float, str]] = []   # (time, text) of every chat line this player saw
        self.pos, self.rot = (0.0, 0.0, 0.0), (0.0, 0.0)
        self.health, self.deaths, self.unknown = 20.0, 0, []
        self.shown = {"boss_event": 0, "set_title_text": 0, "set_equipment": 0}     # how often this client was told
        self.ready, self.closed, self.why = threading.Event(), False, ""
        self.lock = threading.Lock()
        self.entities: dict[uuid.UUID, int] = {}   # what this client can see, for attack()
        self.seq = 0
        self.on_ground = True
        self.sparks: list[tuple[float, float, float]] = []   # where particles were shown to this player
        self.books, self.maps = 0, []   # how often a book opened; (map id, colours) of every picture sent
        self.seen: dict[int, int] = {}   # entity id -> entity type of everything this client was told about
        self.gone: list[int] = []
        self.blocks: dict[tuple[int, int, int], list[int]] = {}   # what single blocks were said to be, one after the other
        self.sky: list[tuple[int, float]] = []   # (event, level) of the weather it was told
        self.screen: tuple[int, int] | None = None   # (container id, state id) of the open window

    # --- wire -----------------------------------------------------------------------------------------------
    def _send(self, packet: str, body: bytes = b"") -> None:
        data = varint(self.ids[(self.state, "serverbound")][packet]) + body
        if self.threshold >= 0:
            data = (varint(len(data)) + zlib.compress(data)) if len(data) >= self.threshold else (b"\x00" + data)
        with self.lock:
            self.sock.sendall(varint(len(data)) + data)

    def _read_packet(self) -> tuple[str, Buf]:
        n = shift = 0
        while True:
            b = self._exact(1)[0]
            n |= (b & 0x7F) << shift
            if not b & 0x80:
                break
            shift += 7
        buf = Buf(self._exact(n))
        if self.threshold >= 0:
            size = buf.varint()
            if size:
                buf = Buf(zlib.decompress(buf.d[buf.i:]))
        pid = buf.varint()
        return self.names[(self.state, "clientbound")].get(pid, f"?{pid}"), buf

    def _exact(self, n: int) -> bytes:
        out = bytearray()
        while len(out) < n:
            part = self.sock.recv(n - len(out))
            if not part:
                raise ConnectionError("server closed the connection")
            out += part
        return bytes(out)

    # --- life ------------------------------------------------------------------------------------------------
    def protocol_version(self) -> int:
        with socket.create_connection((self.host, self.port), timeout=10) as s:
            self.sock = s
            head = varint(0) + varint(0) + mcstr(self.host) + struct.pack(">H", self.port) + varint(1)
            s.sendall(varint(len(head)) + head + b"\x01\x00")
            self.state, self.threshold = "status", -1
            _, buf = self._read_packet()
            return int(json.loads(buf.string())["version"]["protocol"])

    def join(self, timeout: float = 40.0) -> "SimPlayer":
        proto = self.protocol_version()
        self.sock = socket.create_connection((self.host, self.port), timeout=60)
        self.state, self.threshold, self.closed = "login", -1, False
        head = varint(0) + varint(proto) + mcstr(self.host) + struct.pack(">H", self.port) + varint(2)
        self.sock.sendall(varint(len(head)) + head)
        self._send("hello", mcstr(self.name) + uuid.uuid3(uuid.NAMESPACE_DNS, self.name).bytes)
        threading.Thread(target=self._loop, daemon=True, name=f"mc-{self.name}").start()
        if not self.ready.wait(timeout):
            raise RuntimeError(f"{self.name} did not get into the world: state={self.state} {self.why}")
        return self

    def leave(self) -> None:
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass

    def _loop(self) -> None:
        try:
            while not self.closed:
                name, buf = self._read_packet()
                try:
                    getattr(self, f"_{self.state}_packet")(name, buf)
                except (EOFError, KeyError, IndexError, UnicodeError) as exc:
                    self.unknown.append(f"{self.state}/{name}: {exc!r}")
        except Exception as exc:  # noqa: BLE001 - the driver reads why this player is gone
            self.why = self.why or repr(exc)
        self.closed = True

    def _ticks(self) -> None:
        """The server takes one position per client tick and ends the tick at client_tick_end."""
        try:
            while not self.closed:
                time.sleep(0.05)
                if self.state == "play":
                    self._send("move_player_pos_rot", struct.pack(">dddffb", *self.pos, *self.rot, 1 if self.on_ground else 0))
                    self._send("client_tick_end")
        except OSError:
            pass

    def _login_packet(self, name: str, buf: Buf) -> None:
        if name == "login_compression":
            self.threshold = buf.varint()
        elif name == "custom_query":
            self._send("custom_query_answer", varint(buf.varint()) + b"\x00")
        elif name == "login_finished":
            self._send("login_acknowledged")
            self.state = "configuration"
            self._client_information()
        elif name == "login_disconnect":
            self.why = "login refused: " + buf.string()

    def _client_information(self) -> None:
        self._send("client_information", mcstr("en_us") + b"\x08" + varint(0) + b"\x01\x7f" + varint(1) + b"\x00\x01" + varint(0))

    def _configuration_packet(self, name: str, buf: Buf) -> None:
        if name == "select_known_packs":
            self._send("select_known_packs", varint(0))
        elif name == "keep_alive":
            self._send("keep_alive", buf.take(8))
        elif name == "ping":
            self._send("pong", buf.take(4))
        elif name == "resource_pack_push":
            self._send("resource_pack", buf.take(16) + varint(1))
        elif name == "code_of_conduct":
            self._send("accept_code_of_conduct")
        elif name == "finish_configuration":
            self._send("finish_configuration")
            self.state = "play"
        elif name == "disconnect":
            self.why = "disconnected: " + plain(buf.nbt())

    def _play_packet(self, name: str, buf: Buf) -> None:
        if name == "keep_alive":
            self._send("keep_alive", buf.take(8))
        elif name == "ping":
            self._send("pong", buf.take(4))
        elif name == "chunk_batch_finished":
            self._send("chunk_batch_received", struct.pack(">f", 20.0))
        elif name == "player_position":
            tid = buf.varint()
            x, y, z, _, _, _, yaw, pitch = buf.unpack("ddddddff")
            flags = buf.unpack("i")[0]
            old = (*self.pos, *self.rot)
            now = [v + old[i] * (flags >> i & 1) for i, v in enumerate((x, y, z, yaw, pitch))]
            self.pos, self.rot = tuple(now[:3]), tuple(now[3:])
            self._send("accept_teleportation", varint(tid) + struct.pack(">dddff", *now))
            if not self.ready.is_set():
                if "player_loaded" in self.ids[("play", "serverbound")]:
                    self._send("player_loaded")
                threading.Thread(target=self._ticks, daemon=True, name=f"tick-{self.name}").start()
                self.ready.set()
        elif name == "set_health":
            self.health = buf.unpack("f")[0]
            if self.health <= 0:
                self.deaths += 1
                time.sleep(0.3)
                self._send("client_command", varint(0))
                if "player_loaded" in self.ids[("play", "serverbound")]:
                    self._send("player_loaded")
        elif name == "add_entity":
            eid = buf.varint()
            self.entities[uuid.UUID(bytes=buf.take(16))] = eid
            self.seen[eid] = buf.varint()
        elif name == "remove_entities":
            self.gone += [buf.varint() for _ in range(buf.varint())]
        elif name == "block_update":
            at = buf.unpack("Q")[0]
            x, y, z = at >> 38, at & 0xFFF, at >> 12 & 0x3FFFFFF
            self.blocks.setdefault((x - (1 << 26) * (x >> 25), y - 4096 * (y >> 11), z - (1 << 26) * (z >> 25)), []).append(buf.varint())
        elif name == "game_event":
            self.sky.append((buf.take(1)[0], buf.unpack("f")[0]))
        elif name == "open_book":
            self.books += 1
        elif name == "map_item_data":
            mid, _, _ = buf.varint(), buf.take(1), buf.take(1)
            if not buf.take(1)[0]:  # no signs on it
                width = buf.take(1)[0]
                if width:
                    height, _, _ = buf.take(3)
                    self.maps.append((mid, buf.take(buf.varint())))
        elif name == "level_particles":
            # where the position stands in the packet differs between versions: the first three numbers near the player are it
            for at in range(min(24, len(buf.d) - 24)):
                xyz = struct.unpack_from(">ddd", buf.d, at)
                if all(abs(v - w) < 64 and abs(v) > 1e-9 for v, w in zip(xyz, self.pos)):
                    self.sparks.append(xyz)
                    break
        elif name == "system_chat":
            text = plain(buf.nbt())
            overlay = buf.take(1)[0]
            self.heard.append((time.time(), ("[bar] " if overlay else "") + text))
        elif name in self.shown:
            self.shown[name] += 1
        elif name == "set_action_bar_text":
            self.heard.append((time.time(), "[bar] " + plain(buf.nbt())))
        elif name == "open_screen":
            self.screen = (buf.varint(), 0)
            buf.varint()
            self.heard.append((time.time(), "[window] " + plain(buf.nbt())))
        elif name == "container_set_content":
            cid, state = buf.varint(), buf.varint()
            if self.screen and self.screen[0] == cid:
                self.screen = (cid, state)
        elif name == "container_close":
            self.screen = None
        elif name == "disguised_chat":
            self.heard.append((time.time(), plain(buf.nbt())))
        elif name == "start_configuration":
            self._send("configuration_acknowledged")
            self.state = "configuration"
        elif name == "disconnect":
            self.why = "disconnected: " + plain(buf.nbt())

    # --- what a person does ---------------------------------------------------------------------------------
    def say(self, text: str) -> None:
        """Unsigned chat line, exactly what an offline-mode client sends."""
        now = int(time.real() * 1000)
        self._send("chat", mcstr(text[:256]) + struct.pack(">qq", now, 0) + b"\x00" + varint(0) + b"\x00\x00\x00" + b"\x01")

    def command(self, text: str) -> None:
        self._send("chat_command", mcstr(text))

    def look_at(self, x: float, y: float, z: float) -> None:
        """Eyes on a point (sent with the next tick)."""
        dx, dy, dz = x - self.pos[0], y - self.pos[1] - 1.62, z - self.pos[2]
        self.rot = (math.degrees(math.atan2(-dx, dz)), -math.degrees(math.atan2(dy, math.hypot(dx, dz))))

    def attack(self, target: uuid.UUID) -> bool:
        """One hit, checked by the server for reach and cooldown like any player's hit. False = not in sight."""
        eid = self.entities.get(target)
        if eid is None:
            return False
        self._send("attack", varint(eid))
        return True

    def hotbar(self, slot: int) -> None:
        self._send("set_carried_item", struct.pack(">h", slot))

    def use(self, offhand: bool = False) -> None:
        """Start using the held item: eat, block with a shield, draw a bow."""
        self.seq += 1
        self._send("use_item", varint(1 if offhand else 0) + varint(self.seq) + struct.pack(">ff", *self.rot))

    def click_block(self, x: int, y: int, z: int, sneak: bool = False, face: int = 1) -> None:
        """Right-click a block with the held item: its top, or another side (2 north, 3 south, 4 west, 5 east)."""
        self.seq += 1
        if sneak:
            self._send("player_input", b"\x20")
        pos = ((x & 0x3FFFFFF) << 38) | ((z & 0x3FFFFFF) << 12) | (y & 0xFFF)
        self._send("use_item_on", varint(0) + struct.pack(">Q", pos) + varint(face) + struct.pack(">fff", 0.5, 1.0, 0.5) + b"\x00\x00" + varint(self.seq))
        if sneak:
            self._send("player_input", b"\x00")

    def interact(self, target: uuid.UUID) -> bool:
        """Right-click an entity, for example to trade."""
        eid = self.entities.get(target)
        if eid is None:
            return False
        self._send("interact", varint(eid) + varint(0) + b"\x00" + b"\x00")  # the point as a packed vector: 0 = its origin
        return True

    def sneak(self, on: bool) -> None:
        self._send("player_input", bytes([0x20 if on else 0]))

    def trade(self, index: int) -> bool:
        """Pick an offer of the open trade window and shift-click its result."""
        if not self.screen:
            return False
        self._send("select_trade", varint(index))
        time.sleep(0.4)
        self._send("container_click", varint(self.screen[0]) + varint(self.screen[1]) + struct.pack(">hb", 2, 0) + varint(1) + b"\x00\x00")
        return True

    def close_window(self) -> None:
        if self.screen:
            self._send("container_close", varint(self.screen[0]))
            self.screen = None

    def release(self) -> None:
        """Stop using the item. RELEASE_USE_ITEM is 6 in 26.4.1; 5 is DROP_ITEM and throws the sword away."""
        self.seq += 1
        self._send("player_action", varint(6) + bytes(8) + b"\x00" + varint(self.seq))

    def heard_since(self, t: float) -> list[str]:
        return [m for ts, m in list(self.heard) if ts >= t]


if __name__ == "__main__":
    for n in (0, 1, 127, 128, 300, 2097151, 2147483647, -1):
        assert Buf(varint(n)).varint() == n
    nb = b"\x0a" + b"\x08\x00\x04text\x00\x02hi" + b"\x09\x00\x05extra\x08\x00\x00\x00\x01\x00\x01!" + b"\x00"
    assert plain(Buf(nb).nbt()) == "hi!"
    print("ok")
