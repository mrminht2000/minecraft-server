"""Real-time async tailer for Minecraft latest.log (handles log rotation cleanly)."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Awaitable, Callable

from .rcon_client import PLAYER_NAME, AsyncRconClient

log = logging.getLogger("mc1.logwatch")

# Structured mod events are trusted ONLY when the marker directly follows the log header.
# Anywhere else in the line it is player-controlled text (chat, /me, item names, death messages).
# The header may name the logger: "(mc1-human-ai)" before or after the colon, or "[mc1-human-ai/]:".
MOD_EVENT_RE = re.compile(
    r"^\[[^\]]*\] \[[^\]]*/[A-Z]+\](?: \([^)]*\)|(?: \[[\w./-]*\])(?=:))?:? (?:\([^)]*\) )?\[MC1-HUMAN-AI\] (.*)$"
)

# What the mod says about people. The key is new with every start of the server and comes over RCON: a line which another
# mod or a player got into the log (a Discord message may hold a line break) does not know it.
PLAYER_EVENT_RE = re.compile(r"^PLAYER ([0-9a-f]{32}) (\{.*\})$")
KEYED_RE = re.compile(r"^(.*) #([0-9a-f]{32})$")  # every other line of the mod carries the key at its end
EVENT_KEY_RE = re.compile(r"^EVENTKEY ([0-9a-f]{32})\s*$")
PLAYER_KINDS = ("chat", "join", "leave", "death", "npc_death")

# Same rule for everything else: only text right after the header is the server's own sentence.
SERVER_LINE_RE = re.compile(r"^\[[^\]]*\] \[Server thread/INFO\]: (.*)$")

# Common death keywords in English/Vanilla death logs
DEATH_PHRASES = (
    " was slain by ",
    " was shot by ",
    " was blown up by ",
    " fell from a high place",
    " hit the ground too hard",
    " tried to swim in lava",
    " burned to death",
    " drowned",
    " suffocated in a wall",
    " went up in flames",
    " was killed by ",
    " starved to death",
    " fell out of the world",
    " withered away",
    " froze to death",
    " was impaled by ",
    " was fireballed by ",
    " experienced kinetic energy",
    # What the strong moves of the outlaws and the rest of the game say. The longer line comes before its own beginning.
    " was struck by lightning", " was smashed by ", " was speared by ", " was frozen to death by ", " was burned to a crisp",
    " was squashed by ", " was squished too much", " was skewered by a falling stalactite", " was impaled on a stalagmite",
    " was pummeled by ", " was obliterated by a sonically-charged shriek", " was roasted in dragon's breath",
    " was stung to death", " was pricked to death", " was poked to death by a sweet berry bush", " walked into a cactus",
    " walked into fire", " walked into the danger zone due to ", " discovered the floor was lava",
    " didn't want to live in the same world as ", " left the confines of this world", " fell off ", " fell while climbing",
    " fell too far", " was doomed to fall", " blew up", " was killed", " died",
)


DEATH_RE = re.compile(rf"^({PLAYER_NAME})(" + "|".join(re.escape(p) for p in DEATH_PHRASES) + r")(.*)$")


@dataclass
class LogEvent:
    kind: str  # "chat" | "join" | "leave" | "death" | "npc_provoked" | "npc_killed" | "match_report" | "npc_victory"
    player: str
    text: str
    key: str = ""  # of a PLAYER line; only MinecraftLogWatcher can tell whether it is the right one


def _player_event(key: str, raw: str) -> LogEvent | None:
    """A PLAYER line of the mod. The text is still what a player typed, or what a mob is called."""
    try:
        data = json.loads(raw)
        kind, name, text = data["kind"], data["name"], data["text"]
    except (ValueError, KeyError, TypeError):
        return None
    if kind not in PLAYER_KINDS or not isinstance(name, str) or not isinstance(text, str):
        return None
    if not re.fullmatch(PLAYER_NAME, name):
        if kind == "join":
            log.warning("The NPCs cannot hear %r: such a name cannot be used in commands.", name)
        return None
    if kind == "chat":
        # One line of valid text, as if it had been read from the log
        text = re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]+", " ", text).strip()
        return LogEvent(kind, name, text, key) if text else None
    if kind == "join":
        return LogEvent(kind, name, "joined", key)
    if kind == "leave":
        return LogEvent(kind, name, "left", key)
    if not text.startswith(name + " "):  # a kind of damage from another mod, for which the server has no words
        text = f"{name} died"
    return LogEvent(kind, name, re.sub(r"[^A-Za-z0-9_' .,+-]", "", text)[:100].strip(), key)


def parse_line_event(line: str) -> LogEvent | None:
    """Parse a single Minecraft latest.log line into a structured LogEvent (or None)."""
    line = line.strip()
    m_key = KEYED_RE.match(line) if MOD_EVENT_RE.match(line) else None
    ev = _parse_line_event(m_key[1] if m_key else line)
    if ev and m_key and not ev.key:
        ev.key = m_key[2]
    return ev


def _parse_line_event(line: str) -> LogEvent | None:
    m_mod = MOD_EVENT_RE.match(line)
    m_player = PLAYER_EVENT_RE.match(m_mod.group(1)) if m_mod else None
    if m_player:
        return _player_event(m_player.group(1), m_player.group(2))

    # Ignore our own RCON command echoes & Chunky logs (do NOT skip all "System chat:" because
    # Minecraft 26.4.1 logs player joins, leaves & deaths under "System chat: <Player> ..."!)
    if "[RCON " in line or "[Rcon:" in line or "[Chunky]" in line:
        return None

    # Fast-path structured hooks emitted directly by our server-side mc1-human-ai mod
    if m_mod:
        payload = m_mod.group(1).strip()
        m_prov = re.match(r"^PROVOKED\s+([A-Za-z0-9_.+-]+)\s+BY\s+([A-Za-z0-9_.+-]+)\s+FROM\s+([A-Z]+)$", payload)
        if m_prov:
            bot_name, attacker, old_stance = m_prov.group(1), m_prov.group(2), m_prov.group(3)
            return LogEvent("npc_provoked", attacker, f"{bot_name}|{old_stance}")
        m_kill = re.match(
            r"^(?:KILLED|SURRENDERED)\s+([A-Za-z0-9_.+-]+)\s+(?:BY|TO)\s+([A-Za-z0-9_.+-]+)"
            r"(?:\s+MODE\s+(FULL|BASIC_ONLY|NONE))?"
            r"(?:\s+AT\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+(-?\d+(?:\.\d+)?)\s+DIM\s+([a-z0-9_.:-]+))?$",
            payload,
        )
        if m_kill:
            bot_name, killer, mode = m_kill.group(1), m_kill.group(2), (m_kill.group(3) or "FULL")
            if m_kill.group(4) is not None:
                text = f"{bot_name}|{mode}|{m_kill.group(4)}|{m_kill.group(5)}|{m_kill.group(6)}|{m_kill.group(7)}"
            else:
                text = f"{bot_name}|{mode}"
            return LogEvent("npc_surrendered" if payload.startswith("SURRENDERED") else "npc_killed", killer, text)
        m_struck = re.match(r"^DUEL_STRUCK ([A-Za-z0-9_.+-]+) BY ([A-Za-z0-9_.+-]+)$", payload)
        if m_struck:
            return LogEvent("duel_struck", m_struck[2], m_struck[1])
        m_race = re.match(r"^RACE_END ([A-Za-z0-9_.+-]+) VS ([A-Za-z0-9_.+-]+) (WON|LOST|LEFT)$", payload)
        if m_race:
            return LogEvent("race_end", m_race[2], f"{m_race[1]}|{m_race[3]}")
        m_vic_afk = re.match(r"^NPC_VICTORY_AFK\s+([A-Za-z0-9_.+-]+)\s+OVER\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_vic_afk:
            return LogEvent("npc_victory_afk", m_vic_afk.group(2), m_vic_afk.group(1))
        m_vic = re.match(r"^NPC_VICTORY\s+([A-Za-z0-9_.+-]+)\s+OVER\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_vic:
            return LogEvent("npc_victory", m_vic.group(2), m_vic.group(1))
        m_massault = re.match(r"^MERCHANT_ASSAULT\s+([A-Za-z0-9_.+-]+)\s+BY\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_massault:
            return LogEvent("merchant_assault", m_massault.group(2), m_massault.group(1))
        m_dis_n = re.match(
            r"^DISENGAGE_NEUTRAL\s+([A-Za-z0-9_.+-]+)\s+FROM\s+([A-Za-z0-9_.+-]+)\s+REASON\s+(\S+)$",
            payload,
        )
        if m_dis_n:
            return LogEvent("npc_disengage_neutral", m_dis_n.group(2), f"{m_dis_n.group(1)}|{m_dis_n.group(3)}")
        m_spar = re.match(r"^SPAR_END\s+([A-Za-z0-9_.+-]+)\s+VS\s+([A-Za-z0-9_.+-]+)\s+(WON|LOST|LEFT)$", payload)
        if m_spar:
            return LogEvent("spar_end", m_spar.group(2), f"{m_spar.group(1)}|{m_spar.group(3)}")
        m_dis = re.match(r"^DISENGAGE\s+([A-Za-z0-9_.+-]+)\s+FROM\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_dis:
            return LogEvent("npc_disengage", m_dis.group(2), m_dis.group(1))
        m_sw = re.match(r"^GOD_SECOND_WIND\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_sw:
            return LogEvent("god_second_wind", m_sw.group(1), "")
        m_wi = re.match(r"^WORKER_INTERRUPTED\s+([A-Za-z0-9_.+-]+)\s+owner=([A-Za-z0-9_.+-]+)\s+reason=(\S+)$", payload)
        if m_wi:
            return LogEvent("worker_interrupted", m_wi.group(2), f"{m_wi.group(1)}|{m_wi.group(3)}")
        m_ww = re.match(r"^WORKER_WAKE\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_ww:
            return LogEvent("worker_wake", m_ww.group(2), f"{m_ww.group(1)}|{m_ww.group(3)}")
        m_wbo = re.match(r"^WORKER_BOND\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+([a-z]+)\s+(\d)$", payload)
        if m_wbo:
            return LogEvent("worker_bond", m_wbo.group(2), f"{m_wbo.group(1)}|{m_wbo.group(3)}|{m_wbo.group(4)}")
        m_wlp = re.match(r"^WORKER_LOW_PAY\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+remaining=(-?\d+)$", payload)
        if m_wlp:
            return LogEvent("worker_low_pay", m_wlp.group(2), f"{m_wlp.group(1)}|{m_wlp.group(3)}")
        m_wpf = re.match(r"^WORKER_PRODUCE_FULL\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_wpf:
            return LogEvent("worker_produce_full", m_wpf.group(2), m_wpf.group(1))
        m_oe = re.match(
            r"^ODETTE_ENCOUNTER\s+([A-Za-z0-9_.+-]+)\s+fee=(\d+)\s+cap=(\d+)\s+tier=(\d+)\s+x=(-?\d+)\s+y=(-?\d+)\s+z=(-?\d+)$",
            payload,
        )
        if m_oe:
            return LogEvent(
                "odette_encounter",
                m_oe.group(1),
                f"{m_oe.group(2)}|{m_oe.group(3)}|{m_oe.group(4)}|{m_oe.group(5)}|{m_oe.group(6)}|{m_oe.group(7)}",
            )
        m_otu = re.match(r"^ODETTE_TIER_UP\s+([A-Za-z0-9_.+-]+)\s+tier=(\d+)\s+fee=(\d+)\s+cap=(\d+)$", payload)
        if m_otu:
            return LogEvent("odette_tier_up", m_otu.group(1), f"{m_otu.group(2)}|{m_otu.group(3)}|{m_otu.group(4)}")
        m_opf = re.match(r"^ODETTE_PAYBOX_FULL\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_opf:
            return LogEvent("odette_paybox_full", m_opf.group(2), m_opf.group(1))
        m_osr = re.match(r"^ODETTE_STOP_REASON\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+(\S+)$", payload)
        if m_osr:
            return LogEvent("odette_stop_reason", m_osr.group(2), f"{m_osr.group(1)}|{m_osr.group(3)}")
        m_oqp = re.match(r"^ODETTE_QUEST_PROGRESS\s+([A-Za-z0-9_.+-]+)\s+(\S+)\s+(\d+/\d+)$", payload)
        if m_oqp:
            return LogEvent("odette_quest_progress", m_oqp.group(1), f"{m_oqp.group(2)}|{m_oqp.group(3)}")
        m_dsr = re.match(r"^(DORIN|WORKER)_STOP_REASON\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+(\S+)(?:\s+@(-?\d+,-?\d+,-?\d+))?$", payload)
        if m_dsr:
            coords = m_dsr.group(5) or ""
            return LogEvent(f"{m_dsr.group(1).lower()}_stop_reason", m_dsr.group(3), f"{m_dsr.group(2)}|{m_dsr.group(4)}|{coords}")
        m_dcv = re.match(r"^DORIN_CAVE\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+([a-z_]+)\s+([A-Za-z0-9_:=, -]+)$", payload)
        if m_dcv:
            return LogEvent("dorin_cave", m_dcv.group(2), f"{m_dcv.group(1)}|{m_dcv.group(3)}|{m_dcv.group(4)}")
        m_omv = re.match(r"^ODETTE_MOVE\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+(moved=\d+ failed=\d+ refund=\d+)$", payload)
        if m_omv:
            return LogEvent("odette_move", m_omv.group(2), f"{m_omv.group(1)}|{m_omv.group(3)}")
        m_cat = re.match(r"^CATALOG_PRICE\s+([A-Za-z0-9_.+-]+)\s+([a-z0-9_-]{1,64})$", payload)
        if m_cat:
            return LogEvent("catalog_price", m_cat.group(1), m_cat.group(2))
        m_ppl = re.match(r"^CATALOG_PEOPLE\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_ppl:
            return LogEvent("catalog_people", m_ppl.group(1), "")
        m_tac = re.match(r"^ALLY_TACTIC\s+([A-Za-z0-9_.+-]+)\s+([a-z]+)\s+([A-Z]+)$", payload)
        if m_tac:
            return LogEvent("ally_tactic", m_tac.group(1), f"{m_tac.group(2)}|{m_tac.group(3).lower()}")
        m_dtm = re.match(r"^DORIN_TORCH_MISSING\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_dtm:
            return LogEvent("dorin_torch_missing", m_dtm.group(2), m_dtm.group(1))
        m_doe = re.match(r"^DORIN_ORE_EXPOSED\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+([a-z0-9_:]+)\s+step=(\d+)$", payload)
        if m_doe:
            return LogEvent("dorin_ore_exposed", m_doe.group(2), f"{m_doe.group(1)}|{m_doe.group(3)}|{m_doe.group(4)}")
        m_dpr = re.match(r"^DORIN_PICKAXE_RETURNED\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_dpr:
            return LogEvent("dorin_pickaxe_returned", m_dpr.group(2), m_dpr.group(1))
        m_kh = re.match(r"^KESTREL_HINT\s+(\S+)\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z]+)\s+(\d+)$", payload)
        if m_kh:
            return LogEvent("kestrel_hint", m_kh.group(2), f"{m_kh.group(1)}|{m_kh.group(3)}|{m_kh.group(4)}")
        m_kmg = re.match(r"^KESTREL_MAP_GIVEN\s+(\S+)\s+([A-Za-z0-9_.+-]+)\s+(\S+)$", payload)
        if m_kmg:
            return LogEvent("kestrel_map_given", m_kmg.group(2), f"{m_kmg.group(1)}|{m_kmg.group(3)}")
        m_ktd = re.match(r"^KESTREL_TRIP_DONE\s+(\S+)\s+([A-Za-z0-9_.+-]+)\s+(\S+)\s+refund=(\d+)$", payload)
        if m_ktd:
            return LogEvent("kestrel_trip_done", m_ktd.group(2), f"{m_ktd.group(1)}|{m_ktd.group(3)}|{m_ktd.group(4)}")
        m_kga = re.match(r"^KESTREL_GUIDE_ARRIVED\s+(\S+)\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_kga:
            return LogEvent("kestrel_guide_arrived", m_kga.group(2), m_kga.group(1))
        m_wil = re.match(r"^WORKER_IDLE_LOGOUT\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)$", payload)
        if m_wil:
            return LogEvent("worker_idle_logout", m_wil.group(2), f"{m_wil.group(1)}|{m_wil.group(3)}")
        m_bdone = re.match(
            r"^BUILDER_DONE\s+([A-Za-z0-9_.+-]+)\s+owner=([A-Za-z0-9_.+-]+)\s+mode=(\S+)\s+ops=(\d+)$",
            payload,
        )
        if m_bdone:
            return LogEvent(
                "builder_done",
                m_bdone.group(2),
                f"{m_bdone.group(1)}|{m_bdone.group(3)}|{m_bdone.group(4)}",
            )
        m_wexp = re.match(r"^WORKER_EXPIRED\s+(\S+)$", payload)
        if m_wexp:
            return LogEvent("worker_expired", "system", m_wexp.group(1))
        m_navr = re.match(
            r"^NAV_RESCUE\s+([A-Za-z0-9_.+-]+)\s+x=(-?\d+)\s+y=(-?\d+)\s+z=(-?\d+)\s+dim=([a-z0-9_.:-]+)$",
            payload,
        )
        if m_navr:
            return LogEvent(
                "nav_rescue",
                m_navr.group(1),
                f"{m_navr.group(2)}|{m_navr.group(3)}|{m_navr.group(4)}|{m_navr.group(5)}",
            )
        m_mercy = re.match(r"^MERCY ([A-Za-z0-9_.+-]+) (SPARES) ([A-Za-z0-9_.+-]+)$", payload) or re.match(
            r"^(MERCY_(?:REFUSED|BETRAYED|BROKEN)) ([A-Za-z0-9_.+-]+) BY ([A-Za-z0-9_.+-]+)$", payload)
        if m_mercy:
            bot_name, what = (m_mercy[1], m_mercy[2]) if m_mercy[2] == "SPARES" else (m_mercy[2], m_mercy[1])
            return LogEvent("mercy", m_mercy[3], f"{bot_name}|{what}")
        if payload.startswith("FIGHT_SHARES "):
            return LogEvent("fight_shares", "system", payload[len("FIGHT_SHARES ") :].strip())
        if payload.startswith("MATCH_REPORT "):
            return LogEvent("match_report", "system", payload[len("MATCH_REPORT ") :].strip())
        m_chal = re.match(r"^CHALLENGE ([A-Za-z0-9_.+-]+) TO ([A-Za-z0-9_.+-]+)$", payload)
        if m_chal:
            return LogEvent("npc_challenge", m_chal.group(2), m_chal.group(1))
        m_draw = re.match(r"^MATCH_DRAW (\w+) (\{.*\})$", payload)
        if m_draw:
            return LogEvent("match_draw", "system", f"{m_draw.group(1)}|{m_draw.group(2)}")
        m_cue = re.match(r"^COMBAT_CUE\s+([A-Za-z0-9_.+-]+)\s+([A-Za-z0-9_.+-]+)\s+([A-Z_]+)$", payload)
        if m_cue:
            return LogEvent("combat_cue", m_cue.group(2), f"{m_cue.group(1)}|{m_cue.group(3)}")
        m_big = re.match(r"^BIG_MOVE\s+([A-Za-z0-9_.+-]+)\s+([a-z_]+)\s+(LAND|CANCEL)$", payload)
        if m_big:
            return LogEvent("big_move", "system", f"{m_big.group(1)}|{m_big.group(2)}|{m_big.group(3)}")
        if payload.startswith("COMBAT_SNAPSHOT "):
            return LogEvent("combat_snapshot", "system", payload[len("COMBAT_SNAPSHOT ") :].strip())
        return None

    m_line = SERVER_LINE_RE.match(line.strip())
    if not m_line:
        return None

    body = m_line.group(1).strip()
    # Strip MC 26.4.1 offline-mode / system prefixes (`System chat: `, `[Not Secure] `, `[Secure] `)
    changed = True
    while changed:
        changed = False
        for prefix in ("System chat: ", "[Not Secure] ", "[Secure] "):
            if body.startswith(prefix):
                body = body[len(prefix) :].strip()
                changed = True
    if not body or body.startswith("[✦") or body.startswith("[Valoria]"):
        return None

    # A player who stood still for a while is shown as "[AFK] Anna", also while she talks and when she leaves
    body = re.sub(r"^(<?)\[AFK\] ", r"\1", body)
    m_chat = re.match(rf"^<({PLAYER_NAME})>\s+(.+)$", body)
    if m_chat:
        player, msg = m_chat.group(1), m_chat.group(2).strip()
        if msg:
            return LogEvent("chat", player, msg)
        return None

    m_join = re.match(rf"^({PLAYER_NAME}) joined the game$", body)
    if m_join:
        return LogEvent("join", m_join.group(1), "joined")

    m_leave = re.match(rf"^({PLAYER_NAME}) left the game$", body)
    if m_leave:
        return LogEvent("leave", m_leave.group(1), "left")

    m_death = DEATH_RE.match(body)
    if m_death:
        # Mob and weapon names are free player text, and this line ends up in NPC prompts: keep a short plain cause.
        cause = m_death.group(3).split(" using ", 1)[0] if m_death.group(2).endswith(" by ") else ""
        cause = re.sub(r"[^A-Za-z0-9_' ]", "", cause)[:24].strip()
        return LogEvent("death", m_death.group(1), f"{m_death.group(1)}{m_death.group(2)}{cause}".strip())
    return None


class MinecraftLogWatcher:
    def __init__(
        self, log_path: Path, on_event: Callable[[LogEvent], Awaitable[None]], rcon: AsyncRconClient | None = None
    ) -> None:
        self.log_path = log_path
        self.on_event = on_event
        self.rcon = rcon
        self._key, self._key_epoch = "", -1  # of the running mod, and the RCON connection on which it was asked for
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run(self) -> None:
        log.info("Starting real-time log watcher on %s", self.log_path)
        while not self._stop.is_set():
            if not self.log_path.exists():
                await asyncio.sleep(2.0)
                continue

            try:
                stat = self.log_path.stat()
                inode = stat.st_ino
                pending_buf = ""
                with self.log_path.open("r", encoding="utf-8", errors="replace", newline="\n") as fh:
                    # Jump to end of file so we don't replay historical chat on container restart
                    fh.seek(0, 2)
                    while not self._stop.is_set():
                        chunk = fh.readline()
                        if chunk:
                            if not chunk.endswith("\n"):
                                pending_buf += chunk
                                continue
                            full_line = (pending_buf + chunk).rstrip("\r\n")
                            pending_buf = ""
                            try:
                                await self._handle_line(full_line)
                            except Exception as exc:  # noqa: BLE001
                                log.exception("Event handler error for line %r: %s", full_line[:160], exc)
                            continue

                        await asyncio.sleep(0.15)
                        # Check for log rotation or truncation
                        try:
                            cur = self.log_path.stat()
                            if cur.st_ino != inode or cur.st_size < fh.tell():
                                log.info("Detected latest.log rotation/truncation; reopening.")
                                pending_buf = ""
                                break
                        except FileNotFoundError:
                            pending_buf = ""
                            break
            except Exception as exc:  # noqa: BLE001
                log.warning("Log watcher error (%s); retrying in 2s", exc)
                await asyncio.sleep(2.0)

    async def _handle_line(self, line: str) -> None:
        ev = parse_line_event(line)
        # A mod with a key reports people itself: the game's own line about the same thing (key "") is then not for us,
        # and with an older mod it is all there is. So nothing counts twice, and what the mod did not write itself pays nobody.
        if ev is not None and ev.key == await self._event_key(ev.key):
            await self.on_event(ev)

    async def _event_key(self, seen: str) -> str:
        """The key of the running mod, "" for one without. Asked again after a new connection and for an unknown key: the
        server may have started anew."""
        if self.rcon is None or (self._key_epoch == self.rcon.connect_epoch and seen in ("", self._key)):
            return self._key
        try:
            m = EVENT_KEY_RE.match(await self.rcon.command("humanai eventkey") or "")
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not ask the mod for its event key: %s", exc)
            return self._key
        self._key, self._key_epoch = m.group(1) if m else "", self.rcon.connect_epoch
        return self._key
