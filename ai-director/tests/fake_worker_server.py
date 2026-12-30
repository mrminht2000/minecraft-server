"""A small stand-in for the mod's worker commands: contracts live here, as they do on the real server."""

from __future__ import annotations

import re
from typing import Any

from tests.fakes import FakeRcon, default_rcon_replies


BOND_FROM = (0, 32, 128, 384, 1024)


class WorkerServer(FakeRcon):
    """Answers `humanai worker|mira|tomas|odette|dorin|kestrel ...` from state; everything else like FakeRcon."""

    def __init__(self, players: list[str], positions: dict[str, tuple[float, float, float]] | None = None, **kw: Any) -> None:
        super().__init__(replies=default_rcon_replies(players=players, positions=positions, **kw))
        self.contracts: dict[str, dict[str, Any]] = {}
        self.selection: dict[str, tuple[str, str]] = {}
        self.knows_chest_list = True
        self.chest_in_sight: dict[str, str] = {}
        self.bots: set[str] = set()
        self.bot_names: dict[str, str] = {}
        self.players = players
        self.dry_cells: list[tuple[int, int, int]] | None = None  # None: every cell is dry ground
        self.refuse: dict[str, str] = {}  # command prefix -> ERR reply
        self.down = False  # every command fails
        self.down_before = ""  # the connection dies just before a command containing this ...
        self.down_after = ""  # ... or right after it was carried out
        self.trips: dict[str, dict[str, Any]] = {}
        self.max_online = 6
        self.dist = 1200
        self.quests_done: list[str] = []
        self.villagers = "VILLAGERS minecraft:farmer"
        self.wands: set[str] = set()  # players who carry a Surveyor's Wand
        self.floor_in_sight: dict[str, str] = {}  # player -> the free cell where a chest would stand
        self.kits: set[str] = set()  # chests the mod put down, "x,y,z"
        self.move = {"n": 0, "placed": 0, "fee": 0, "untraded": 0}
        self.goods: set[str] = set()  # chests with something in them
        self.gone: set[str] = set()  # broken chests
        self.knows_chest_orders = True  # False: a server mod from before players chose the chests
        self.look: dict[str, str] = {}  # player -> the cells he looks at, "x,y,z/x,y,z" for a double chest
        self.feet: dict[str, str] = {}
        self.knows_caving = True  # False: a server mod from before Dorin went caving
        self.knows_bonds = True  # False: a server mod from before workers knew their employers
        self.bonds: dict[str, int] = {}  # "type:owner" -> Emeralds paid
        self.together = False  # as the director told it last
        self.cave = {"fee": 0, "paid": 0, "ore": 0, "torches": 0, "bond": 10, "free": "true"}

    async def command(self, cmd: str) -> str:
        self.down = self.down or bool(self.down_before and self.down_before in cmd)
        if self.down:
            raise RuntimeError("connection lost")
        reply = await super().command(cmd)
        self.down = bool(self.down_after and self.down_after in cmd)
        if self.down:
            raise RuntimeError("reply lost")
        return reply

    def _reply(self, cmd: str) -> str:
        reply = self._answer(cmd)
        if reply is None:
            return super()._reply(cmd)
        self.log.append(cmd)
        return reply

    def ran(self, prefix: str) -> list[str]:
        return [c for c in self.log if c.startswith(prefix)]

    def said(self) -> str:
        """Everything players were shown so far."""
        return "\n".join(c for c in self.log if "tellraw" in c or " actionbar " in c)

    def _answer(self, cmd: str) -> str | None:
        for prefix, reply in self.refuse.items():
            if cmd.startswith(prefix):
                return reply
        if cmd == "list":
            names = [*self.players, *(f"⛏ [Miner] {b}" for b in sorted(self.bots))]  # with the team prefix, as in the Tab list
            return f"There are {len(names)} of a max of 20 players online: {', '.join(names)}"
        m = re.match(r"player (\S+) (spawn|kill)", cmd)
        if m:
            (self.bots.add if m[2] == "spawn" else self.bots.discard)(m[1])
            return ""
        m = re.match(r"execute in \S+ positioned (-?\d+) (-?\d+) (-?\d+) if block", cmd)
        if m:
            ok = self.dry_cells is None or (int(m[1]), int(m[2]), int(m[3])) in self.dry_cells
            return "Test passed" if ok else "Test failed"
        if "Surveyor's Wand" in cmd and cmd.startswith(("clear ", "give ")):
            player = cmd.split()[1]
            if cmd.startswith("give "):
                self.wands.add(player)
                return "Gave 1 [Wand]"
            return f"Found 1 matching item(s) on player {player}" if player in self.wands else f"No items were found on player {player}"
        if not cmd.startswith("humanai "):
            return None
        words = cmd.split()
        handler = getattr(self, f"_{words[1]}", None)
        return handler(words[2:], cmd) if handler else None

    def _together(self, w: list[str], cmd: str) -> str:
        self.together = w == ["true"] if w else self.together
        return f"TOGETHER {str(self.together).lower()}"

    # -- humanai worker ...
    def _worker(self, w: list[str], cmd: str) -> str:
        op = w[0]
        if op == "create":
            cid = f"{w[1]}-{w[3].lower()}"
            if cid in self.contracts:
                return f"ERR exists id={cid}"
            self.contracts[cid] = {
                "id": cid, "type": w[1], "worker": w[2], "owner": w[3], "mult": "1.00", "credit": 0,
                "wages": 0, "escrow": 0, "paused": "false", "reason": "none", "unpaid": "false", "closing": "false",
                "units": 0, "funds": 0, "has": set(), "turn": "true", "held": "false", "dim": "minecraft:overworld",
                "at": "none", "zone": None, "allow": {}, "feeding": "false", "cap": 24, "chests": {},
                "boxes": [],
            }
            if w[1] == "dorin" and self.knows_caving:
                self.contracts[cid]["cave"] = 0
            return f"CREATED id={cid} worker={self.contracts[cid]['worker']} extra=false mult=1.00"
        if op == "sel":
            sel = self.selection.get(w[1])
            return f"SEL dim=minecraft:overworld pos1={sel[0]} pos2={sel[1]}" if sel else "SEL none"
        if op == "list":
            return " | ".join([f"WORKER_LIST n={len(self.contracts)}", *(self._describe(c) for c in self.contracts.values())])
        if op == "status" and len(w) == 1:
            return f"WORKERS mode=rotate count={len(self.contracts)} maxOnline={self.max_online} online={len(self.bots)}"
        if op == "queue":
            return f"QUEUE type={w[1]} owner={w[2]} pos=1 etaMin=12"
        if op == "register" and len(w) == 3:
            self.bot_names[w[2]] = w[1]
        if op in {"config", "syncprices", "register", "unregister"}:
            return "OK"
        if op == "bond":
            if not self.knows_bonds:
                return "Unknown or incomplete command, see below for error"
            points = self.bonds.get(f"{w[1]}:{w[2].lower()}", 0)
            level = sum(points >= n for n in BOND_FROM[1:])
            c = self.contracts.get(f"{w[1]}-{w[2].lower()}")
            return (f"BOND type={w[1]} owner={w[2]} points={points} level={level} off={5 * level} fast={10 * level} "
                    f"next={BOND_FROM[level + 1] if level < 4 else 0} mult={round(100 * float(c['mult'])) if c else 100}"
                    + (f" field={(64, 96, 128, 192, 256)[level]}" if w[1] == "tomas" else ""))
        if op == "glow":
            if len(w) < 3:
                return "GLOW aim"
            c = self.contracts[w[2]]
            areas = len(c["boxes"]) + bool(c["zone"] and c["type"] in {"mira", "odette"}) + bool(c.get("tunnel"))
            return f"GLOW chests={len(c['chests'])} areas={areas}"
        if op == "chests":
            if not self.knows_chest_list:
                return "Unknown or incomplete command, see below for error"
            c = self.contracts.get(f"{w[2]}-{w[1].lower()}") or next((o for o in self.contracts.values() if self.together and o["type"] == w[2]), None)
            if c is None and w[2] != "bram":
                return "ERR not_found"
            at: dict[str, list[str]] = {}
            for role, pos in (c or {"chests": {}})["chests"].items():
                at.setdefault(pos, []).append(role.split("+")[0])
            seen = self.look.get(w[1], self.chest_in_sight.get(w[1], "")).split("/")
            look = next((n for n, pos in enumerate(at, 1) if pos in seen), 0 if seen != [""] else -1)
            return " ".join([f"CHESTS look={look} feet={self.feet.get(w[1], '0,64,0')}", *(f"c{n}={'+'.join(r)}@{pos}" for n, (pos, r) in enumerate(at.items(), 1))])
        c = self.contracts.get(w[1])
        if c is None:
            return "ERR not_found"
        if op == "status":
            return "WORKER " + self._describe(c)
        if op == "stop":
            del self.contracts[w[1]]
            for at in c["chests"].values():
                self._release(at)
            self.bots.discard(self._bot(c))
            return f"STOPPED id={w[1]} refund=0 items={c['escrow']} emeralds={c['credit']} escrow_left=0"
        if op == "called":
            return f"CALLED id={w[1]}"
        if op == "resume" and c["reason"] == "no_zone":
            return "ERR no_zone"
        if op == "places":
            zone = [("area", c["zone"])] if c["zone"] and c["type"] in {"mira", "odette"} else []
            return " ".join([
                f"PLACES id={w[1]}", f"feet={self.feet.get(w[2], '900,64,900')}", f"look={self.look.get(w[2], '901,63,900')}",
                *(f"{role.split('+')[0]}@{at}" for role, at in c["chests"].items()),
                *(f"{kind}@{','.join(str(v) for v in box)}" for kind, box in (*c["boxes"], *zone)),
                *([f"tunnel@{c['tunnel']}"] if c.get("tunnel") else []),
            ])
        if op == "forget":
            return self._forget(c, w[2], ",".join(w[3:6]))
        if op in {"pause", "resume"}:
            c["paused"], c["reason"] = ("true", w[2]) if op == "pause" else ("false", "none")
            return f"{op.upper()}D id={w[1]}"
        if op == "setzone":
            c["zone"] = tuple(int(v) for v in w[3:9])
            c["at"] = ",".join(w[3:6])
            return f"ZONE_SET id={w[1]}"
        if op in {"placechest", "takechest"} and not self.knows_chest_orders:
            return "Unknown or incomplete command, see below for error"
        if op == "placechest":
            at = self.floor_in_sight.get(w[3])
            if not at:
                return "ERR no_space"
            reply = self._chest(c, w[2], at.split(","))
            self.kits.add(at)
            return reply.replace("CHEST_SET", "CHEST_PLACED")
        if op == "takechest":
            at = self.chest_in_sight.get(w[2], "")
            if at not in self.kits:
                return "ERR no_kit_there"
            if any(at in o["chests"].values() for o in self.contracts.values() if o is not c):
                return "ERR kit_shared"
            if at in self.goods:
                return "ERR kit_not_empty"
            self._forget(c, "chest", at)
            self._release(at)
            return f"CHEST_TAKEN id={w[1]} pos={at}"
        if op == "usechest":
            pos = self.chest_in_sight.get(w[3])
            return self._chest(c, w[2], pos.split(",")) if pos else "ERR no_chest_in_sight"
        if op == "setchest":
            return self._chest(c, w[2], w[3:6])
        if op == "acceptprices":
            c["held"] = "false"
            return f"PRICES_ACCEPTED id={w[1]}"
        return "ERR bad_command"

    def _forget(self, c: dict[str, Any], kind: str, at: str) -> str:
        if kind == "chest":
            gone = [role for role, pos in c["chests"].items() if pos == at]
            for role in gone:
                del c["chests"][role]
                c["has"].discard(role)
        elif kind == "area":
            gone, c["zone"] = [c["zone"]], None
            c.update(paused="true", reason="no_zone")
        else:
            gone = [b for b in c["boxes"] if b[0] == kind and ",".join(str(v) for v in b[1][:3]) == at]
            c["boxes"] = [b for b in c["boxes"] if b not in gone]
            if kind == "pen":
                c["has"].discard("pen")
        return f"FORGOTTEN id={c['id']} kind={kind}" if gone else "ERR not_used"

    def _release(self, at: str) -> None:
        if at in self.kits - self.goods and not any(at in o["chests"].values() for o in self.contracts.values()):
            self.kits.discard(at)

    def _chest(self, c: dict[str, Any], role: str, pos: list[str]) -> str:
        at, crew = ",".join(pos), self.contracts.values()
        if role == "drop" and any(o["chests"].get("pay") == at for o in crew):
            return "ERR same_as_pay"
        if role == "pay" and any(o["chests"].get("drop") == at for o in crew):
            return "ERR same_as_drop"
        if not self.together and any(at in o["chests"].values() for o in crew if o["owner"] != c["owner"]):
            return "ERR claimed_by:other"
        plain, more = role.rstrip("+"), role.endswith("+")
        key = f"{plain}+{len(c['chests'])}" if more and plain in c["chests"] else plain  # one more, or the first
        old = c["chests"].get(key, "")
        c["has"].add(plain)
        c["chests"][key] = at
        self._release(old)
        if c["at"] == "none":
            c["at"] = ",".join(pos)
        return f"CHEST_SET id={c['id']} role={role} pos={at}"

    def _bot(self, c: dict[str, Any]) -> str:
        """The server finds a bot by its worker id, or by the name registered for that id."""
        return self.bot_names.get(c["worker"], c["worker"].capitalize())

    def _describe(self, c: dict[str, Any]) -> str:
        shown = {k: v for k, v in c.items() if k not in {"zone", "allow", "chests", "feeding", "cap", "plan", "boxes", "sales", "ripe"}}
        if c["type"] == "tomas" and "fields" not in c:
            shown["fields"] = sum(kind == "field" for kind, _ in c["boxes"])
        shown["has"] = "+".join(sorted(r for r in c["has"] if c["chests"].get(r) not in self.gone)) or "none"
        shown["online"] = str(self._bot(c) in self.bots).lower()
        return " ".join(f"{k}={v}" for k, v in shown.items())

    # -- humanai <type> ...
    def _typed(self, w: list[str]) -> tuple[str, dict[str, Any] | None]:
        return w[0], self.contracts.get(w[1]) if len(w) > 1 else None

    def _mira(self, w: list[str], cmd: str) -> str:
        op, c = self._typed(w)
        if op in {"flag", "synccats"}:
            return "OK"
        if c is None:
            return "ERR not_found_or_not_mira"
        if op == "label":
            c["label"] = " ".join(w[3:])
            return f"LABELED id={c['id']} drop=false misc=false cats=wood"
        if op == "unlabel":
            return f"UNLABELED id={c['id']}" if c.pop("label", None) else "ERR no_label_there"
        if op == "propose":
            return "PROPOSAL 1,64,1=wood;3,64,1=stone"
        return f"MIRA_{op.upper()} id={c['id']} phase=IDLE"

    def _tomas(self, w: list[str], cmd: str) -> str:
        op, c = self._typed(w)
        if op in {"flag", "releaseall"}:
            return "OK"
        if c is None:
            return "ERR not_found_or_not_tomas"
        if op in {"addfield", "setpen"}:
            a, b = ([int(v) for v in w[i:i + 3]] for i in (2, 5))
            box = (*map(min, a, b), *map(max, a, b))
            c["boxes"].append(("field" if op == "addfield" else "pen", box))
        if op == "setpen":
            c["has"].add("pen")
        if op == "feeding":
            c["feeding"], c["cap"] = w[2], int(w[3])
        return f"TOMAS id={c['id']} feeding={c['feeding']} cap={c['cap']} paused=false{c.get('ripe', '')}"

    def _dorin_cave(self, w: list[str]) -> str:
        """`humanai dorin cave start|do|status`: the pay chest pays from `funds`; time stands still."""
        op, c, trip = w[0], self.contracts.get(w[1]), self.cave
        if c is None:
            return "ERR not_found"
        if op == "status":
            return (f"CAVE id={c['id']} minutes={c['cave']} torches={trip['torches']} ore={trip['ore']} bond={trip['bond']} "
                    f"need=60 free={trip['free']}")
        if op == "start":
            minutes, fee, paid = int(w[2]), int(w[3]), w[4] == "true"
            if not paid and c["funds"] < fee:
                return f"ERR insufficient_funds need={fee} have={c['funds']}"
            c["funds"] -= 0 if paid else fee
            c["cave"] += minutes
            if len(w) > 5:
                c["cavewith"] = w[5]
            trip.update(fee=trip["fee"] + fee, paid=trip["paid"] + minutes, torches=trip["torches"] + minutes // 20 * 128)
            return f"CAVE_STARTED id={c['id']} minutes={c['cave']}"
        order = w[2]
        if order == "wait":
            return f"CAVE_WAITS id={c['id']}"
        if order in {"give", "giveall"}:
            given, trip["ore"] = trip["ore"], 0
            return f"CAVE_GAVE n={given} left=0"
        if not c["cave"]:
            return "ERR cave_none"
        if order == "end":
            refund, given = trip["fee"] * c["cave"] // trip["paid"], trip["ore"]
            c["credit"] += refund
            c["cave"] = 0
            trip.update(fee=0, paid=0, ore=0, torches=0)
            return f"CAVE_ENDED refund={refund} gave={given} left=0"
        return f"CAVE_MODE mode={'stay' if order == 'halt' else order}"

    def _dorin(self, w: list[str], cmd: str) -> str:
        if w[0] == "cave":
            return self._dorin_cave(w[1:]) if self.knows_caving else "Unknown or incomplete command, see below for error"
        op, c = self._typed(w)
        if op in {"flag", "synccfg"}:
            return "OK"
        if c is None:
            return "ERR not_found_or_not_dorin"
        plan = c.setdefault("plan", [])
        if op == "setstart":
            c["at"], c["start"] = ",".join(w[2:5]), ",".join(w[2:5])
        elif op == "clearsegments":
            plan.clear()
        elif op == "addsegment":
            plan.append(tuple(w[2:6]))
            c["has"].add("plan")
        elif op == "start" and not plan:
            return "ERR missing_plan"
        return f"DORIN id={c['id']} step={c.get('step', '0/9' if plan else '0/0')}"

    def _move(self, w: list[str]) -> str:
        """`humanai odette move ...`: `self.move` is what the player has pointed at."""
        op, c = w[0], self.contracts.get(w[1])
        if c is None:
            return "ERR not_found_or_not_odette"
        if op == "begin":
            return f"MOVE_BEGIN id={w[1]}"
        if op == "cancel":
            return "MOVE_CANCELLED left=0"
        if op == "quote":
            return "MOVE " + " ".join(f"{k}={v}" for k, v in self.move.items())
        if int(w[3]) != self.move["fee"]:
            return "ERR move_changed"
        if w[4] == "false":
            if c["funds"] < int(w[3]):
                return f"ERR insufficient_funds need={w[3]} have={c['funds']}"
            c["funds"] -= int(w[3])
        return f"MOVE_STARTED n={self.move['n']}"

    def _odette(self, w: list[str], cmd: str) -> str:
        op, c = self._typed(w)
        if op == "completequest":
            if w[2] in self.quests_done:
                return f"QUEST_ALREADY_CREDITED qid={w[2]}"
            self.quests_done.append(w[2])
            return f"QUEST_CREDITED qid={w[2]} affinity=150"
        if op == "setquest":
            return f"ODETTE_QUEST_SET qid={w[2]}"
        if op == "villagers":
            return self.villagers
        if op in {"flag", "synccfg", "cooldown"}:
            return "OK"
        if op == "move":
            return self._move(w[1:])
        if c is None:
            return "ERR not_found_or_not_odette"
        if op == "allow":
            c["allow"][w[2].strip('"')] = int(w[3])
        if op == "reported":
            c["sales"] = c["sales"].replace("done=no_stock", "done=told").replace("done=daily_cap", "done=told")
        if op == "revoke" and c["allow"].pop(w[2].strip('"'), None) is None:
            return f"ERR not_allowed item={w[2]}"
        return f"ODETTE id={c['id']} fee=30 cap=32 earnedToday=10 escrow=0 allows={len(c['allow'])} paused=false{c.get('sales', '')}"

    def _kestrel(self, w: list[str], cmd: str) -> str:
        op = w[0]
        if op == "flag":
            return "OK"
        if op == "affinity":
            return f"KESTREL_AFFINITY player={w[1]} value=0"
        if op == "list":
            return f"KESTREL_COUNT={sum(not t['done'] for t in self.trips.values())} flag=true"
        if op == "dispatch":
            tid = f"kt-{len(self.trips) + 1}"
            self.trips[tid] = {"owner": w[1], "service": w[2], "target": w[3].strip('"'), "paid": int(w[-1]), "done": False}
            price = -(-self.dist // 500) if w[2] == "guide" else int(w[-1])
            return f"KESTREL_DISPATCH id={tid} found=true dist={self.dist} durSec=300 cost={w[-1]} price={price}"
        trip = self.trips.get(w[1])
        if trip is None:
            return "ERR not_found"
        if op == "cancel":
            if trip["done"]:
                return "ERR already_closed"
            trip["done"] = True
            return f"KESTREL_CANCELLED id={w[1]}"
        return f"KESTREL id={w[1]} delivered={str(trip['done']).lower()}{trip.get('more', '')}"
