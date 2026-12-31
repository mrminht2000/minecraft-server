"""Hired workers (Mira, Tomas, Odette, Dorin, Kestrel): hiring, chat, wake-ups and payments on the Python side.

Java owns the contracts. A contract is always looked up there by `<type>-<owner>`, so a director restart or a second
employer never takes control away from the owner. Players only ever see lines from messages.yaml or in-character talk.
"""

from __future__ import annotations

from .spawn_toggle import npc_operation
from .purchase_ledger import npc_purchase, transfer_purchase, purchase_handoff_committed

import asyncio
import json
import logging
import math
import random
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import yaml

from .combat_harness import inspect_player_gear
from .guardrails import compass_direction, sanitize_player
from .log_watcher import LogEvent
from .fallback_engine import asks_buyer, asks_ware_use, is_follow_up, wanted_elsewhere, who_sells
from .lore import asks_moves, asks_weather, chat_topic, is_question_like, tells_something
from .personality import is_guild_traitor
from .rcon_client import MAX_RCON_CMD_BYTES, QUIET_TAG, listed_names
from .worker_chat import (
    ALL_GOODS,
    SellOrder,
    adds_chest,
    asks_again,
    complains,
    corrected,
    means_other_chest,
    talks_of_digging,
    wished_trade,
    ChestQuestion,
    asks_about_chests,
    chest_question,
    chest_role_named,
    moves_to_chest,
    names_material_chest,
    ore_depth,
    WorkerProactiveLimiter,
    CHANGING_INTENTS,
    ForgetOrder,
    TunnelPart,
    WorkerChatContext,
    _clean,
    asks_about_hiring,
    asks_about_trade,
    asks_bond,
    build_worker_llm_context,
    detect_worker_chat_intent,
    hiring_topics,
    is_asking,
    is_chest_order,
    is_consent,
    is_declining,
    is_hire_order,
    is_pay_for_all,
    is_polite_request,
    is_question,
    is_refusal,
    is_sell_command,
    is_start_word,
    is_stop_order,
    looks_for_someone,
    wants_work_done,
    mentions,
    parse_chest_label,
    parse_companion_tier,
    parse_chest_role,
    parse_forget_order,
    parse_list_places,
    parse_place_chest,
    parse_same_chest,
    parse_sell_order,
    parse_tunnel_plan,
    picks_chest,
    strip_tags,
    takes_chest_away,
    wants_new_tunnel,
    wants_wand,
)

log = logging.getLogger("mc1.workers")

CONTRACT_TYPES = ("mira", "tomas", "odette", "dorin")
_WORKER_TYPES = (*CONTRACT_TYPES, "kestrel")
_BOND_TYPES = ("mira", "tomas", "dorin", "bram")  # the others grow by rules of their own
_MAX_BRAM_DISCOUNT = 40  # percent, Cedric's friendship and Bram's own together
BRAM_TOOLS = {"apprentice": 0, "journeyman": 1, "grandmaster": 3}  # H6BramPolicy.toolLevel
# People click the ground: the area reaches as many blocks above it, for chests on shelves, crops and animals.
_ZONE_ROOM = {"mira": 6, "odette": 6, "pen": 2}
_ZONE_LIMITS = {"mira": (128, 64, 128), "tomas": (64, 16, 64), "odette": (128, 64, 128)}
_COMPANIONS = ("sera", "finn", "elara", "garrick")
_HIRE_TOOLS = {
    "hire_mira": "barnaby", "hire_tomas": "freya", "hire_dorin": "orin", "hire_kestrel": "aldric",
    "hire_builder": "cedric", "hire_companion": "thorne",
}
_HIRED_THROUGH = {t.removeprefix("hire_").replace("builder", "bram"): m for t, m in _HIRE_TOOLS.items()}
_INFO_INTENTS = frozenset({"chat", "status", "broker_status", "queue_status", "ask_price"})
_ASKS_HOW = re.compile(r"^(?:how|lam sao|lam the nao|cach nao)\b|\b(?:lam sao|the nao)$")
_HOW_TO = {  # "how do I add a second field?": the words and steps that do it
    "add_field": "next_area", "expand_zone": "next_area", "set_pen": "tomas_need_pen", "label_chest": "next_label",
    "allow_sell": "next_sell", "pause": "how_pause", "resume": "next_continue", "stop": "how_stop",
}
# What each worker can be told, in words that are understood for sure. The language model puts other words into these.
_SAY = {
    "odette": ("sell wheat and carrots", "sell all crops", "sell all vegetables", "sell all meat", "sell all fish", "sell all food", "sell all ores",
               "sell all mob drops", "sell everything except diamonds", "sell only wheat", "sell wheat and keep 64", "stop selling wheat", "move villagers",
               "task today", "pause", "continue", "status", "which chests do you use", "show me your area"),
    "mira": ("this chest is for wood and stone", "this chest is for everything else", "propose a layout", "pause", "continue", "status", "which chests do you use", "show me your area"),
    "tomas": ("use bone meal", "no bone meal", "feed the animals", "stop feeding", "add this field", "this is the pen", "cap the pen at 12",
              "pause", "continue", "status", "which chests do you use", "show me your area"),
    "dorin": ("dig north 60 blocks 2x3", "dig stairs down to y -58, then a tunnel north 64 blocks", "dig stairs up 20 blocks", "new tunnel from here, dig east 40 blocks",
              "dig for diamonds", "mine ores", "leave the ores", "discard cobble", "keep cobble", "come caving with me", "pause", "continue", "status",
              "which chests do you use", "show me your area"),
}
_BUILDER_NAMES = ("Bram", "builder", "a builder", "thợ xây", "thợ")
_CONFIRM_SEC = 60.0
_WAIT_SEC = 1200.0  # one game day: how long Odette waits for an answer and Kestrel for a trip
_MAX_BLOCKS_FROM_ZONE = 48  # the mod sends a worker away beyond 64 blocks from the site (WRONG_SITE_BLOCKS)
_UNKNOWN_COMMAND = ("Unknown or incomplete command", "Incorrect argument", " must not be ", "Expected ")
# A server reply that slipped into a spoken line would look like this.
_RAW_REPLY = re.compile(r"\bERR\b|\b(?:id|phase|escrow|paused|reason)=|\bSTOPPED\b")
_WET_OR_BURNING = ("water", "lava", "seagrass", "tall_seagrass", "bubble_column", "fire", "soul_fire")
_BAD_FLOORS = ("#minecraft:replaceable", "#minecraft:leaves", "minecraft:magma_block", "minecraft:cactus", "minecraft:campfire")
_WAND = (
    'minecraft:stick[minecraft:custom_name={text:"Guild Surveyor\'s Wand",color:"gold",bold:true},'
    "minecraft:enchantment_glint_override=true]"
)
_WAND_WAIT_SEC = 300
_LAND = ("field", "pen", "area")
_SHOWN_LAND = (*_LAND, "tunnel")
_LOOK_DIRECTIONS = ("south", "west", "north", "east")
# Stops that end only with a word from the owner, and reports of a worker that is not stopped but has nothing it can do.
_NEEDS_CONTINUE = ("owner", "obstacle", "chest_no_permit", "no_cobble", "output_missing", "inactive_7d", "error")
_STUCK = ("no_labels", "no_room", "no_seed", "no_permit")
# The chest each trade needs besides the pay chest, and what a stop says about a chest that is not there.
_TRADE_CHEST = {"mira": "drop", "tomas": "produce", "dorin": "output", "odette": "stock"}
_STOP_CHEST = {"unpaid": "pay", "no_paybox": "pay", "produce_missing": "produce", "output_missing": "output", "no_seed": "supply",
               "drop_missing": "drop", "stock_missing": "stock"}
_GOODS = ("produce", "output", "drop", "stock")
# Chests of which a trade may have several, one after the other; a "+" behind the role adds one. Those in _LISTS always add.
_SEVERAL = {"tomas": ("produce", "supply"), "dorin": ("output", "supply"), "odette": ("pay",)}
_LISTS = {"mira": ("drop",), "odette": ("stock",), "tomas": ("seeds",)}
_FULL_CHEST = {"produce_full": "produce", "output_full": "output", "paybox_full": "pay"}

_KESTREL_PLACES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("end city", "end cities", "thành phố end"), "minecraft:end_city"),
    (("stronghold", "pháo đài end", "cổng end"), "minecraft:stronghold"),
    (("ancient city", "thành phố cổ"), "minecraft:ancient_city"),
    (("trial chamber", "trial chambers", "hầm thử thách"), "minecraft:trial_chambers"),
    (("mansion", "woodland mansion", "biệt thự"), "minecraft:mansion"),
    (("monument", "ocean monument", "đền biển"), "minecraft:monument"),
    (("bastion", "pháo đài piglin"), "minecraft:bastion_remnant"),
    (("fortress", "nether fortress", "pháo đài địa ngục"), "minecraft:fortress"),
    (("buried treasure", "treasure", "kho báu"), "minecraft:buried_treasure"),
    (("ruined portal", "cổng đổ nát", "cổng hỏng"), "minecraft:ruined_portal"),
    (("shipwreck", "tàu đắm", "xác tàu"), "minecraft:shipwreck"),
    (("outpost", "pillager outpost", "tiền đồn"), "minecraft:pillager_outpost"),
    (("desert village", "village desert", "làng sa mạc"), "minecraft:village_desert"),
    (("savanna village", "village savanna", "làng thảo nguyên"), "minecraft:village_savanna"),
    (("snowy village", "village snowy", "làng tuyết"), "minecraft:village_snowy"),
    (("taiga village", "village taiga", "làng taiga"), "minecraft:village_taiga"),
    (("village", "làng"), "minecraft:village_plains"),
    (("temple", "temples", "pyramids", "đền"), "minecraft:desert_pyramid"),
    (("desert temple", "desert pyramid", "pyramid", "đền sa mạc", "kim tự tháp"), "minecraft:desert_pyramid"),
    (("jungle temple", "jungle pyramid", "đền rừng", "đền rừng rậm"), "minecraft:jungle_pyramid"),
    (("cherry", "cherry grove", "anh đào"), "biome:minecraft:cherry_grove"),
    (("jungle", "rừng rậm"), "biome:minecraft:jungle"),
    (("desert", "sa mạc"), "biome:minecraft:desert"),
    (("swamp", "đầm lầy"), "biome:minecraft:swamp"),
    (("badlands", "mesa"), "biome:minecraft:badlands"),
    (("pale garden",), "biome:minecraft:pale_garden"),
    (("mushroom", "mushroom fields", "nấm", "đảo nấm"), "biome:minecraft:mushroom_fields"),
    (("deep dark",), "biome:minecraft:deep_dark"),
    (("taiga",), "biome:minecraft:taiga"),
    (("plains", "đồng bằng"), "biome:minecraft:plains"),
)


class WorkerRefused(Exception):
    """The server understood the request and said no; `code` is its machine-readable reason."""

    def __init__(self, reply: str) -> None:
        super().__init__(reply)
        self.code = re.split(r"[\s:]", reply[4:].strip(), maxsplit=1)[0].lower()


class WorkerUnreachable(Exception):
    """No usable answer: RCON is down or the server mod does not know the command."""


def parse_record(text: str) -> dict[str, str]:
    return dict(tok.split("=", 1) for tok in text.split() if "=" in tok)


_ASKS_STATE = re.compile(r"\bwhere (?:is|s|are)\b|\b(?:busy|free|available|taken)\b|\bo dau\b|\b(?:ban|ranh) (?:khong|chua|viec)\b")
_ASKS_TIME = re.compile(r"\bwhat (?:time|hour|day)\b|\bis it (?:night|day|late|dark)\b|\bmay gio\b|\bngay may\b|\bngay hay dem\b")
_HIRED_BEFORE = re.compile(r"\b(?:i|we) (?:have |already |just )*hired\b|\bda thue\b|\bthue (?:\w+ )+(?:roi|hom qua)$")


def _asks_about(message: str) -> bool:
    plain = _clean(strip_tags(message))
    return is_question(message) or is_question_like(message) or bool(re.search(r"\btell me\b.*\babout\b|\b(?:ke|noi|biet gi) ve\b|\bla ai\b|\bgioi thieu\b|\bintroduce\b|\b(?:guide|take|lead|bring)\b", plain))


class WorkerDeskMixin:
    """Mixed into WorldDirector, which provides rcon, memory, settings, guardrails, messages and NPC helpers."""

    def _init_worker_desk(self) -> None:
        self._active_workers: dict[str, dict[str, Any]] = {}  # worker id -> bots believed online, for skins and auras only
        self._worker_wake_queue: list[tuple[str, str, str]] = []
        self._last_worker_spawn_at: float = -1e9
        self._last_worker_minute_at: float = 0.0
        self._last_worker_sync_try_at: float = -1e9
        self._worker_synced_epoch: int | None = None
        self._worker_reconciled_epoch: int | None = None
        self._own_bot_names = True
        self._worker_pending_summaries: dict[str, list[WorkerChatContext]] = {}
        self._worker_lock = asyncio.Lock()
        self._pending_worker_confirms: dict[str, dict[str, Any]] = {}
        self._pending_hire_offers: dict[str, dict[str, Any]] = {}
        self._open_saved = ""
        self._odette_pending_offers: dict[str, dict[str, Any]] = {}
        self._odette_daily_state: dict[str, dict[str, Any]] = {}
        self._kestrel_last_busy_at: float = 0.0
        self._worker_talk_at: dict[str, float] = {}
        self._crew_names: dict[str, str] = {}  # "owner:type" -> name of the worker, as last listed
        self._asked_last_at: dict[str, float] = {}  # player -> when anybody last asked him something a bare "yes" may answer
        self._answering: set[str] = set()  # players a worker is answering right now
        self._funds_asked_at: dict[str, float] = {}  # contract -> when the owner last heard that the pay chest is empty
        self._villager_choices: dict[str, float] = {}  # player -> since when he points out villagers to Odette
        self._chest_asked_of: dict[str, str] = {}  # the same key -> who was asked
        self._chest_taken_last: dict[str, tuple[str, str, float]] = {}  # player -> (contract, role, when): "no, the other chest"
        self._crew_spoke: dict[str, str] = {}  # contract -> who gave the last order
        self._chest_asked_at: dict[str, float] = {}  # "contract:role" -> when the owner last heard that question
        self._odette_told_at: dict[str, float] = {}  # player -> when he last heard that her order is done
        self._idle_words = WorkerProactiveLimiter()  # for workers and companions alike
        self._near_at: dict[tuple[str, str], float] = {}  # (worker, owner) -> when they were last side by side, 0.0 = he was away
        self._companion_moment: dict[str, tuple[str, float]] = {}  # owner -> ("won" or "dusk", worth a word until then)
        self._idle_retry_at: dict[str, float] = {}  # owner -> not before this, he was fighting
        self._mira_custom_cats: dict[str, list[str]] = self._load_mira_categories_json()

    # ------------------------------------------------------------------ basics

    def _is_worker_enabled(self, worker_id: str) -> bool:
        """True only for a known worker character whose feature flag is on."""
        wid = worker_id.strip().lower()
        if wid == "bram":
            return self.settings.bram_contract_v2
        ch = self.worker_catalog.characters.get(wid)
        return bool(ch and getattr(self.settings, f"worker_{ch.get('worker_type', '')}", False))

    def _worker_char(self, wid: str) -> dict[str, Any]:
        return self.worker_catalog.characters.get(wid) or {"id": wid, "mc_name": wid.capitalize()}

    def _worker_name(self, wid: str) -> str:
        """The bot's in-game name. A server mod that cannot map it to the worker id gets the id itself as name."""
        return str(self._worker_char(wid)["mc_name"]) if self._own_bot_names else wid.capitalize()

    def _worker_first_name(self, wid: str) -> str:
        return str(self._worker_char(wid).get("display_name", wid.capitalize())).split()[0]

    def _wmsg(self, key: str, **kwargs: Any) -> str:
        return self._msg(f"worker_{key}", **kwargs)

    async def _worker_say(self, player: str, wid: str, text: str, *, ambient: bool = False) -> None:
        """What the worker answers, seen by its employer only. Long answers become several chat lines, never a cut one."""
        ch = self._worker_char(wid)
        p = sanitize_player(player)
        self._idle_words.note(wid, p, time.time())
        parts = [""]
        for sentence in re.split(r"\n|(?<=[.?!]) ", text):
            if parts[-1] and len(parts[-1]) + len(sentence) > 180:
                parts.append("")
            parts[-1] = f"{parts[-1]} {sentence}".strip()
        if self._wmsg("next_funds") in text:
            self._funds_asked_at[f"{ch.get('worker_type', wid)}-{p.lower()}"] = time.time()
        if not ambient:  # also what he reports unasked: "why?" is about that
            await self.memory.add_turn(wid, p, "assistant", " ".join(text.split()))
        host = self._worker_name(wid) if wid in self._active_workers else None
        for part in parts:
            await self.rcon.npc_say(
                p, str(ch.get("display_name", ch["mc_name"])), str(ch.get("title", "")), str(ch.get("chat_color", "gold")),
                part, str(ch.get("icon", "✦")), to_player=p, bubble_host=host, ambient=ambient,
            )

    async def _worker_cmd(self, cmd: str) -> str:
        """Run a worker command; every ERR and every missing answer becomes an exception, never text for a player."""
        try:
            reply = (await self.rcon.command(cmd) or "").strip()
        except Exception as exc:  # noqa: BLE001
            raise WorkerUnreachable(str(exc)) from exc
        if reply.startswith("ERR"):
            raise WorkerRefused(reply)
        if not reply or any(u in reply for u in _UNKNOWN_COMMAND):
            raise WorkerUnreachable(f"no usable reply to {cmd[:60]!r}")
        return reply

    def _refusal_line(self, exc: WorkerRefused) -> str:
        key = f"worker_err_{exc.code}"
        if key not in self.messages.messages:
            log.warning("Worker request refused without a player text: %s", exc)
            key = "worker_err_generic"
        if exc.code == "too_far" and self._is_worker_enabled("mira"):
            return f"{self._msg(key)}\n{self._wmsg('mira_carries')}"
        return self._msg(key)

    async def _worker_contract(self, player: str, wtype: str, *, shared: bool = True) -> dict[str, str] | None:
        """The live contract as the server knows it, or None when there is none. The player's own one goes first; among
        friends (`shared`) another's will do, and "with" says who speaks."""
        try:
            return parse_record(await self._worker_cmd(f"humanai worker status {wtype}-{sanitize_player(player).lower()}"))
        except WorkerRefused as exc:
            if exc.code != "not_found":
                raise WorkerUnreachable(str(exc)) from exc
        if not (shared and self.together):
            return None
        theirs = next((c for c in await self._list_worker_contracts() if c.get("type") == wtype), None)
        return {**theirs, "with": sanitize_player(player)} if theirs else None

    async def _list_worker_contracts(self) -> list[dict[str, str]]:
        try:
            raw = await self._worker_cmd("humanai worker list")
        except WorkerRefused as exc:
            raise WorkerUnreachable(str(exc)) from exc
        return [c for c in (parse_record(part) for part in raw.split(" | ")[1:]) if c.get("closing") != "true"]

    # ------------------------------------------------------------------ hiring needs consent

    def _drop_stale_hire_offer(self, player: str, message: str) -> None:
        """Any message that does not answer the offer changes the topic, so a later "ok" cannot hire anyone."""
        if not (is_consent(message) or is_refusal(message)):
            self._pending_hire_offers.pop(player.lower(), None)

    async def _gate_hire(
        self, player: str, npc_id: str, message: str, tool: str, args: dict[str, Any]
    ) -> tuple[str, dict[str, Any], str]:
        """Turn a hire wish into (tool, args, speech). Only a clear yes to an offer or an explicit order hires."""
        offer = self._pending_hire_offers.pop(player.lower(), None)
        if offer and offer["npc_id"] == npc_id and time.time() <= offer["expires_at"]:
            if is_consent(message):
                return offer["tool"], dict(offer["args"]), ""
            if is_refusal(message):
                return "none", {}, self._wmsg("offer_kept")
        if is_declining(message) and not is_asking(message) and (tool in _HIRE_TOOLS or tool == "none"):  # "don't hire Sera"
            return "none", {}, self._msg("hire_declined", player=player) if tool in _HIRE_TOOLS else ""
        own = next((t for t, merchant in _HIRE_TOOLS.items() if merchant == npc_id), "")
        wtype = own[len("hire_"):] if own[len("hire_"):] in _WORKER_TYPES else ""
        if (tool in _HIRE_TOOLS or (tool == "none" and asks_about_hiring(message))) and (is_asking(message) or not hiring_topics(message)) and (
            line := self.lore.rule(npc_id, message)
        ):
            return "none", {}, line  # "what if Sera dies?", "how long can I hire her?": no wish to hire
        _, elsewhere = await self._guild_directory(npc_id, player, message)
        if elsewhere and (tool in _HIRE_TOOLS or (tool == "none" and asks_about_hiring(message))):
            return "none", {}, elsewhere
        if tool in _HIRE_TOOLS and tool != own:
            return "none", {}, ""  # a merchant hires out nobody but their own worker, whatever the model says
        hireling = wtype or {"hire_builder": "bram", "hire_companion": "companion"}.get(own, "")
        # "is there anyone to sort my chests?", "can you build me a house?"
        wanted_here = wants_work_done(message) and hireling in hiring_topics(message, of_a_merchant=True) and not _HIRED_BEFORE.search(_clean(message))
        if not own or (tool != own and not (tool == "none" and (wanted_here or (wtype and asks_about_hiring(message))))):
            return tool, args, ""
        if not self._takes_work(hireling):
            return "none", args, "" if wtype else await self._hireling_line(hireling, player)
        args = dict(args)
        if own == "hire_companion":
            # "Finn instead of Sera": trust the model between several names, else take the first one said
            named = sorted((c for c in _COMPANIONS if mentions(message, c)), key=message.lower().find)
            wanted = str(args.get("companion_id", "")).strip().lower()
            choice = wanted if wanted in named else next(iter(named), "")
            args["companion_id"] = choice or self._companion_choice(args, message.lower())
            if args["companion_id"] not in self.roaming_cfgs:
                args["companion_id"] = next(c for c in _COMPANIONS if c in self.roaming_cfgs)
            args.setdefault("tier", parse_companion_tier(message))  # the yes to the offer names no rank any more
            names: tuple[str, ...] = (args["companion_id"],)
        else:
            names = (self._worker_first_name(wtype),) if wtype else _BUILDER_NAMES
        if is_hire_order(message, names):
            return own, args, ""
        self._new_question(player)
        self._pending_hire_offers[player.lower()] = {
            "npc_id": npc_id, "tool": own, "args": args, "expires_at": time.time() + _CONFIRM_SEC,
        }
        offer_line = await self._hire_offer_line(player, own, args)
        if asks_about_hiring(message) and not hiring_topics(message):
            offer_line = f"{self._for_hire_line(npc_id, own=False)} {offer_line}"
        return "none", {}, offer_line

    # ------------------------------------------------------------------ who hires out whom

    def _takes_work(self, hireling: str) -> bool:
        """He is here, his flag is on, and so is the merchant who hires him out."""
        if _HIRED_THROUGH.get(hireling, "") not in {"", *self.role_cfgs}:
            return False
        if hireling == "companion":
            return any(c in self.roaming_cfgs for c in _COMPANIONS)
        return "bram" in self.roaming_cfgs if hireling == "bram" else self._is_worker_enabled(hireling)

    def _companion_price(self, tier: str, ranger_rep: int) -> int:
        return self._companion_v2_unit_cost(tier, ranger_rep) if self.settings.companion_v2 else (8 if ranger_rep >= 15 else 12)

    def _for_hire_line(self, npc_id: str, *, own: bool) -> str:
        items = [
            self._wmsg("guide_item", skill=self._wmsg(f"skill_{h}"),
                       merchant=self._wmsg("guide_me") if m == npc_id else self._short_npc_name(m))
            for h, m in _HIRED_THROUGH.items() if self._takes_work(h) and (own or m != npc_id)
        ]
        return self._wmsg("guide_list", items=", ".join(items))

    async def _hireling_line(self, hireling: str, player: str, asked: str = "") -> str:
        """What he does and costs, and through whom to hire him unless that is the one who was asked."""
        price = self.worker_catalog.get_price
        rates = await self._unit_rates(player, hireling)
        name = self._wmsg("guide_fighters") if hireling == "companion" else self._worker_first_name(hireling)
        if not self._takes_work(hireling):
            return self._wmsg("off", npc=name)
        facts: dict[str, Any] = {}
        if hireling == "mira":
            facts = {"rate": rates["stacks_per_emerald"]}
        elif hireling == "tomas":
            facts = {"rate": rates["crops_per_emerald"]}
        elif hireling == "dorin":
            facts = {"rate": rates["blocks_per_emerald"]}
        elif hireling == "kestrel":
            facts = {"rate": price("kestrel", "scout_hint_emeralds", 4), "map_rate": price("kestrel", "explorer_map_emeralds", 10)}
        elif hireling == "odette":
            facts = {"fee": f"{self.worker_catalog.get_odette_tiers()[0]['fee_pct']}%"}
        elif hireling == "companion":
            rep = await self.memory.get_reputation(player, "wild_rangers")
            costs = sorted({self._companion_price(t, rep) for t in ("recruit", "elite")})
            facts = {"cost": "-".join(str(c) for c in costs)}
        line = self._wmsg(f"guide_{hireling}", npc=name, **facts)
        merchant = _HIRED_THROUGH.get(hireling)
        if not merchant or merchant == asked:
            return line
        where = self._merchant_whereabouts(player, merchant)
        return f"{line} {self._wmsg('guide_where', merchant=self._short_npc_name(merchant), where=where)}"

    async def _guild_directory(self, npc_id: str, player: str, message: str) -> tuple[str, str]:
        """What a Guild merchant knows about hirelings and other NPCs, when the message is about them.

        Returns facts for the prompt, and the line to speak when this merchant is not the one to deal with."""
        text = strip_tags(message)
        merchant_like = npc_id in self.role_cfgs or npc_id == "god_aetherion"
        wanted = wants_work_done(message) if merchant_like else looks_for_someone(message)
        topics = [t for t in hiring_topics(message, of_a_merchant=merchant_like) if t != npc_id and not (t == "companion" and npc_id in _COMPANIONS and mentions(text, npc_id))]
        if npc_id == "god_aetherion" and wished_trade(message) in {"companion", "kestrel"}:
            topics = []  # he heals, guards and senses places himself
        cfg = self.roaming_cfgs.get(npc_id, {})
        hiring = asks_about_hiring(message) and not (cfg and npc_id != "bram" and re.search(r"\bhired? you\b|\bthue (?:ban|anh|ong|co)\b", _clean(text)))
        if hiring and cfg.get("is_bandit", bool(cfg)) and not topics:
            hiring = False  # an outlaw keeps no list of the Guild's workers
        own = next((h for h, m in _HIRED_THROUGH.items() if m == npc_id), "")
        others = [nid for nid in self.lore.npcs if nid not in {npc_id, *_WORKER_TYPES, "bram", *_COMPANIONS} and mentions(text, nid.split("_")[-1])][:2]
        if not others and npc_id != "god_aetherion" and re.search(r"\bwho is (?:the )?god\b|\bthan la ai\b", _clean(text)):
            others = ["god_aetherion"]
        if not topics and not hiring and not others:
            return "", ""

        named = [c for c in _COMPANIONS if c != npc_id and c in self.roaming_cfgs and mentions(text, c)] if npc_id not in self.role_cfgs and not hiring else []

        async def about(spoken: bool = False) -> list[str]:
            lines = [await self._hireling_line(h, player, npc_id) for h in topics[:2] if h != "companion" or not named]
            if spoken and topics and lines and _ASKS_STATE.search(_clean(text)):
                lines[0] = f"{await self._hireling_state(topics[0], player)} {lines[0]}".strip()
            for c in named[:2]:  # a comrade, not a price list
                where = self._wmsg("guide_where", merchant="Thorne", where=self._merchant_whereabouts(player, "thorne"))
                lines.append(f"{c.capitalize()} {self.lore.about(c)}. {self._msg(f'fighter_kit_{c}')} {where}")
            fights = asks_moves(message)
            for nid in others:
                if fights and (moves := self.lore.moves(nid)):  # "how do I beat Vexia?"
                    lines.append(f"{self._short_npc_name(nid)}? {moves}")
                    continue
                where = f" {self._merchant_whereabouts(player, nid)}" if nid in self.role_cfgs else ""
                cfg = {**self.role_cfgs, **self.roaming_cfgs, "god_aetherion": self.god_cfg}.get(nid)
                name = cfg["display_name"] if cfg else self._worker_name(nid)
                lines.append(f"{name} {self.lore.about(nid)}.{where}")
            if spoken and lines and (others if merchant_like else not hiring and not wanted):
                about_whom = next(iter([*others, *named, *topics]))
                lines.insert(0, self.lore.hearsay(npc_id, about_whom, player, self._pick_variant))
            return lines

        known = await about()
        if not topics and not others:
            known = [await self._hireling_line(h, player) for h in (*_HIRED_THROUGH, "odette")]
        facts = (
            "Guild Directory (true right now; answer from it, add nothing, and never promise to send for somebody "
            "another merchant hires out):\n- " + "\n- ".join(" ".join(k.split()) for k in known) + "\n"
        )
        if own in topics and self._takes_work(own):
            # A wish to hire gets his offer; "what can Tomas do?" gets an answer
            return facts, " ".join(await about(True)) if _asks_about(message) and not (wanted and not _ASKS_STATE.search(_clean(text))) else ""
        if topics or others:
            # Naming someone in passing needs no answer about them; a question or a hire wish does
            return facts, " ".join(await about(True)) if _asks_about(message) or wanted else ""
        if own in _WORKER_TYPES and self._takes_work(own):
            return facts, ""  # the offer names the others too
        return facts, self._for_hire_line(npc_id, own=True)

    async def _hireling_state(self, hireling: str, player: str) -> str:
        """ "Works for P02." or "Free now." """
        if hireling == "companion":
            return ""
        hirer = next((str(b["owner"]) for b in self.active_builders.values()), "") if hireling == "bram" else ""
        if hireling in _WORKER_TYPES:
            try:
                hirer = next((c.get("owner", "") for c in await self._list_worker_contracts() if c.get("type") == hireling), "")
            except WorkerUnreachable:
                return ""
        return self._msg("people_busy", owner=hirer) if hirer else self._msg("people_free")

    async def _known_line(self, npc_id: str, player: str, message: str) -> tuple[str, str]:
        """Guild facts for the prompt, and what this NPC answers from its own knowledge or in small talk ("" for neither)."""
        facts, line = await self._known_about(npc_id, player, message)
        bare_price = chat_topic(message) == "price"
        if (line and not bare_price) or not is_follow_up(message):
            return facts, line
        # "How much?" is about what he asked just before
        before = [t["content"] for t in await self.memory.get_recent_turns(npc_id, player, limit=4) if t["role"] == "user"]
        if not before or before[-1].startswith("("):  # long ago
            return facts, line
        more_facts, more = await self._known_about(npc_id, player, f"{before[-1]} {message}", small_talk=False)
        return (more_facts, more) if more or not line else (facts, line)

    async def _not_my_trade(self, npc_id: str, player: str, message: str) -> str:
        """ "Dig me a tunnel", said to Mira: whose work that is and how to get him; "" for anything else."""
        me = str(self.worker_catalog.characters.get(npc_id, {}).get("worker_type", "companion" if npc_id in _COMPANIONS else npc_id))
        wish = wished_trade(message)
        cfg = self.roaming_cfgs.get(npc_id, {})
        if not wish or wish == me or npc_id in self.role_cfgs or npc_id == "god_aetherion" or npc_id not in self.lore.npcs or (cfg and cfg.get("is_bandit", True)):
            return ""
        if wish == "companion":
            hired = next((a.npc_id for a in self.active_roaming.values() if self._is_companion_of(a, player)), "")
        elif wish == "kestrel":
            hired = wish if await self.memory.get_kv(f"worker_unlocked:kestrel:{player.lower()}") else ""
        elif wish == "bram":
            hired = wish if self._bram_boss(player) else ""
        else:
            try:
                hired = wish if await self._worker_contract(sanitize_player(player), wish) else ""
            except (WorkerRefused, WorkerUnreachable):
                hired = ""
        if hired:
            name = self._companion_name(hired) if wish == "companion" else self._worker_first_name(hired)
            return self._wmsg("ask_colleague", npc=name, target=hired)
        return f"{self._wmsg('not_my_trade')} {await self._hireling_line(wish, player)}"

    async def _known_about(self, npc_id: str, player: str, message: str, *, small_talk: bool = True) -> tuple[str, str]:
        facts, guide = await self._guild_directory(npc_id, player, message)
        merchant_like = npc_id in self.role_cfgs or npc_id == "god_aetherion"
        if wish := await self._not_my_trade(npc_id, player, message):
            return f"{facts}{wish}\n", wish
        rep = await self.memory.get_reputation(player)
        rule = self.lore.rule(npc_id, message, standing=f"{rep}, {self.memory.reputation_rank(rep)}")
        goods = self._who_sells_line(npc_id, player, message)
        use = self.lore.wares.get(asks_ware_use(npc_id, message), "")
        if use and (own := next((t for t in self.role_cfgs.get(npc_id, {}).get("trades") or [] if self.lore.wares.get(t["id"]) == use), None)):
            use = f"{use} I sell: {own['label']}."
        if npc_id != "god_aetherion" and _ASKS_TIME.search(_clean(message)):
            world = (await self._build_live_world_snapshot(player))[1]
            if world.get("clock"):
                use = self._msg("clock_line", clock=world["clock"], phase=str(world.get("phase", "")).lower(), day=world.get("day", 0))
        if asks_buyer(message) and npc_id != "odette":
            goods = await self._hireling_line("odette", player)
        talk = self.lore.talk(npc_id, player, message, self._pick_variant) if small_talk else ""
        if merchant_like and chat_topic(message) == "heard":  # "yes", "no": the merchant's own desk knows to what
            talk = ""
        if talk and (asks_weather(message) or chat_topic(message) == "weather"):
            sky = (await self._build_live_world_snapshot(player))[1].get("sky", "")
            talk = f"{sky} {talk}".strip()
        if asks_moves(message) and guide:  # "is Ignis dangerous?" is about him, not about the realm
            rule = self.lore.own_subject(npc_id, message) if merchant_like else ""
        heard = ""
        if small_talk and not merchant_like and self.lore.kind(npc_id) != "outlaw" and tells_something(message):
            heard = self._pick_variant(npc_id, "talk_heard", self.lore.heard(npc_id, player))
        return (f"{facts}Who sells it: {goods}\n" if goods else facts), goods or ((use or rule) if merchant_like else (rule or use)) or guide or talk or heard

    def _who_sells_line(self, npc_id: str, player: str, message: str) -> str:
        """ "Barnaby sells: Saddle (6 Emeralds). 40 blocks north.", from the real trades; "" when nobody was asked for."""
        lines = []
        merchant_like = npc_id in self.role_cfgs or npc_id == "god_aetherion"
        for seller, tid in list((who_sells(message) or (wanted_elsewhere(npc_id, message) if merchant_like or mentions(message, "giá", "price", "cost", "costs", "sell me", "bán cho") else {})).items())[:2]:
            if not (cfg := self.role_cfgs.get(seller)):
                continue
            trades = [t for kind in ("trades", "mythic_trades", "vip_trades") for t in cfg.get(kind) or []]
            wares = [str(t["label"]) for t in trades if (str(t["id"]).startswith(tid[:-1]) if tid.endswith("*") else t["id"] == tid)]
            label = re.sub(r"\[\w+\] ", "", ", ".join(wares))
            only = {"mythic": " Only on rare days, and to Champions of the Guild.", "vip": " Only from the secret stock."}.get(tid.split("_")[0], "")
            name = self._short_npc_name(seller)
            world = self._other_world(seller) if seller not in self.active_roles else ""
            where = self._msg("letter_other_world", npc=name, place=world) if world else f"{name}: {self._merchant_whereabouts(player, seller)}"
            lines.append(f"I sell: {label}.{only}" if seller == npc_id else f"{name} sells: {label}.{only} {where}")
        return " ".join(lines)

    @staticmethod
    def _companion_choice(args: dict[str, Any], low_msg: str) -> str:
        wanted = str(args.get("companion_id", "")).strip().lower()
        if wanted in _COMPANIONS:
            return wanted
        if any(k in low_msg for k in ("elara", "heal", "cleric", "buffer", "buff", "potion", "hoi mau")):
            return "elara"
        if any(k in low_msg for k in ("garrick", "lancer", "spear", "horse", "mount", "trident", "ngua", "thuong")):
            return "garrick"
        if any(k in low_msg for k in ("finn", "archer", "bow", "cung")):
            return "finn"
        return "sera"

    async def _hire_offer_line(self, player: str, tool: str, args: dict[str, Any]) -> str:
        price = self.worker_catalog.get_price
        if tool == "hire_companion":
            rep = await self.memory.get_reputation(player, "wild_rangers")
            tier = str(args.get("tier", "veteran")).lower()
            cost = self._companion_price(tier, rep)
            cid = args["companion_id"]
            npc = str(self.roaming_cfgs.get(cid, {}).get("display_name", cid.capitalize()))
            if self._companion_rests(cid):
                return self._msg("companion_wounded", npc=npc)
            return f'{self._wmsg("offer_companion", npc=npc, cost=cost)}\n{self._msg("offer_companion_spoils")}'
        rates = await self._unit_rates(player, tool.removeprefix("hire_"))
        if tool == "hire_mira":
            return self._wmsg("offer_mira", rate=rates["stacks_per_emerald"])
        if tool == "hire_tomas":
            return self._wmsg("offer_tomas", rate=rates["crops_per_emerald"], animals=rates["animals_per_emerald"])
        if tool == "hire_dorin":
            return self._wmsg("offer_dorin", rate=rates["blocks_per_emerald"])
        if tool == "hire_kestrel":
            return self._wmsg("offer_kestrel", rate=price("kestrel", "scout_hint_emeralds", 4),
                              map_rate=price("kestrel", "explorer_map_emeralds", 10))
        return self._wmsg("offer_builder")

    # ------------------------------------------------------------------ hiring

    async def _hire_mira(self, player: str, *, via_barnaby: bool, want_extra: bool | None = None) -> tuple[bool, str]:
        return await self._hire_worker(player, "mira", via_merchant=via_barnaby, want_extra=want_extra)

    async def _hire_tomas(self, player: str, *, via_freya: bool, want_extra: bool | None = None) -> tuple[bool, str]:
        return await self._hire_worker(player, "tomas", via_merchant=via_freya, want_extra=want_extra)

    async def _hire_dorin(self, player: str, *, via_orin: bool = False, want_extra: bool | None = None) -> tuple[bool, str]:
        return await self._hire_worker(player, "dorin", via_merchant=via_orin, want_extra=want_extra)

    async def _hire_odette(self, player: str) -> tuple[bool, str]:
        return await self._hire_worker(player, "odette", via_merchant=True)

    async def _hire_kestrel(self, player: str, *, via_aldric: bool = False) -> tuple[bool, str]:
        return await self._hire_worker(player, "kestrel", via_merchant=via_aldric)

    async def _hire_worker(
        self, player: str, wtype: str, *, via_merchant: bool, want_extra: bool | None = None, site: list[int] | None = None
    ) -> tuple[bool, str]:
        """Create (or simply reattach to) a contract. Returns (hired, line to speak); a failed step undoes everything."""
        p = sanitize_player(player)
        if not self._is_worker_enabled(wtype):
            return False, self._wmsg("off", npc=self._worker_first_name(wtype))
        if is_guild_traitor(await self.memory.get_reputation(p, "valoria_guild")):
            return False, self._wmsg("low_standing")
        unlock_key = f"worker_unlocked:{wtype}:{p.lower()}"
        if not via_merchant and not await self.memory.get_kv(unlock_key):
            return False, self._meet_first_line(p, wtype)
        await self.memory.set_kv(unlock_key, True)
        try:
            with self._answers(p):
                async with self._worker_lock:
                    return await self._hire_worker_locked(p, wtype, want_extra, site)
        except WorkerUnreachable as exc:
            log.warning("Hiring %s for %s: server unreachable (%s)", wtype, p, exc)
            return False, self._wmsg("unreachable")

    def _meet_first_line(self, player: str, wtype: str) -> str:
        merchant = str(self.worker_catalog.worker_types[wtype]["hired_from"])
        line = self._wmsg("meet_first", merchant=merchant.capitalize(), npc=self._worker_first_name(wtype))
        return f"{line} {merchant.capitalize()}: {self._merchant_whereabouts(player, merchant)}"

    async def _hire_worker_locked(
        self, p: str, wtype: str, want_extra: bool | None, site: list[int] | None = None
    ) -> tuple[bool, str]:
        contract = await self._worker_contract(p, wtype) if wtype != "kestrel" else None
        if contract:
            await self._bring_worker(p, contract)
            return True, await self._at_work_line(p, contract, "back")

        pos = await self.get_player_pos(p)
        if not pos:
            return False, self._wmsg("no_position")
        x, y, z, dim = math.floor(pos[0]), math.floor(pos[1]), math.floor(pos[2]), pos[3]
        if wtype != "kestrel" and dim != "minecraft:overworld":
            return False, self._wmsg("overworld_only")

        zone: tuple[int, ...] | None = None
        if wtype in {"mira", "tomas"}:
            zone, problem = await self._marked_zone(p, wtype)
            if zone is None:
                self._arm_worker_confirm(p, wtype, "hire", seconds=600.0)
                return False, f"{await self._give_surveyor_wand(p)} {problem}".strip()
            if self._blocks_from_zone(zone, x, y, z) > _MAX_BLOCKS_FROM_ZONE:
                # He is hired where the player stands and shown his chests there: far from the work they would be of no use.
                self._arm_worker_confirm(p, wtype, "hire", seconds=600.0)
                return False, self._wmsg("zone_far")
        elif wtype == "odette":
            zone = self._odette_zone(site or [x, y, z])

        spots = await self._free_spots(dim, x, y, z, 1)
        if not spots:
            return False, self._wmsg("no_ground")

        wid = wtype
        if wtype != "kestrel":
            extra = await self._extra_worker_for(wtype)
            if extra and want_extra is None:
                self._arm_worker_confirm(p, wtype, "extra")
                return False, await self._extra_offer(p, wtype, extra)
            if extra and want_extra:
                wid = extra
            try:
                created = parse_record(await self._worker_cmd(f"humanai worker create {wtype} {wid} {p}"))
                wid = created.get("worker", wid)
                await self._set_up_contract(p, wtype, zone)
                contract = await self._worker_contract(p, wtype)
            except (WorkerRefused, WorkerUnreachable) as exc:
                log.warning("Hiring %s for %s failed, undoing it: %s", wtype, p, exc)
                await self._undo_hire(p, wtype, wid)
                return False, self._wmsg("hire_failed")
            if contract and contract.get("turn") == "false":
                return True, await self._at_work_line(p, contract, "hired")
        here = await self._spawn_worker(wid, p, wtype, (*spots[0], dim))
        nxt = await self._worker_next_step(contract) if contract else self._wmsg("next_trip")
        if not here:
            return True, self._wmsg("hired_later", next=nxt)
        return True, self._wmsg("hired", npc=self._worker_first_name(wid), next=nxt)

    @staticmethod
    def _odette_zone(at: list[int]) -> tuple[int, ...]:
        x, y, z = at
        return (x - 32, y - 12, z - 32, x + 32, y + 20, z + 32)

    @staticmethod
    def _blocks_from_zone(zone: tuple[int, ...], x: int, y: int, z: int) -> float:
        gaps = (max(min(a, b) - v, v - max(a, b), 0) for a, b, v in zip(zone[:3], zone[3:], (x, y, z)))
        return math.sqrt(sum(g * g for g in gaps))

    async def _set_up_contract(self, p: str, wtype: str, zone: tuple[int, ...] | None) -> None:
        """Without any chest: which ones to use is the player's choice, and the worker asks for them one by one."""
        cid = f"{wtype}-{p.lower()}"
        if zone:
            box = " ".join(str(v) for v in zone)
            await self._worker_cmd(f'humanai worker setzone {cid} "minecraft:overworld" {box}')
            if wtype == "tomas":
                await self._worker_cmd(f"humanai tomas addfield {cid} {box}")
            await self._glow(p, cid)
        if wtype != "dorin":  # he starts with his first tunnel plan
            await self._worker_cmd(f"humanai {wtype} start {cid}")

    async def _undo_hire(self, p: str, wtype: str, wid: str) -> None:
        try:
            await self._stop_worker_contract(p, f"{wtype}-{p.lower()}", self._worker_name(wid))
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.warning("Could not undo the hire of %s for %s: %s", wtype, p, exc)

    async def _extra_worker_for(self, wtype: str) -> str:
        """A free second character, when the main one already serves somebody else in `multiple` mode."""
        if self.settings.worker_mode != "multiple" or wtype not in {"mira", "tomas", "dorin"}:
            return ""
        busy = {c.get("worker", "") for c in await self._list_worker_contracts() if c.get("type") == wtype}
        extra = self._extra_character(wtype)
        return extra if wtype in busy and extra not in busy else ""

    def _extra_character(self, wtype: str) -> str:
        return next((
            cid for cid, ch in self.worker_catalog.characters.items() if ch.get("worker_type") == wtype and ch.get("is_extra")
        ), "")

    async def _extra_offer(self, p: str, wtype: str, extra: str) -> str:
        field = {"mira": "stacks_per_emerald", "tomas": "crops_per_emerald", "dorin": "blocks_per_emerald"}[wtype]
        base, off = self.worker_catalog.get_price(wtype, field), (await self._bond(p, wtype)).get("off", 0)
        extra_rate = self._per_emerald(base, 100 + max(0, self.settings.worker_extra_price_percent), off)
        return self._wmsg("ask_extra", rate=self._per_emerald(base, 100, off), extra=self._worker_first_name(extra), extra_rate=extra_rate)

    async def _give_surveyor_wand(self, p: str, *, asked: bool = False) -> str:
        """The wand that marks zones, for a player who carries none. It is a named stick, so the wait keeps it worthless."""
        key = f"worker:wand:{p.lower()}"
        if "Found" in (await self.rcon.command(f"clear {p} {_WAND} 0") or ""):
            return self._wmsg("wand_kept") if asked else ""
        allowed, wait = await self.memory.check_cooldown(key)
        if not allowed:
            return self._wmsg("wand_wait", minutes=wait // 60 + 1)  # also unasked: he is about to be told to use it
        await self.rcon.command(f"give {p} {_WAND} 1")
        await self.memory.set_cooldown(key, _WAND_WAIT_SEC)
        return self._wmsg("wand_given")

    async def _marked_zone(self, p: str, wtype: str) -> tuple[tuple[int, ...] | None, str]:
        """Both wand corners as (x1, y1, z1, x2, y2, z2), or None and what to tell the player."""
        sel = parse_record(await self._worker_cmd(f"humanai worker sel {p}"))
        c1, c2 = sel.get("pos1", "none"), sel.get("pos2", "none")
        limit = _ZONE_LIMITS.get(wtype, (64, 16, 64))
        bond = await self._bond(p, wtype) if wtype == "tomas" else {}
        if side := bond.get("field"):  # an older server mod knows one size only
            limit = (side, limit[1], side)
        size = "x".join(str(v) for v in limit)
        if c1 == "none" or c2 == "none":
            return None, self._wmsg(f"need_zone_{wtype}", limit=size) if wtype in {"mira", "tomas"} else self._wmsg("need_area")
        if sel.get("dim") != "minecraft:overworld":
            return None, self._wmsg("overworld_only")
        a, b = [int(v) for v in c1.split(",")], [int(v) for v in c2.split(",")]
        low, high = sorted((a[1], b[1]))
        top = high + 1 if wtype == "tomas" else low + _ZONE_ROOM.get(wtype, 0)  # a field may climb a slope
        a[1], b[1] = low, max(high, min(top, low + limit[1] - 1))
        if any(abs(q - r) + 1 > cap for q, r, cap in zip(a, b, limit)):
            return None, self._wmsg("field_too_large" if side and bond.get("next") else "area_too_large", limit=size)
        return (*a, *b), ""

    async def _free_spots(self, dim: str, x: int, y: int, z: int, want: int) -> list[tuple[int, int, int]]:
        """Dry cells with a solid floor and two blocks of room, a few steps from the player, nearest first."""
        clear = " ".join(
            f"if block ~ ~{h} ~ #minecraft:replaceable " + " ".join(f"unless block ~ ~{h} ~ minecraft:{b}" for b in _WET_OR_BURNING)
            for h in ("", "1")
        )
        floor = " ".join(f"unless block ~ ~-1 ~ {b}" for b in _BAD_FLOORS)
        found: list[tuple[int, int, int]] = []
        for dy in (0, 1, -1, 2, -2):
            for r in (2, 4):
                for dx, dz in ((r, 0), (0, r), (-r, 0), (0, -r), (r, r), (-r, r), (r, -r), (-r, -r)):
                    cell = (x + dx, y + dy, z + dz)
                    resp = await self.rcon.command(f"execute in {dim} positioned {cell[0]} {cell[1]} {cell[2]} {clear} {floor}")
                    if "Test passed" in (resp or ""):
                        found.append(cell)
                        if len(found) >= want:
                            return found
        return found

    # ------------------------------------------------------------------ the bot itself

    async def _online_names(self) -> set[str]:
        return {n.lower() for n in listed_names(await self.rcon.command("list"))}

    @npc_operation
    async def _spawn_worker(self, wid: str, owner: str, wtype: str, pos: tuple[float, float, float, str]) -> bool:
        """Bring the bot into the world at pos. False when every worker seat is taken; it is then called later."""
        if self._spawn_suppressed:
            return False
        name = self._worker_name(wid)
        if name.lower() not in await self._online_names():
            seats = parse_record(await self.rcon.command("humanai worker status") or "")
            if int(seats.get("online", 0)) >= int(seats.get("maxOnline", 1_000)):
                self._queue_worker_wake(wid, owner, wtype)
                return False
            ch = self._worker_char(wid)
            skin = str(ch.get("skin_source", ""))
            await self._preseed_skinrestorer_file(name, skin, npc_id=wid)
            x, y, z, dim = pos
            if name.lower() != wid:
                reply = await self.rcon.command(f"humanai worker register {name} {wid}") or ""
                if any(u in reply for u in _UNKNOWN_COMMAND):
                    self._own_bot_names = False
                    return await self._spawn_worker(wid, owner, wtype, pos)
            await self.rcon.command(f"player {name} spawn at {x + 0.5:.1f} {y:.1f} {z + 0.5:.1f} facing 0 0 in {dim} in survival")
            await self.rcon.command(f"humanai worker register {name}{'' if name.lower() == wid else f' {wid}'}")
            await self.rcon.command(f"team join mc1_{wid} {name}")
            for slot in ("mainhand", "offhand"):
                if ch.get(slot):
                    await self.rcon.command(f"item replace entity {name} weapon.{slot} with {ch[slot]}")
            await self._wait_for_bot(name)
        self._active_workers[wid] = {"mc_name": name, "owner": owner, "worker_type": wtype}
        self._last_worker_spawn_at = time.time()
        if wtype == "kestrel":
            self._kestrel_last_busy_at = time.time()
        await self._face_player_immediately(name, owner)
        return True

    async def _logout_worker(self, name: str) -> None:
        self._active_workers = {w: i for w, i in self._active_workers.items() if i["mc_name"] != name}
        await self.rcon.command(f"player {name} kill")
        await self.rcon.command(f"humanai worker unregister {name}")

    async def _bring_worker(self, p: str, contract: dict[str, str]) -> None:
        """Send the worker to its site now, unless it is there already or serves another owner at the moment."""
        if contract.get("online") == "true" or contract.get("turn") == "false" or contract.get("paused") == "true":
            return
        pos = await self._worker_site(p, contract)
        if pos:
            if "id" in contract:  # called by the owner: stays a game day, also without work (an older mod ignores this)
                await self.rcon.command(f"humanai worker called {contract['id']}")
            await self._spawn_worker(contract.get("worker", contract["type"]), contract.get("owner", p), contract["type"], pos)

    async def _worker_site(self, owner: str, contract: dict[str, str]) -> tuple[float, float, float, str] | None:
        """The work site; a worker without one yet comes to its online owner. Never a made-up position."""
        at = contract.get("at", "none")
        if at != "none":
            x, y, z = (int(v) for v in at.split(","))
            return x, y, z, contract.get("dim", "minecraft:overworld")
        pos = await self.get_player_pos(owner) if any(o.lower() == owner.lower() for o in self.online_players) else None
        if not pos or (contract["type"] != "kestrel" and pos[3] != "minecraft:overworld"):
            return None
        spots = await self._free_spots(pos[3], math.floor(pos[0]), math.floor(pos[1]), math.floor(pos[2]), 1)
        return (*spots[0], pos[3]) if spots else None

    async def _stop_worker_contract(self, owner: str, contract_id: str, bot_name: str) -> dict[str, int]:
        """The one way to end a contract. The server returns items and balance itself and answers refund=0;
        only an older server mod leaves the balance to us.
        """
        res = parse_record(await self._worker_cmd(f"humanai worker stop {contract_id}"))
        refund = int(res.get("refund", 0))
        if refund > 0:
            await self._refund_emeralds_with_blocks(owner, refund)
        # A new server mod sends the bot home itself, unless it still serves someone else.
        if "items" not in res or bot_name.lower() not in await self._online_names():
            await self._logout_worker(bot_name)
        return {
            "items": int(res.get("items", 0)),
            "emeralds": int(res.get("emeralds", refund)),
            "left": int(res.get("escrow_left", 0)),
        }

    # ------------------------------------------------------------------ chat

    async def _handle_worker_chat(self, player: str, message: str, wtype: str) -> None:
        p = sanitize_player(player)
        text = strip_tags(message)
        if not self._is_worker_enabled(wtype):
            await self._worker_say(p, wtype, self._wmsg("off", npc=self._worker_first_name(wtype)))
            return
        self._update_chat_session(p, "worker", wtype, message, time.time())
        with self._answers(p):
            wid = wtype
            try:
                contract = await self._worker_contract(p, wtype) if wtype != "kestrel" else None
                wid = contract.get("worker", wtype) if contract else wtype
                if contract:
                    self._crew_spoke[contract["id"]] = p.lower()
                if wid in self._active_workers:
                    await self._face_player_immediately(self._worker_name(wid), p)
                line = await self._worker_turn(p, wtype, wid, contract, text)
            except WorkerRefused as exc:
                line = self._refusal_line(exc)
            except WorkerUnreachable as exc:
                log.warning("Chat with %s: server unreachable (%s)", wtype, exc)
                line = self._wmsg("unreachable")
            if line:
                asked = self._pending_worker_confirms.get(p.lower())
                if asked and asked["wtype"] == wtype:
                    asked.setdefault("said", line)
                await self.memory.add_turn(wid, p, "user", text)
                await self._worker_say(p, wid, line)

    async def _handle_mira_chat(self, player: str, message: str) -> None:
        await self._handle_worker_chat(player, message, "mira")

    async def _handle_tomas_chat(self, player: str, message: str) -> None:
        await self._handle_worker_chat(player, message, "tomas")

    async def _handle_odette_chat(self, player: str, message: str) -> None:
        await self._handle_worker_chat(player, message, "odette")

    async def _handle_dorin_chat(self, player: str, message: str) -> None:
        await self._handle_worker_chat(player, message, "dorin")

    async def _handle_kestrel_chat(self, player: str, message: str) -> None:
        await self._handle_worker_chat(player, message, "kestrel")

    def _note_question(self, player: str) -> float:
        """Somebody asks him something: a bare "yes" is not for an older question any more, which stays open for its name."""
        self._asked_last_at[player.lower()] = now = time.time()
        return now

    def _new_question(self, player: str) -> None:
        """A bare "yes" answers the newest question only, whoever asked it. Bram's quote alone outlives a newer one: he
        gives the player 20 minutes to fetch the materials, but then needs his name with the yes."""
        key = player.lower()
        self._note_question(key)
        self._pending_worker_confirms.pop(key, None)
        self._pending_hire_offers.pop(key, None)
        if key in self._builder_quotes:
            self._builder_quotes[key]["at"] = 0.0

    @contextmanager
    def _answers(self, player: str) -> Iterator[None]:
        """While it lasts, what a worker reports to this player waits: the answer may say it already."""
        key = player.lower()
        outer = key not in self._answering
        self._answering.add(key)
        try:
            yield
        finally:
            if outer:
                self._answering.discard(key)

    def _open_questions(self) -> dict[str, dict[str, dict[str, Any]]]:
        return {"confirms": self._pending_worker_confirms, "offers": self._pending_hire_offers, "quotes": self._builder_quotes}

    async def _save_open_questions(self) -> None:
        """What waits for a "yes" outlives a restart: the price of a building, a tunnel, a hire."""
        now = time.time()
        state = {name: {k: q for k, q in asked.items() if q.get("expires_at", 0.0) > now} for name, asked in self._open_questions().items()}
        blob = json.dumps(state, sort_keys=True)
        if blob != self._open_saved:
            self._open_saved = blob
            await self.memory.set_kv("open_questions", state)

    async def _load_open_questions(self) -> None:
        def cells(v: Any) -> Any:  # JSON knows no tuples
            return {k: cells(x) for k, x in v.items()} if isinstance(v, dict) else tuple(cells(x) for x in v) if isinstance(v, list) else v

        saved = await self.memory.get_kv("open_questions") or {}
        for name, asked in self._open_questions().items():
            for key, q in (saved.get(name) or {}).items():
                if q.get("expires_at", 0.0) > time.time():
                    asked.setdefault(key, cells(q))

    def _arm_worker_confirm(self, p: str, wtype: str, kind: str, seconds: float = _CONFIRM_SEC, **data: Any) -> None:
        self._new_question(p)
        now = time.time()
        self._pending_worker_confirms[p.lower()] = {"wtype": wtype, "kind": kind, "at": now, "expires_at": now + seconds, **data}

    async def _worker_turn(
        self, p: str, wtype: str, wid: str, contract: dict[str, str] | None, text: str
    ) -> str:
        if wants_wand(text):
            return await self._give_surveyor_wand(p, asked=True)
        if wtype in _BOND_TYPES and asks_bond(text) and (line := await self._bond_line(p, wtype)):
            return line
        if contract and (asked := chest_question(text, _TRADE_CHEST.get(wtype, ""))) and (line := await self._chest_answer(p, wtype, asked)):
            return line  # before anything else: "where is your harvest chest?" is no progress report
        if wtype == "mira":
            text = re.sub(r"(?i)^(this|that) (?:one|box|barrel) is for\b", r"\1 chest is for", text)
        intent = detect_worker_chat_intent(text)
        # Only words that order nothing can be about him, about the realm or about somebody else's trade
        orders_nothing = intent in _INFO_INTENTS or (is_question(text) and (intent in CHANGING_INTENTS or not is_polite_request(text)))
        if intent not in {"confirm_yes", "confirm_no", "list_places"} and orders_nothing and (
            chat_topic(text) in {"job", "how", "past", "struck"} or (is_question_like(text) and self.lore.rule(wid, text))
            or who_sells(text) or (asks_buyer(text) and wtype != "odette")
        ):
            intent = "chat"  # "what can you do?", "will you sell while I'm away?": about him, not an order or a progress report
        if wished_trade(text) not in {"", wtype} and intent not in {"confirm_yes", "confirm_no"}:
            intent = "chat"  # "harvest my wheat", said to the miner
        if intent in CHANGING_INTENTS and is_question(text):
            if contract and _ASKS_HOW.search(_clean(text)) and (how := _HOW_TO.get(intent)):
                return self._wmsg(how)
            if contract and is_polite_request(text):
                return self._wmsg("say_plainly")
            if contract and intent == "stop":  # "should I fire you?"
                return self._wmsg("how_stop")
            intent = "broker_status" if intent == "allow_sell" else "chat"
        if intent == "use_chest" and wtype == "mira" and parse_chest_role(text) != "pay":
            intent = "label_chest"  # "this chest is for farm produce" names goods, not a role, when Mira hears it
        pending = self._pending_worker_confirms.get(p.lower())
        if pending and pending["wtype"] == wtype and pending["kind"] == "hire" and contract:
            pending = self._pending_worker_confirms.pop(p.lower()) and None  # "start" hired him: that question is settled
        if pending and pending["wtype"] == wtype and time.time() <= pending["expires_at"]:
            if pending.get("said") and asks_again(text):  # "how much then?": the question stays open
                now = time.time()
                pending.update(at=self._note_question(p), expires_at=max(pending["expires_at"], now + _CONFIRM_SEC))
                return pending["said"]
            if again := self._put_right(pending, text):
                text, intent = again, detect_worker_chat_intent(again)
        if pending and pending["wtype"] == wtype:
            # Marking corners takes a while and other questions come up meanwhile; any other open question is dropped.
            if pending["kind"] != "hire" or intent in {"confirm_yes", "confirm_no"}:
                self._pending_worker_confirms.pop(p.lower(), None)
            if time.time() <= pending["expires_at"]:
                if pending["kind"] == "extra":
                    if is_hire_order(text, (self._worker_first_name(self._extra_character(wtype)),)):
                        return (await self._hire_worker(p, wtype, via_merchant=False, want_extra=True))[1]
                    if mentions(text, "wait", "rotation", "chờ", "đợi"):
                        return (await self._hire_worker(p, wtype, via_merchant=False, want_extra=False))[1]
                elif intent == "confirm_yes":
                    return await self._run_worker_confirm(p, wtype, contract, pending)
                if intent == "confirm_no":
                    return self._wmsg("kept")
            elif intent == "confirm_yes":
                intent = "chat"  # a late yes answers the old question, not whatever is open now
        if intent == "confirm_no" and is_stop_order(text):
            intent = "pause"
        if wtype == "kestrel":
            return await self._kestrel_turn(p, text, intent)
        if not contract:
            if wtype == "odette":
                return await self._odette_without_contract(p, text, intent)
            return await self._worker_without_contract(p, wtype, text, intent)

        cid = contract["id"]
        if wtype == "odette" and (line := await self._villager_turn(p, cid, text)):  # "ready" and "yes" belong to it while he points
            return line
        if line := await self._chest_turn(p, contract, text, intent):
            return line
        if intent == "chat" and complains(text) and not self.lore.rule(wid, text):
            return f"{self._wmsg('complaint')} {await self._worker_status(p, contract)}"
        if wtype == "dorin" and (line := await self._cave_turn(p, contract, text, intent)):
            return line
        if intent == "ask_price":
            return await self._worker_quote(p, wtype, contract)
        if intent == "list_places":
            return await self._list_places(p, cid, parse_list_places(text) or "")
        if intent == "forget_place" and (order := parse_forget_order(text)):
            return await self._forget_order(p, wtype, cid, order)
        if intent == "pause":
            await self._worker_cmd(f"humanai worker pause {cid} owner")
            return self._wmsg("paused")
        if intent == "resume" or is_start_word(text):
            await self._worker_cmd(f"humanai worker resume {cid}")
            if wtype != "dorin" or "plan" in contract.get("has", "plan"):
                await self._worker_cmd(f"humanai {wtype} start {cid}")
            contract = await self._worker_contract(p, wtype) or contract
            await self._bring_worker(p, contract)
            return await self._at_work_line(p, contract, "resumed")
        if intent == "stop":
            if not await self._may_end(contract.get("owner", p), p):
                return self._wmsg("only_employer", owner=contract["owner"])
            self._arm_worker_confirm(p, wtype, "stop")
            return self._wmsg("ask_stop", items=contract.get("escrow", "0"), emeralds=contract.get("credit", "0"))
        if intent == "expand_zone" and wtype in {"mira", "odette"}:
            zone, problem = await self._marked_zone(p, wtype)
            if zone is None:
                return f"{await self._give_surveyor_wand(p)} {problem}".strip()
            self._arm_worker_confirm(p, wtype, "zone", zone=zone)
            size = "x".join(str(abs(zone[i + 3] - zone[i]) + 1) for i in range(3))
            return self._wmsg("ask_zone", size=size)
        special = {"mira": self._mira_turn, "tomas": self._tomas_turn, "odette": self._odette_turn, "dorin": self._dorin_turn}
        line = await special[wtype](p, cid, contract, text, intent)
        if line:
            return line
        if intent in {"status", "broker_status", "queue_status"}:
            return await self._worker_status(p, contract)
        if contract.get("guessed"):
            return ""
        return await self._worker_talk(p, wid, contract, text)

    def _put_right(self, pending: dict[str, Any], text: str) -> str:
        """ "No, east" after a price was named: the whole order in the new words, so it is quoted afresh; "" for anything else."""
        rest = corrected(text)
        if pending["kind"] == "tunnel" and rest and not wished_trade(rest):
            new = next(iter(parse_tunnel_plan(f"dig {rest}")), None)
            if not new or not (new.direction or new.length or new.profile) or new.kind != "horizontal":
                return ""
            steps = {"horizontal": "dig", "stairs_down": "dig stairs down", "stairs_up": "dig stairs up"}
            here = "from here " if pending.get("start") else ""
            return ", then ".join(
                f"{steps[k]} {here if i == 0 else ''}{new.direction or d} {(new.length if i == 0 else 0) or n} blocks {new.profile or pr}"
                for i, (k, d, n, pr) in enumerate(pending["plan"]))
        if pending["kind"] == "trip" and rest and self._parse_kestrel_target(rest, "scout_hint"):
            return f"{ {'guide': 'guide me to', 'explorer_map': 'explorer map', 'scout_hint': 'scout'}.get(pending['service'], 'scout') } {rest}"
        if pending["kind"] == "sell" and len(pending["items"]) == len(ALL_GOODS) and re.match(
                r"(?:(?:no|wait|but|not|except|keep|ok|yes|không|khong|đừng|trừ|nhưng|giữ lại)\b[\s,]*)+\S", text, re.IGNORECASE):
            kept = parse_sell_order(f"sell {re.sub(r'(?i)^(?:(?:no|wait|but|not|except|keep|ok|yes|the|không|khong|đừng|trừ|nhưng|giữ lại|bán)[ ,]+)+', '', text)}")
            if kept.items and not kept.every:
                return "sell everything except " + " and ".join(i.split(":")[1].replace("_", " ") for i in kept.items)
        return ""

    async def _worker_without_contract(self, p: str, wtype: str, text: str, intent: str) -> str:
        if not await self.memory.get_kv(f"worker_unlocked:{wtype}:{p.lower()}"):
            return self._meet_first_line(p, wtype) if intent != "ask_price" else await self._hireling_line(wtype, p)
        if is_start_word(text) or is_hire_order(text, (self._worker_first_name(wtype),)):
            return (await self._hire_worker(p, wtype, via_merchant=False))[1]
        quote = await self._worker_quote(p, wtype)
        if intent == "ask_price":
            return quote
        self._arm_worker_confirm(p, wtype, "hire")
        return self._wmsg("self_offer", quote=quote)

    async def _run_worker_confirm(
        self, p: str, wtype: str, contract: dict[str, str] | None, pending: dict[str, Any]
    ) -> str:
        kind = pending["kind"]
        if kind == "hire":
            return (await self._hire_worker(p, wtype, via_merchant=False))[1]
        if kind == "trip":
            return await self._kestrel_trip(p, pending["service"], pending["target"], pending["cost"])
        if not contract:
            return self._wmsg("err_generic")
        cid = contract["id"]
        if kind == "stop":
            res = await self._stop_worker_contract(p, cid, self._worker_name(contract.get("worker", wtype)))
            await self.memory.set_kv(f"worker_seen:{cid}", None)
            if res["left"]:
                return self._wmsg("stopped_owing", left=res["left"])
            if res["items"] or res["emeralds"]:
                return self._wmsg("stopped_paid", items=res["items"], emeralds=res["emeralds"])
            return self._wmsg("stopped")
        if kind == "zone":
            box = " ".join(str(v) for v in pending["zone"])
            await self._worker_cmd(f'humanai worker setzone {cid} "minecraft:overworld" {box}')
            await self._worker_cmd(f"humanai {wtype} start {cid}")
            await self._glow(p, cid)
            return self._wmsg("zone_set")
        if kind == "forget":
            return await self._forget_place(p, wtype, cid, pending["place"])
        if kind == "forget_all":
            return await self._forget_all(p, wtype, cid, pending["places"])
        if kind == "sell":
            return await self._odette_allow(
                cid, contract, pending["items"], pending["reserve"], bool(pending.get("only")), str(pending.get("named", ""))
            )
        if kind == "propose":
            for x, y, z, cat in pending["plan"]:
                await self._worker_cmd(f"humanai mira labelpos {cid} {x} {y} {z} {cat}")
            return self._wmsg("mira_proposal_done", count=len(pending["plan"]))
        if kind == "feeding":
            await self._worker_cmd(f"humanai tomas feeding {cid} true {pending['cap']}")
            return self._wmsg("tomas_feeding_on")
        if kind == "villagers":
            return await self._villagers_go(p, cid, pending["cost"])
        if kind == "cave":
            return await self._cave_go(p, contract, pending["minutes"], pending["cost"])
        return await self._dorin_dig(p, cid, contract, pending)

    # ------------------------------------------------------------------ which chest: the player chooses

    @staticmethod
    def _missing_chest(contract: dict[str, str]) -> str:
        """The chest the worker still has to be shown, the pay chest first. The open question is this and nothing else, so it
        outlasts other talk and a restart. "" when he has them, or when an older server mod does not say."""
        if "has" not in contract:
            return ""
        owned = contract["has"].split("+")
        roles = ["pay", _TRADE_CHEST.get(contract["type"], "pay")]
        if "no_seed" in {contract.get("need"), contract.get("reason")} and "seeds" not in owned:  # he sows from that one too
            roles.append("supply")
        return next((r for r in roles if r not in owned), "")

    async def _own_chests(self, owner: str) -> dict[str, dict[str, tuple[int, ...]]]:
        """Worker type -> role -> position, for the chests of all this player's workers that are there."""
        out: dict[str, dict[str, tuple[int, ...]]] = {}
        contracts = [c for c in await self._list_worker_contracts() if "has" in c and self._works_for(c, owner)]
        for c in sorted(contracts, key=lambda c: c["owner"].lower() == owner.lower()):  # his own ones last: they count
            self._crew_names[f"{owner.lower()}:{c['type']}"] = self._worker_first_name(c["worker"])
            places, _, _ = await self._worker_places(sanitize_player(owner), c["id"])
            owned = c["has"].split("+")
            chests = [(r, q["at"]) for q in places if q["kind"] == "chest" for r in q["roles"] if r in owned]
            out[c["type"]] = dict(reversed(chests))  # the first of several stock or shared chests
        return out

    def _works_for(self, contract: dict[str, str], player: str) -> bool:
        return self.together or contract.get("owner", "").lower() == player.lower()

    @staticmethod
    def _most_shared_pay_chest(own: dict[str, dict[str, tuple[int, ...]]], but: str) -> tuple[int, ...] | None:
        used = [chests["pay"] for wtype, chests in own.items() if wtype != but and "pay" in chests]
        return max(used, key=used.count, default=None)

    def _crew(self, owner: str, wtypes: list[str]) -> str:
        """ "Isolde, Tomas and Dorin": his own workers by name, which may be the second ones of their trade."""
        names = [self._crew_names.get(f"{owner.lower()}:{t}") or self._worker_first_name(t) for t in wtypes]
        return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)

    def _just_asked(self, cid: str, role: str) -> bool:
        return time.time() - self._chest_asked_at.get(f"{cid}:{role}", 0.0) < _CONFIRM_SEC

    def _asker(self, player: str, text: str, *, alone: bool) -> str:
        """The worker, or Bram, whose question these words answer without naming him: words about a chest for five minutes,
        a bare yes or no for one, and only when nobody else can be meant (`alone`: no other player beside)."""
        text, key, now = strip_tags(text), player.lower(), time.time()
        asked = [(at, k) for k, at in self._chest_asked_at.items() if self._chest_asked_of.get(k, k.partition("-")[2].split(":")[0]) == key]
        if is_consent(text) or is_refusal(text):
            confirm, quote = self._pending_worker_confirms.get(key), self._builder_quotes.get(key)
            questions = [(float(confirm.get("at", 0.0)), str(confirm["wtype"]))] if confirm else []
            questions += [(float(quote.get("at", 0.0)), "bram")] if quote else []
            if is_consent(text):
                questions += [(at, k.split("-")[0]) for at, k in asked if at >= self._asked_last_at.get(key, 0.0)]
            at, who = max(questions, default=(0.0, ""))
            session = self._chat_sessions.get(key)
            elsewhere = session and now <= float(session["expires_at"]) and session["npc_id"] != who
            return who if alone and not elsewhere and now - at < _CONFIRM_SEC else ""
        if not (picks_chest(text) or parse_place_chest(text) is not None or parse_same_chest(text) is not None or is_pay_for_all(text)
                or adds_chest(text) or (is_chest_order(text) and parse_chest_role(text))):
            return ""
        asked = [(at, k) for at, k in asked if now - at < 300.0]
        return max(asked)[1].split("-")[0] if asked else ""

    async def _glow(self, player: str, cid: str = "") -> bool:
        """For a minute the chest he looks at glows, for his eyes only; with a contract, all its chests and the edges of its
        areas do for twenty seconds. True when there are such edges."""
        try:
            return int(parse_record(await self._worker_cmd(f"humanai worker glow {player} {cid}".strip())).get("areas", 0)) > 0
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.debug("No glow for %s: %s", player, exc)
            return False

    async def _ask_chest(self, contract: dict[str, str], role: str) -> str:
        """The question for one chest, with the choices there are right now."""
        who, question = contract.get("with", contract["owner"]), f"{contract['id']}:{role}"
        await self._glow(who)
        self._chest_asked_at[question], self._chest_asked_of[question] = self._note_question(who), who.lower()
        if role == "pay":
            try:
                own = await self._own_chests(who)
            except (WorkerRefused, WorkerUnreachable) as exc:
                log.info("Other pay chests of %s unknown: %s", contract["owner"], exc)
                own = {}
            if at := self._most_shared_pay_chest(own, contract["type"]):
                other = next(t for t, chests in own.items() if t != contract["type"] and chests.get("pay") == at)
                return self._wmsg("next_pay_same", npc=self._crew(who, [other]), x=at[0], y=at[1], z=at[2])
        return self._wmsg(f"next_{role}")

    async def _chest_turn(self, p: str, contract: dict[str, str], text: str, intent: str) -> str:
        """Everything a player says to choose, put down or take away a chest; "" when it is about something else."""
        wtype, cid = contract["type"], contract["id"]
        wanted = self._missing_chest(contract)
        place, same = parse_place_chest(text), parse_same_chest(text)
        wrong_id, wrong_role, wrong_at = self._chest_taken_last.get(p.lower(), ("", "", 0.0))
        if wrong_id == cid and time.time() - wrong_at < _CONFIRM_SEC * 2:  # "no, the other chest"
            rest = corrected(text)
            if (rest and picks_chest(rest)) or (picks_chest(text) and not wanted and f"{cid}:{wrong_role}" in self._chest_asked_at):
                return await self._chest_taken(p, contract, wrong_role, await self._show_chest(p, cid, wrong_role))
            if means_other_chest(text):
                self._chest_asked_at[f"{cid}:{wrong_role}"], self._chest_asked_of[f"{cid}:{wrong_role}"] = self._note_question(p), p.lower()
                return self._wmsg("other_chest")
        elif means_other_chest(text):
            return self._wmsg("other_chest_again")
        for_all, away = is_pay_for_all(text), takes_chest_away(text)
        work, owned, added = _TRADE_CHEST.get(wtype, "pay"), contract.get("has", "").split("+"), adds_chest(text)
        if (place is not None or for_all or away) and is_question(text):
            return self._wmsg("say_plainly")
        if away:
            await self._worker_cmd(f"humanai worker takechest {cid} {p}")
            contract = await self._worker_contract(p, wtype) or contract
            return f"{self._wmsg('chest_away')} {await self._worker_next_step(contract)}"
        if for_all:
            return await self._pay_all_from(p, contract)
        if place is not None:
            role = place or wanted or (work if added else "")
            if added and role in owned and role in _SEVERAL.get(wtype, ()):
                role += "+"
            return await self._place_chest(p, contract, role) if role else self._wmsg("which_chest")
        # Without an open question only words about a chest move one: "same as before" may mean the tunnel
        if same is not None and (wanted or mentions(text, "chest", "box", "barrel", "share", "rương", "thùng", "dùng chung", "xài chung")):
            return await self._share_chest(p, contract, wanted or "pay", same)
        # "yes" answers this question only while it is fresh, "this one" always
        yes = intent == "confirm_yes" and self._just_asked(cid, wanted) and not self._caving(contract)
        if wanted and (picks_chest(text) or (yes and not contract.get("reason", "").startswith("obstacle:bell_zone"))):
            return await self._chest_taken(p, contract, wanted, await self._worker_cmd(f"humanai worker usechest {cid} {wanted} {p}"))
        full = _FULL_CHEST.get(contract.get("reason", "")) if contract.get("paused") == "true" else None
        if (added and not (wtype == "mira" and parse_chest_label(text))) or (full and picks_chest(text)):
            role = chest_role_named(text, "") or full or work
            if role == "seeds" and wanted == "supply":
                role = "supply"
            if role in (*_SEVERAL.get(wtype, ()), *_LISTS.get(wtype, ())):
                plus = "+" if role in owned and role not in _LISTS.get(wtype, ()) else ""
                return await self._chest_taken(p, contract, role + plus, await self._show_chest(p, cid, role + plus))
        if asks_about_chests(text):
            if line := await self._chest_answer(p, wtype, ChestQuestion("all")):
                return line
            lines = [] if wtype == "bram" and "pay" == wanted else [await self._list_places(p, cid, "chest")]
            return "\n".join([*lines, *([self._wmsg("bram_any_chest")] if wtype == "bram" else []), self._change_chest_hint(wtype)])
        which = f"{cid}:which"  # "đổi rương này" names no role: he asks, and "the pay chest" answers
        open_question = time.time() - self._chest_asked_at.get(which, 0.0) < _CONFIRM_SEC
        named = chest_role_named(text, work)
        if moves_to_chest(text) or (open_question and named and is_chest_order(text) and len(text.split()) <= 6):
            if not named:
                self._chest_asked_at[which], self._chest_asked_of[which] = self._note_question(p), p.lower()
                await self._glow(p)
                return self._change_chest_hint(wtype)
            self._chest_asked_at.pop(which, None)
            role = "pay" if wtype == "bram" else named
            return await self._chest_taken(p, contract, role, await self._show_chest(p, cid, role))
        if intent in {"use_chest", "mark_drop_chest"} and is_chest_order(text):
            role = parse_chest_role(text) or "drop"
            if role == "seeds":
                if wtype != "tomas":
                    return ""  # goods for Odette, not a chest of hers
                role = wanted if wanted == "supply" else role  # he asked where the seeds are
            return await self._chest_taken(p, contract, role, await self._show_chest(p, cid, role))
        if wtype != "mira" and intent in {"label_chest", "chat"} and is_chest_order(text) and re.search(r"\b(?:in|into|to|vao|trong) (?:this|that) (?:chest|box|barrel)\b|\bvao ruong (?:nay|do|kia)\b", _clean(text)):
            return self._change_chest_hint(wtype)  # "put everything in this chest"
        return ""

    def _change_chest_hint(self, wtype: str) -> str:
        change = self._wmsg("change_chest_bram" if wtype == "bram" else "change_chest", work=self._wmsg(f"work_chest_{wtype}") if wtype != "bram" else "")
        return "\n".join([change, self._wmsg("more_chests"), *([self._wmsg("seed_chest_hint")] if wtype == "tomas" else [])])

    async def _chest_answer(self, p: str, wtype: str, asked: ChestQuestion) -> str:
        """Shows the chests asked about: all of them as a list to click, one role or number with a beam of light, or says what the
        chest in sight is. "" when the server mod is too old for that."""
        what = {"all": "panel", "role": asked.role, "number": str(asked.number), "this": "report"}[asked.kind]
        try:
            raw = await self._worker_cmd(f"humanai worker chests {p} {wtype} {what}")
        except WorkerUnreachable:
            return ""
        rec = parse_record(raw)
        chests = [(int(n), roles.split("+"), tuple(int(v) for v in at.split(","))) for n, roles, at in re.findall(r"\bc(\d+)=([\w+]+)@([-\d,]+)", raw)]

        def names(roles: list[str]) -> str:
            return " and ".join(self._wmsg("place_materials" if wtype == "bram" and r == "supply" else f"place_{r}") for r in roles)

        if asked.kind == "all":
            return self._wmsg("chest_panel" if chests else "chest_panel_none")
        feet = [int(v) for v in rec.get("feet", "0,0,0").split(",")]

        def where(chest: tuple[int, list[str], tuple[int, ...]]) -> str:
            n, roles, (x, y, z) = chest
            far = round(math.hypot(x - feet[0], z - feet[2]))
            way = f"{far} blocks {compass_direction(x - feet[0], z - feet[2]).lower()}" if far > 3 else "right here"
            return self._wmsg("chest_where", n=n, what=names(roles), x=x, y=y, z=z, way=way)

        of_role = [ch for ch in chests if asked.role in ch[1]]
        if asked.kind == "this":
            look = int(rec.get("look", -1))
            if look < 0:
                return self._wmsg("err_no_chest_in_sight")
            seen = next((ch for ch in chests if ch[0] == look), None)
            if asked.role and seen and asked.role in seen[1]:
                return self._wmsg("chest_yes", what=names(seen[1]))
            line = self._wmsg("chest_is", what=names(seen[1]), n=seen[0]) if seen else self._wmsg("chest_not_mine")
            if asked.role:
                line = f"{self._wmsg('chest_no')} {line}" if seen else line
                line = "\n".join([line, *(where(ch) for ch in of_role[:1])])
            return line
        found = of_role if asked.kind == "role" else [ch for ch in chests if ch[0] == asked.number]
        if not found:
            return self._wmsg("chest_none_such") if asked.kind == "role" else self._wmsg("places_none")
        return "\n".join([*(where(ch) for ch in found[:4]), self._wmsg("chest_beam")])

    async def _bram_chest_question(self, p: str, message: str) -> bool:
        """True when the player asked about Bram's chests and got his answer. It costs him no open question."""
        text = strip_tags(message)
        asked = chest_question(text, "supply")
        try:
            line = await self._chest_answer(p, "bram", asked) if asked else ""
        except WorkerRefused as exc:
            line = self._refusal_line(exc)
        if not line:
            return False
        await self.memory.add_turn("bram", p, "user", text)
        await self._worker_say(p, "bram", line)
        return True

    async def _show_chest(self, p: str, cid: str, role: str) -> str:
        """The chest in sight, or the one last tapped with the Surveyor's Wand, takes the role."""
        try:
            return await self._worker_cmd(f"humanai worker usechest {cid} {role} {p}")
        except WorkerRefused as exc:
            if exc.code != "no_chest_in_sight":
                raise
            sel = parse_record(await self._worker_cmd(f"humanai worker sel {p}"))
            tapped = sel["pos2"] if sel.get("pos2", "none") != "none" else sel.get("pos1", "none")
            if tapped == "none" or sel.get("dim") != "minecraft:overworld":
                raise
            try:
                return await self._worker_cmd(f"humanai worker setchest {cid} {role} {tapped.replace(',', ' ')}")
            except WorkerRefused as tapped_exc:
                raise (exc if tapped_exc.code in {"not_container", "unloaded"} else tapped_exc) from None

    async def _place_chest(self, p: str, contract: dict[str, str], role: str) -> str:
        try:
            reply = await self._worker_cmd(f"humanai worker placechest {contract['id']} {role} {p}")
        except WorkerUnreachable:  # an older server mod: the chest he looks at will do, but none appears by itself
            reply = await self._worker_cmd(f"humanai worker usechest {contract['id']} {role} {p}")
        return await self._chest_taken(p, contract, role, reply)

    async def _share_chest(self, p: str, contract: dict[str, str], role: str, other: str) -> str:
        """ "The same as Mira". For goods that is where Mira's goods are; without a name it is his own pay chest."""
        own = await self._own_chests(p)
        if role == "pay":
            at = own.get(other, {}).get("pay") if other else self._most_shared_pay_chest(own, contract["type"])
        else:
            theirs = own.get(other or contract["type"], {})
            at = next((theirs[r] for r in ((role, *_GOODS, "pay") if other else ("pay",)) if r in theirs), None)
        if at is None:
            return f"{self._wmsg('same_none')} {await self._ask_chest(contract, role)}"
        reply = await self._worker_cmd(f"humanai worker setchest {contract['id']} {role} {at[0]} {at[1]} {at[2]}")
        return await self._chest_taken(p, contract, role, reply)

    async def _chest_taken(self, p: str, contract: dict[str, str], role: str, reply: str) -> str:
        """Which chest it is now and who shares it, then the next thing he needs."""
        wtype = contract["type"]
        self._chest_taken_last[p.lower()] = (contract["id"], role.rstrip("+"), time.time())
        added, role = role.endswith("+"), role.rstrip("+")
        self._chest_asked_at.pop(f"{contract['id']}:{role}", None)
        cell = parse_record(reply).get("pos", "?,?,?").split(",")
        line = self._wmsg("chest_added" if added else f"chest_set_{role}", x=cell[0], y=cell[1], z=cell[2])
        try:
            own = await self._own_chests(p)
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.info("Chests of %s not listed: %s", p, exc)
            own = {}
        at = ",".join(cell)
        others = {t: [r for r, q in chests.items() if ",".join(str(v) for v in q[:3]) == at] for t, chests in own.items() if t != wtype}
        if sharing := [t for t, roles in others.items() if roles]:
            line = f"{line} {self._wmsg('chest_shared', names=self._crew(p, sharing))}"
        elsewhere = [t for t in others if "pay" in own[t] and "pay" not in others[t]]
        hint = f"pay_all_hint:{p.lower()}"
        if role == "pay" and elsewhere and not await self.memory.get_kv(hint):
            await self.memory.set_kv(hint, True)
            line = f"{line} {self._wmsg('pay_all_hint', names=self._crew(p, elsewhere))}"
        fresh = await self._worker_contract(p, wtype)
        return f"{line} {await self._worker_next_step(fresh) if fresh else ''}".strip()

    async def _pay_all_from(self, p: str, contract: dict[str, str]) -> str:
        """One pay chest for every contract of this player at once. A worker it is no use to keeps his own."""
        reply = await self._show_chest(p, contract["id"], "pay")
        cell = parse_record(reply).get("pos", "?,?,?").split(",")
        taken, refused = [contract["type"]], []
        for c in await self._list_worker_contracts():
            if not self._works_for(c, p):
                continue
            self._crew_names[f"{p.lower()}:{c['type']}"] = self._worker_first_name(c["worker"])
            if c["id"] == contract["id"]:
                continue
            try:
                await self._worker_cmd(f"humanai worker setchest {c['id']} pay {' '.join(cell)}")
                taken.append(c["type"])
            except WorkerRefused as exc:
                log.info("Shared pay chest refused for %s: %s", c["id"], exc)
                refused.append(c["type"])
        taken = list(dict.fromkeys(taken))
        line = self._wmsg("pay_all", names=self._crew(p, taken), x=cell[0], y=cell[1], z=cell[2])
        if refused:
            line = f"{line} {self._wmsg('pay_all_not', names=self._crew(p, refused))}"
        fresh = await self._worker_contract(p, contract["type"])
        return f"{line} {await self._worker_next_step(fresh) if fresh else ''}".strip()

    async def _bram_asks(self, p: str) -> str:
        """Bram's question for a pay chest, or "" when he has one or nobody can tell. Without one the player's pack pays him."""
        try:
            contract = await self._worker_contract(p, "bram")
            return await self._ask_chest(contract, "pay") if contract and self._missing_chest(contract) else ""
        except WorkerUnreachable as exc:
            log.info("Bram's contract with %s unknown: %s", p, exc)
            return ""

    async def _bram_materials_turn(self, p: str, message: str) -> bool:
        """True when the player named a chest Bram takes his materials from, or asked about his chests."""
        text = strip_tags(message)
        also = adds_chest(text) and parse_place_chest(text) is None and parse_chest_role(text) != "pay"
        if also or names_material_chest(text):
            try:
                reply = await self._worker_cmd(f"humanai builder supply {p}{' also' if also else ''}")
                cell = parse_record(reply).get("pos", "?,?,?").split(",")
                line = self._wmsg("bram_materials_also" if also else "bram_materials", x=cell[0], y=cell[1], z=cell[2])
            except WorkerRefused as exc:
                line = self._refusal_line(exc)
            except WorkerUnreachable as exc:
                log.warning("Bram's material chest: server unreachable (%s)", exc)
                return False
        elif asks_about_chests(text) and not self.settings.bram_contract_v2:
            line = self._wmsg("bram_any_chest")
        else:
            return False
        await self.memory.add_turn("bram", p, "user", text)
        await self._worker_say(p, "bram", line)
        return True

    async def _bram_chest_turn(self, p: str, message: str) -> bool:
        """True when the message was about Bram's chests and has been answered."""
        text = strip_tags(message)
        intent = detect_worker_chat_intent(text)
        pending = self._pending_worker_confirms.get(p.lower())
        answers = bool(pending and pending["wtype"] == "bram" and (is_consent(text) or is_refusal(text)))
        order, listed = parse_forget_order(text), parse_list_places(text)
        if order and order.kind not in {"chest", ""}:
            order = None
        # "yes" and "here" answer a price first, and may be plain talk about a building when he sees no chest
        yes = intent == "confirm_yes" and self._just_asked(f"bram-{self._bram_boss(p) or p.lower()}", "pay")
        bare = (yes or picks_chest(text)) and p.lower() not in self._builder_quotes
        if not (answers or order or listed == "chest" or bare or parse_place_chest(text) is not None or parse_same_chest(text) is not None or is_pay_for_all(text)
                or takes_chest_away(text) or (intent == "use_chest" and parse_chest_role(text) == "pay")
                or asks_about_chests(text) or moves_to_chest(text)):
            return False
        try:
            contract = await self._worker_contract(p, "bram")
            if contract:
                self._crew_spoke[contract["id"]] = p.lower()
            if not contract:
                line = ""
            elif answers and pending:
                self._pending_worker_confirms.pop(p.lower(), None)
                late = time.time() > pending["expires_at"]
                line = self._wmsg("kept") if late or is_refusal(text) else await self._run_worker_confirm(p, "bram", contract, pending)
            elif order:
                line = await self._forget_order(p, "bram", contract["id"], order)
            elif listed == "chest":
                line = await self._list_places(p, contract["id"], "chest")
            else:
                line = await self._chest_turn(p, contract, text, intent)
        except WorkerRefused as exc:
            if bare and exc.code == "no_chest_in_sight" and not mentions(text, "chest", "rương"):
                return False
            line = self._refusal_line(exc)
        except WorkerUnreachable as exc:
            log.warning("Bram's pay chest: server unreachable (%s)", exc)
            return False
        if line:
            await self.memory.add_turn("bram", p, "user", text)
            await self._worker_say(p, "bram", line)
        return bool(line)

    # ------------------------------------------------------------------ chests, fields and areas: list them, let one go

    async def _worker_places(self, p: str, cid: str) -> tuple[list[dict[str, Any]], list[tuple[int, ...]], list[tuple[int, ...]]]:
        """Every chest, field, pen and area of the contract, then the cells the player looks at and stands in."""
        raw = await self._worker_cmd(f"humanai worker places {cid} {p}")

        def cells(text: str) -> list[tuple[int, ...]]:
            return [tuple(int(v) for v in cell.split(",")) for cell in text.split("/") if cell]

        places: list[dict[str, Any]] = []
        for role, at in re.findall(r"(\w+)@([-\d,]+)", raw):
            kind, where = role if role in _SHOWN_LAND else "chest", cells(at)[0]
            known = next((q for q in places if (q["kind"], q["at"]) == (kind, where)), None)
            if known:
                known["roles"].append(role)
            else:
                places.append({"kind": kind, "at": where, "roles": [role]})
        rec = parse_record(raw)
        return places, cells(rec.get("look", "")), cells(rec.get("feet", ""))

    def _place_facts(self, place: dict[str, Any]) -> dict[str, Any]:
        at = place["at"]
        far = at[3:] or at  # a field is named by its middle
        return {"what": " and ".join(self._wmsg(f"place_{r}") for r in place["roles"]),
                "x": (at[0] + far[0]) // 2, "y": at[1], "z": (at[2] + far[2]) // 2}

    async def _list_places(self, p: str, cid: str, which: str) -> str:
        try:
            places, _, _ = await self._worker_places(p, cid)
        except WorkerUnreachable:
            return self._wmsg("places_unknown")
        shown = [(n, q) for n, q in enumerate(places, 1) if not which or (which == "chest") == (q["kind"] == "chest")]
        if not shown:
            return self._wmsg("places_none")
        glows = await self._glow(p, cid) and which != "chest"
        removable = [n for n, q in shown if q["kind"] != "tunnel"]
        return "\n".join([*(self._wmsg("place_item", n=n, **self._place_facts(q)) for n, q in shown), *([self._wmsg("places_glow")] if glows else []),
                          *([self._wmsg("places_hint", n=removable[-1])] if removable else [])])

    @staticmethod
    def _pick_place(
        order: ForgetOrder, places: list[dict[str, Any]], look: list[tuple[int, ...]], feet: list[tuple[int, ...]]
    ) -> dict[str, Any] | None:
        """The place meant by number, by role ("the pay chest"), by looking at it or by standing in it. Never a guess."""
        if order.number:
            return places[order.number - 1] if order.number <= len(places) else None
        kinds = {"": ("chest", "field"), "label": ("chest",), "area": _LAND}.get(order.kind, (order.kind,))
        found = [q for q in places if q["kind"] in kinds and (not order.role or order.role in q["roles"])]
        if len(found) == 1 and (order.role or found[0]["kind"] in {"area", "pen"}):
            return found[0]

        def inside(q: dict[str, Any]) -> bool:
            if q["kind"] == "chest":
                return q["at"] in look
            x1, y1, z1, x2, y2, z2 = q["at"]
            return any(x1 <= x <= x2 and y1 - 1 <= y <= y2 + 2 and z1 <= z <= z2 for x, y, z in (*look, *feet))

        def size(q: dict[str, Any]) -> int:
            return (q["at"][3] - q["at"][0] + 1) * (q["at"][5] - q["at"][2] + 1) if q["kind"] != "chest" else 0

        return min((q for q in found if inside(q)), key=size, default=None)

    @staticmethod
    def _what_follows(place: dict[str, Any], places: list[dict[str, Any]]) -> str:
        """The message key for what the worker can no longer do without this place, or ""."""
        rest = [r for q in places if q is not place for r in q["roles"]]
        for role in ("pay", "output", "produce", "stock", "drop", "area"):
            if role in place["roles"] and role not in rest:
                return f"forget_{role}"
        return "" if place["kind"] == "chest" or "field" in rest or "pen" in rest else "forget_field"

    async def _forget_order(self, p: str, wtype: str, cid: str, order: ForgetOrder) -> str:
        if wtype == "dorin" and order.kind == "area":
            return self._wmsg("forget_tunnel")
        if wtype != "mira" and order.kind == "label":
            return self._wmsg("err_no_label_there")
        try:
            places, look, feet = await self._worker_places(p, cid)
        except WorkerUnreachable:
            return self._wmsg("places_unknown")
        if order.every:
            kinds = _LAND if order.kind == "area" else (order.kind or "chest",)
            found = [q for q in places if q["kind"] in kinds and (not order.role or order.role in q["roles"])]
            if not found:
                return self._wmsg("places_none")
            self._arm_worker_confirm(p, wtype, "forget_all", places=found)
            named = [self._wmsg("place_item", n=n, **self._place_facts(q)) for n, q in enumerate(places, 1) if q in found]
            return "\n".join([*named, self._wmsg("ask_forget_all", count=len(found))])
        place = self._pick_place(order, places, look, feet)
        if place is None:
            if wtype == "mira" and look and not order.role and order.kind in {"chest", "label", ""} and not order.number:
                await self._worker_cmd(f"humanai mira unlabel {cid} {p}")  # one of the chests she only fills
                return self._wmsg("mira_unlabelled")
            return "\n".join([self._wmsg("forget_where"), *([await self._list_places(p, cid, "chest" if order.kind == "chest" else "")] if places else [])])
        if place["kind"] == "tunnel":
            return self._wmsg("forget_tunnel")
        follows = self._what_follows(place, places)
        if wtype == "bram" and follows == "forget_pay":
            follows = "forget_pay_bram"
        if not follows and not order.number:
            return await self._forget_place(p, wtype, cid, place)
        self._arm_worker_confirm(p, wtype, "forget", place=place)
        return self._wmsg("ask_forget", next=self._wmsg(follows) if follows else "", **self._place_facts(place))

    async def _forget_all(self, p: str, wtype: str, cid: str, places: list[dict[str, Any]]) -> str:
        """Lets go of all these places. One that is gone meanwhile is no reason to keep the others."""
        gone = 0
        for place in places:
            try:
                await self._worker_cmd(f"humanai worker forget {cid} {place['kind']} {' '.join(str(v) for v in place['at'][:3])}")
                gone += 1
            except WorkerRefused as exc:
                if exc.code != "not_used":
                    raise
        done = self._wmsg("forgot_all", count=gone)
        if wtype == "bram":
            return f"{done}\n{self._wmsg('bram_any_chest')}"  # he still finds one beside his work
        contract = await self._worker_contract(p, wtype)
        nxt = await self._worker_next_step(contract) if contract else ""
        return done if nxt == self._wmsg("next_none") else f"{done} {nxt}".strip()

    async def _forget_place(self, p: str, wtype: str, cid: str, place: dict[str, Any]) -> str:
        await self._worker_cmd(f"humanai worker forget {cid} {place['kind']} {' '.join(str(v) for v in place['at'][:3])}")
        done = self._wmsg("forgot_chest" if place["kind"] == "chest" else "forgot_land", what=self._place_facts(place)["what"])
        contract = await self._worker_contract(p, wtype)
        nxt = await self._worker_next_step(contract) if contract else ""
        return done if nxt == self._wmsg("next_none") else f"{done} {nxt}".strip()

    # ------------------------------------------------------------------ readable state

    def _ore_rates(self) -> str:
        return self._wmsg("dorin_ore_rates", common=16, mid=8, rare=1)  # fixed on the server

    def _cap_text(self, cap: int) -> str:
        return self._wmsg("cap_day", cap=cap) if cap > 0 else self._wmsg("cap_unlimited")

    async def _bond(self, player: str, wtype: str) -> dict[str, int]:
        """How close this worker is to this employer, as the server counts it: points (Emeralds paid), level, next, off and
        fast (percent), mult (percent, a second worker costs more). {} from an older server mod: no level, no discount."""
        if wtype not in _BOND_TYPES:
            return {}
        try:
            rec = parse_record(await self._worker_cmd(f"humanai worker bond {wtype} {sanitize_player(player)}"))
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.info("No bond of %s with %s: %s", wtype, player, exc)
            return {}
        return {k: int(v) for k, v in rec.items() if v.isdigit()}

    @staticmethod
    def _per_emerald(base: int, mult: int, off: int) -> int:
        """Whole units for one Emerald, exactly as BondPolicy.unitsPerEmerald in the mod."""
        return max(1, base * 10_000 // (max(100, mult) * (100 - off)))

    async def _unit_rates(self, player: str, wtype: str, contract: dict[str, str] | None = None) -> dict[str, int]:
        """What this employer really gets for an Emerald, by price field; {} for those who are not paid by the unit."""
        if wtype not in {"mira", "tomas", "dorin"}:
            return {}
        bond = await self._bond(player, wtype)
        mult = bond.get("mult") or round(100 * float((contract or {}).get("mult", 1)))
        prices = self.worker_catalog.worker_types[wtype]["prices"]
        return {f: self._per_emerald(n, mult, bond.get("off", 0)) for f, n in prices.items() if f.endswith("_per_emerald")}

    async def _bond_gain(self, player: str, wtype: str, bond: dict[str, int]) -> str:
        """What the present level brings, "" for a stranger. Bram's discounts together have a limit, so his own may count less."""
        off = bond["off"]
        if wtype == "bram":
            off = min(off, _MAX_BRAM_DISCOUNT - await self._cedric_discount(player))
        if not bond["level"]:
            return ""
        work = self._wmsg("bond_work_dorin" if wtype == "dorin" else "bond_work")
        line = self._wmsg("bond_gain" if off else "bond_faster", work=work, off=f"{off}%", fast=f"{bond['fast']}%")
        return f"{line}\n{self._wmsg('bond_field', size='{0}x{0}'.format(bond['field']))}" if "field" in bond else line

    async def _bond_line(self, player: str, wtype: str) -> str:
        """How close they are, what it brings and what is missing to the next level; "" when the server does not know."""
        bond = await self._bond(player, wtype)
        if "level" not in bond:
            return ""
        level = bond["level"]
        return " ".join(s for s in (
            self._wmsg("bond_state", points=bond["points"], level=self._wmsg(f"bond_level_{level}")),
            await self._bond_gain(player, wtype, bond),
            self._wmsg("bond_next", points=bond["next"] - bond["points"], level=self._wmsg(f"bond_level_{level + 1}")) if bond["next"] else "",
        ) if s)

    async def _tell_bond(self, player: str, wid: str, wtype: str) -> None:
        """One line for a new level, at once or on the next visit. A level that a refund took back is not told twice."""
        if player not in self.online_players:
            return
        bond = await self._bond(player, wtype)
        level, key = bond.get("level", 0), f"bond_told:{wtype}:{player.lower()}"
        if level <= int(await self.memory.get_kv(key) or 0):
            return
        await self.memory.set_kv(key, level)
        lines = [self._wmsg("bond_up", level=self._wmsg(f"bond_level_{level}")), await self._bond_gain(player, wtype, bond)]
        hired_with = BRAM_TOOLS.get(str(self.active_builders.get(self._bram_boss(player), {}).get("tier")), 1) if wtype == "bram" else 0
        if wtype in {"bram", "dorin"} and level > hired_with:
            lines.append(self._wmsg("bond_tools", tools=self._wmsg(f"bond_tools_{level}")))
        await self._worker_say(player, wid, "\n".join(lines))

    async def _worker_quote(self, player: str, wtype: str, contract: dict[str, str] | None = None) -> str:
        price = self.worker_catalog.get_price
        rates = await self._unit_rates(player, wtype, contract)
        if wtype == "mira":
            return self._wmsg("quote_mira", stacks=rates["stacks_per_emerald"])
        if wtype == "tomas":
            return self._wmsg("quote_tomas", crops=rates["crops_per_emerald"], animals=rates["animals_per_emerald"])
        if wtype == "dorin":
            return self._wmsg("quote_dorin", blocks=rates["blocks_per_emerald"], ores=self._ore_rates(),
                              cave=price("dorin", "caving_emeralds", 6))
        if wtype == "odette":
            return self._wmsg("quote_odette", fee=f"{self.worker_catalog.get_odette_tiers()[0]['fee_pct']}%")
        return self._wmsg(
            "kestrel_prices", guide=price("kestrel", "guide_blocks_per_emerald", 500),
            **{s: price("kestrel", f"{s}_emeralds", 4) for s in ("scout_hint", "explorer_map", "treasure_map", "map_fill")},
        )

    async def _worker_next_step(self, contract: dict[str, str]) -> str:
        """What the owner has to do before the work can start or go on."""
        wtype, has = contract["type"], contract.get("has")
        if has is None:  # an older server mod does not say what is missing
            return self._wmsg("next_plan" if wtype == "dorin" else "next_funds")
        reason = contract.get("reason", "")
        owned = has.split("+")
        no_chest = reason in _STOP_CHEST and _STOP_CHEST[reason] not in owned
        if contract.get("paused") == "true" and not no_chest and (remedy := self._stop_remedy(reason)):
            return remedy
        if missing := self._missing_chest(contract):
            return await self._ask_chest(contract, missing)
        if wtype == "bram":
            return self._wmsg("next_none")
        if wtype == "dorin" and "plan" not in owned:
            return self._wmsg("next_plan")
        if contract.get("fields") == "0" and "pen" not in owned:
            return self._wmsg("next_area")
        if wtype == "odette":
            st = parse_record(await self._worker_cmd(f"humanai odette status {contract['id']}"))
            return self._wmsg("next_none" if int(st.get("allows", 0)) else "next_sell")
        steps = [] if int(contract.get("funds", 0)) > 0 else [self._wmsg("next_funds")]
        if contract.get("labels") == "0":
            steps.append(self._wmsg("next_label"))
        return " ".join(steps) or self._wmsg("next_none")

    def _stop_remedy(self, reason: str) -> str:
        """What the owner has to say before a stopped worker goes on, or "" when it goes on by itself."""
        if reason.startswith("obstacle:bell_zone"):
            return self._wmsg("next_bell")
        if reason == "no_zone":
            return self._wmsg("next_area")
        if reason in _FULL_CHEST:
            return self._wmsg("next_full")
        return self._wmsg("next_continue") if reason.split(":")[0] in _NEEDS_CONTINUE else ""

    async def _stop_line(self, contract: dict[str, str] | None, reason: str, at: str = "") -> str:
        """Why he stopped. For want of a chest it is the question for that one chest."""
        role = _STOP_CHEST.get(reason)
        if contract and role and role not in contract.get("has", role).split("+"):
            return await self._ask_chest(contract, role)
        return self._stopped_line(reason, at)

    def _stopped_line(self, reason: str, at: str = "") -> str:
        if reason == "done":
            return self._wmsg("going_dorin_done")
        key = "state_stuck" if reason in _STUCK else "state_paused"
        return f"{self._wmsg(key, why=self._why_text(reason, at))} {self._stop_remedy(reason)}".strip()

    def _why_text(self, reason: str, at: str = "") -> str:
        words = reason.split(":")
        code = f"obstacle_{words[1]}" if words[0] == "obstacle" and len(words) > 1 else words[0]
        if f"worker_why_{code}" not in self.messages.messages:
            log.warning("Worker stop reason without a player text: %s", reason)
            code = "other"
        xyz = at.split(",")
        near = f" {self._wmsg('at', x=xyz[0], y=xyz[1], z=xyz[2]).strip()}" if len(xyz) == 3 else ""
        return self._wmsg(f"why_{code}", at=near)

    def _where_line(self, pos: tuple[float, float, float, str] | None) -> str:
        return self._wmsg("state_at", x=math.floor(pos[0]), y=math.floor(pos[1]), z=math.floor(pos[2])) if pos else ""

    async def _worker_status(self, p: str, contract: dict[str, str]) -> str:
        """Where the worker is, how much is done, and what comes next or what he needs."""
        wtype, reason = contract["type"], contract.get("reason", "other")
        paused, unpaid = contract.get("paused") == "true", contract.get("unpaid") == "true"
        if contract.get("turn") == "false" and not paused and not unpaid:
            where = await self._queue_line(contract.get("owner", p), wtype)
        elif contract.get("online") == "true":
            where = self._where_line(await self.get_player_pos(self._worker_name(contract.get("worker", wtype))))
        else:
            where = self._wmsg("state_home" if paused or unpaid else "state_resting")
        try:
            st = parse_record(await self._worker_cmd(f"humanai {wtype} status {contract['id']}"))
        except (WorkerRefused, WorkerUnreachable):
            st = {}
        step, _, total = st.get("step", "").partition("/")
        nxt = await self._stop_line(contract, reason) if paused else await self._worker_next_step(contract)
        if unpaid and not paused and "pay" in contract.get("has", "pay").split("+"):
            nxt = self._wmsg("going_soon") if nxt == self._wmsg("next_none") else f"{self._wmsg('state_unpaid')} {nxt}"
        elif not paused and wtype == "dorin" and step and step == total != "0":
            nxt = self._wmsg("going_dorin_done")
        elif nxt == self._wmsg("next_none"):
            need = contract.get("need", "")
            busy = wtype == "tomas" and contract.get("online") == "true" and 2 * int(st.get("mature", 0)) > int(st.get("planted", 0))  # most of it stands ripe
            nxt = self._wmsg("state_stuck", why=self._why_text(need)) if need else self._wmsg("going_tomas_busy" if busy else f"going_{wtype}")
        return " ".join(s for s in (where, self._work_done_line(contract, st), nxt, await self._bond_line(p, wtype)) if s)

    def _work_done_line(self, contract: dict[str, str], st: dict[str, str]) -> str:
        wtype = contract["type"]
        facts = {"units": contract.get("units", "0"), "funds": max(0, int(contract.get("funds", contract.get("credit", "0"))))}
        step, _, total = st.get("step", "").partition("/")
        if wtype == "dorin" and int(total or 0):
            return self._wmsg("state_tunnel", step=step, length=total, **facts)
        if wtype != "odette":
            line = self._wmsg("state_done", what=self._wmsg(f"what_{wtype}"), **facts)
            return f"{line} {self._wmsg('state_ripe', count=st['mature'], size=st['planted'])}" if int(st.get("planted", 0)) else line
        if not st:
            return ""
        cap, earned = int(st.get("cap", 0)), int(st.get("earnedToday", 0))
        cap_txt = self._wmsg("cap_left", left=max(0, cap - earned)) if cap else self._wmsg("cap_none")
        sold = self._sold_text(st)
        return " ".join(s for s in (
            self._wmsg("state_sold", items=sold) if sold else "",
            self._wmsg("state_left", left=st["left"]) if int(st.get("left", 0)) else "",
            self._wmsg("state_odette", earned=earned, cap=cap_txt, fee=f"{st.get('fee', '30')}%"),
        ) if s)

    async def _at_work_line(self, p: str, contract: dict[str, str], key: str) -> str:
        """ "hired", "back" or "resumed", unless the worker serves another owner first: then the place in line."""
        nxt = await self._worker_next_step(contract)
        if contract.get("turn") == "false" and contract.get("unpaid") != "true":
            return f"{await self._queue_line(contract.get('owner', p), contract['type'])} {nxt}"
        return self._wmsg(key, npc=self._worker_first_name(contract.get("worker", contract["type"])), next=nxt)

    async def _queue_line(self, p: str, wtype: str) -> str:
        q = parse_record(await self._worker_cmd(f"humanai worker queue {wtype} {p}"))
        if int(q.get("pos", -1)) <= 0:
            return self._wmsg("state_yours")
        return self._wmsg("state_waiting", pos=q["pos"], eta=q.get("etaMin", "?"))

    async def _heard_as(self, p: str, wtype: str, wid: str, contract: dict[str, str], text: str, say: str) -> str:
        """An order in the player's own words, put by the language model into words that are understood. Only what the
        worker takes orders for is done, a sale only after a yes; "" when it is no order after all."""
        if (is_question(text) and not is_polite_request(text)) or is_declining(text):
            return ""
        if detect_worker_chat_intent(say) in {"confirm_yes", "confirm_no", "stop", "forget_place"}:  # those take the player's own words
            return ""
        log.info("%s heard %r as %r", wid, text[:80], say)
        return await self._worker_turn(p, wtype, wid, {**contract, "guessed": "true"}, say)

    async def _worker_talk(self, p: str, wid: str, contract: dict[str, str] | None, text: str, plain: str = "") -> str:
        """Ordinary talk goes to the language model with the real contract facts; offline there is a plain line. The model
        may also tell that it was an order in other words."""
        from .world_director import CONVERSATION_STYLE_RULE  # the director imports this module

        ch = self._worker_char(wid)
        wtype = str(ch.get("worker_type", wid))
        name = str(ch.get("display_name", wid))
        nxt = await self._worker_next_step(contract) if contract else self._wmsg("next_trip")
        facts, answer = await self._known_line(wid, p, text)
        if not answer and contract and is_declining(text) and not is_refusal(text):
            answer = self._wmsg("how_pause")  # "don't harvest the pumpkins": all or nothing
        if not answer and asks_about_trade(text, wtype):
            answer = f"{await self._worker_quote(p, wtype, contract)} {nxt}"
        fallback = answer or plain or self._wmsg("talk", next=self._wmsg("talk_hint") if nxt == self._wmsg("next_none") else nxt)
        # The same limit on language model calls as for every other NPC: a quick follow-up waits for its answer, a
        # flood gets the plain line
        left = self.settings.chat_cooldown_sec - (time.time() - self._worker_talk_at.get(p.lower(), 0.0))
        if left > self.settings.chat_cooldown_sec:
            return fallback
        self._worker_talk_at[p.lower()] = time.time() + max(0.0, left)
        if left > 0:
            await asyncio.sleep(left)
        c = contract or {}
        facts += build_worker_llm_context(WorkerChatContext(
            display_name=name, worker_type=wtype, units_done=int(c.get("units", 0)), wages_paid=int(c.get("wages", 0)),
            balance_remaining=max(0, int(c.get("funds", 0))),
            last_stop_reason=self._why_text(c["reason"]) if c.get("reason", "none") != "none" else "",
        ))
        decision = await self.brain.decide(
            system_prompt=(
                self.lore.prompt_block(wid) +
                f"You are {name}, {ch.get('title', 'worker')} of Valoria, hired by the player. {ch.get('personality', '')} "
                "Speak English. About work, wages and the realm state only the facts given here; never invent numbers, "
                "never promise an action. "
                + (f"When the player tells you to do something in his own words, use the action tool \"order\" with args {{\"say\":\"...\"}}, where say is one of "
                   f"these lines with his goods, numbers and directions: {'; '.join(_SAY[wtype])}. When none of them fits, say plainly that you cannot do that. "
                   if contract and wtype in _SAY else "")
                + "Small talk about yourself, the day or the weather is welcome: answer it, do not turn it "
                "into work. Reply as JSON "
                '{"speech":"...","emotion":"friendly","action":{"tool":"none","args":{}},"reputation_delta":0,"memory_note":""}.'
                + CONVERSATION_STYLE_RULE
            ),
            history=await self.memory.get_recent_turns(wid, p, limit=10),
            user_context=(
                f"{facts}\nHow close you and the player are: {await self._bond_line(p, wtype) or 'unknown'}\n"
                f"Rates: {await self._worker_quote(p, wtype, contract)}\nWhat the player should do next (only if he asks about the work, and never twice): {nxt}\n"
                f"{await self._build_human_memory_block(wid, p, text)}\n"
                f"{self._format_player_message_data(p, text)}"
            ),
            fallback_speech=fallback,
        )
        if contract and decision.tool == "order" and wtype in _SAY:
            say = " ".join(str(decision.args.get("say", "")).split())[:160]
            if line := await self._heard_as(p, wtype, wid, contract, text, say):
                return line
            decision.speech = fallback  # it spoke as if the work were done
        speech = " ".join((decision.speech or "").split())
        if not speech or _RAW_REPLY.search(speech):
            speech = fallback
        await self._post_chat_memory_update(wid, name, p, text, speech, decision.memory_note, apply_rep=False, record=False)
        return speech

    # ------------------------------------------------------------------ Mira

    async def _mira_turn(self, p: str, cid: str, contract: dict[str, str], text: str, intent: str) -> str:
        if intent == "label_chest":
            labels = parse_chest_label(text)
            if not labels:
                return self._wmsg("err_no_label")
            try:
                res = parse_record(await self._worker_cmd(f"humanai mira label {cid} {p} {'|'.join(labels)}"))
            except WorkerRefused as exc:
                if exc.code != "no_label":
                    raise
                res = {}
            known = [c.replace("_", " ") for c in res.get("cats", "").split(",") if c]
            known += [word for key, word in (("misc", "everything else"), ("drop", "goods to sort")) if res.get(key) == "true"]
            return self._wmsg("mira_labelled", labels=", ".join(known)) if known else self._wmsg("mira_unknown_label")
        if intent == "propose_layout":
            raw = await self._worker_cmd(f"humanai mira propose {cid}")
            plan = [(int(m[1]), int(m[2]), int(m[3]), m[4]) for m in re.finditer(r"(-?\d+),(-?\d+),(-?\d+)=([^;]+)", raw)]
            if not plan:
                return self._wmsg("mira_proposal_none")
            self._arm_worker_confirm(p, "mira", "propose", plan=plan)
            return self._wmsg("mira_proposal", plan=", ".join(f"{x},{y},{z}: {c}" for x, y, z, c in plan[:6]))
        return ""

    # ------------------------------------------------------------------ Tomas

    async def _tomas_turn(self, p: str, cid: str, contract: dict[str, str], text: str, intent: str) -> str:
        if intent in {"bonemeal_on", "bonemeal_off"}:
            await self._worker_cmd(f"humanai tomas bonemeal {cid} {str(intent == 'bonemeal_on').lower()}")
            return self._wmsg(f"tomas_{intent}")
        if intent in {"feeding_on", "feeding_off", "set_pen_cap"}:
            now = parse_record(await self._worker_cmd(f"humanai tomas status {cid}"))
            allowed, cap = now.get("feeding") == "true", int(now.get("cap", 24))
            if intent == "feeding_off":
                await self._worker_cmd(f"humanai tomas feeding {cid} false {cap}")
                return self._wmsg("tomas_feeding_off")
            if intent == "set_pen_cap":
                m = re.search(r"\d+", text)
                cap = max(1, min(24, int(m.group(0)))) if m else cap
                # A cap is not a permission: feeding stays exactly as the owner left it.
                await self._worker_cmd(f"humanai tomas feeding {cid} {str(allowed).lower()} {cap}")
                return self._wmsg("tomas_cap" if allowed else "tomas_cap_off", cap=cap)
            if "pen" not in contract.get("has", "pen"):
                return self._wmsg("tomas_need_pen")
            self._arm_worker_confirm(p, "tomas", "feeding", cap=cap)
            return self._wmsg("tomas_ask_feeding", animals=(await self._unit_rates(p, "tomas", contract))["animals_per_emerald"])
        if intent in {"add_field", "expand_zone", "set_pen"}:
            zone, problem = await self._marked_zone(p, "tomas" if intent != "set_pen" else "pen")
            if zone is None:
                return f"{await self._give_surveyor_wand(p)} {problem}".strip()
            box = " ".join(str(v) for v in zone)
            await self._worker_cmd(f"humanai tomas {'setpen' if intent == 'set_pen' else 'addfield'} {cid} {box}")
            await self._glow(p, cid)
            return self._wmsg("tomas_pen_set" if intent == "set_pen" else "tomas_field_added")
        return ""

    # ------------------------------------------------------------------ Dorin

    async def _dorin_turn(self, p: str, cid: str, contract: dict[str, str], text: str, intent: str) -> str:
        if intent in {"mine_ores_on", "mine_ores_off"}:
            await self._worker_cmd(f"humanai dorin mineores {cid} {str(intent.endswith('on')).lower()}")
            return self._wmsg(f"dorin_ores_{intent.rsplit('_', 1)[1]}", ores=self._ore_rates())
        if intent in {"discard_cobble_on", "discard_cobble_off"}:
            await self._worker_cmd(f"humanai dorin discardcobble {cid} {str(intent.endswith('on')).lower()}")
            return self._wmsg(f"dorin_cobble_{intent.rsplit('_', 1)[1]}")
        at_bell = contract.get("paused") == "true" and contract.get("reason", "").startswith("obstacle:bell_zone")
        if intent == "approve_bell" or (at_bell and intent == "confirm_yes"):
            return await self._dorin_bell_ok(cid)
        parts = [] if talks_of_digging(text) else parse_tunnel_plan(text)
        asks = is_question(text) or is_question_like(text)  # "where are the diamonds?" wants an answer, no tunnel
        if not asks and (depth := ore_depth(text)) is not None and len(parts) < 2 and not any(q.length or q.direction or q.target_y is not None or q.kind == "stairs_up" for q in parts):
            # "dig for diamonds": down to where they are, unless he is that deep already
            pos, end = await self.get_player_pos(p), contract.get("endy", "")
            on = "plan" in contract.get("has", "").split("+") and not wants_new_tunnel(text) and end
            y = int(end) if on else math.floor(pos[1]) if pos else depth
            parts = [*([TunnelPart("stairs_down", "", 0, "", depth)] if y > depth else []), TunnelPart("horizontal", "", 64, "", None)]
        exact = any(q.length or q.direction or q.target_y is not None for q in parts)
        if not parts or intent in {"status", "ask_price"} or (
            intent != "dig_tunnel" and (is_question(text) or (is_question_like(text) and not exact))
        ):
            return ""
        if mentions(text, "chest", "rương", "thùng") and not exact:
            return ""  # "put everything you dig in this chest" is no tunnel
        return await self._dorin_propose(p, contract, text, parts)

    async def _dorin_propose(self, p: str, contract: dict[str, str], text: str, parts: list[TunnelPart]) -> str:
        """Repeat route, size and price. A running contract goes on from its end unless a new tunnel is asked for."""
        has_plan = "plan" in contract.get("has", "").split("+")
        fresh = not has_plan or wants_new_tunnel(text)
        pos = await self.get_player_pos(p)
        if not pos:
            return self._wmsg("no_position")
        if fresh and pos[3] != "minecraft:overworld":
            return self._wmsg("overworld_only")
        start = tuple(math.floor(v) for v in pos[:3])
        end_y = contract.get("endy", "")  # where the present tunnel ends; an older server mod does not say
        y = start[1] if fresh else int(end_y) if end_y else None
        direction = next((q.direction for q in parts if q.direction), "") or await self._look_direction(p)
        profile = next((q.profile for q in parts if q.profile), "2x3")
        plan: list[tuple[str, str, int, str]] = []
        for q in parts:
            direction, profile = q.direction or direction, q.profile or profile
            length = q.length or 32
            if q.target_y is not None:
                if y is None or q.kind == "horizontal":
                    return self._wmsg("dorin_bad_depth")
                length = y - q.target_y if q.kind == "stairs_down" else q.target_y - y
                if length <= 0:
                    return self._wmsg("dorin_bad_depth")
            length = max(1, min(1024, length))
            if y is not None:
                y += {"stairs_down": -length, "stairs_up": length}.get(q.kind, 0)
            plan.append((q.kind, direction, length, profile))
        blocks = sum(n * int(pr[0]) * (int(pr[2]) + (k != "horizontal")) for k, _, n, pr in plan)
        cost = -(-blocks // (await self._unit_rates(p, "dorin", contract))["blocks_per_emerald"])
        self._arm_worker_confirm(p, "dorin", "tunnel", plan=plan, start=start if fresh else None)
        spoken = "; ".join(
            self._wmsg(f"dorin_part_{k}", dir=self._wmsg(f"dir_{d}"), length=n, profile=pr) for k, d, n, pr in plan
        )
        if not fresh:
            return self._wmsg("dorin_confirm_more", plan=spoken, blocks=blocks, cost=cost)
        line = self._wmsg("dorin_confirm_new", plan=spoken, blocks=blocks, cost=cost, ores=self._ore_rates())
        return f"{self._wmsg('dorin_replaces')} {line}" if has_plan else line

    async def _look_direction(self, p: str) -> str:
        vec = await self.get_player_look_vec(p)
        if not vec:
            return "north"
        yaw = math.degrees(math.atan2(-vec[0], vec[2])) % 360.0
        return _LOOK_DIRECTIONS[int((yaw + 45.0) % 360.0 // 90.0)]

    async def _dorin_dig(self, p: str, cid: str, contract: dict[str, str], pending: dict[str, Any]) -> str:
        start = pending["start"]
        if start:
            at = " ".join(str(v) for v in start)
            await self._worker_cmd(f"humanai dorin clearsegments {cid}")
            await self._worker_cmd(f"humanai dorin setstart {cid} {at}")
        for kind, direction, length, profile in pending["plan"]:
            await self._worker_cmd(f"humanai dorin addsegment {cid} {kind} {direction} {length} {profile}")
        await self._worker_cmd(f"humanai dorin start {cid}")
        contract = await self._worker_contract(p, "dorin") or contract
        if self._caving(contract):
            return self._wmsg("cave_tunnel_later")
        await self._bring_worker(p, contract)
        line = await self._at_work_line(p, contract, "dorin_started" if int(contract.get("funds", 1)) > 0 else "dorin_noted")
        stairs = any(kind != "horizontal" for kind, *_ in pending["plan"])
        return f"{line} {self._wmsg('dorin_need_cobble')}" if stairs else line

    async def _dorin_is_through(self, cid: str) -> bool:
        try:
            step, _, total = parse_record(await self._worker_cmd(f"humanai dorin status {cid}")).get("step", "").partition("/")
        except (WorkerRefused, WorkerUnreachable):
            return False
        return step == total not in {"", "0"}

    async def _dorin_bell_ok(self, cid: str) -> str:
        await self._worker_cmd(f"humanai dorin approvebell {cid} true")
        await self._worker_cmd(f"humanai dorin start {cid}")
        return self._wmsg("dorin_bell_ok")

    # ------------------------------------------------------------------ Odette

    async def _handle_odette_encounter(
        self, player: str, *, fee: int, cap: int, tier: int, x: int, y: int, z: int
    ) -> None:
        """Odette walks up to a trading player and offers her service (HO.1), one player at a time."""
        if not self.settings.worker_odette:
            return
        p = sanitize_player(player)
        now = time.time()
        self._odette_pending_offers = {k: v for k, v in self._odette_pending_offers.items() if now <= v["expires_at"]}
        if self._odette_pending_offers and (
            p.lower() not in self._odette_pending_offers or self._worker_name("odette").lower() in await self._online_names()
        ):
            return
        spots = await self._free_spots("minecraft:overworld", x, y, z, 8)
        if not spots or not await self._spawn_worker("odette", p, "odette", (*spots[-1], "minecraft:overworld")):
            return
        self._odette_pending_offers[p.lower()] = {
            "player": p, "fee": fee, "cap": cap, "expires_at": now + _WAIT_SEC, "at": [x, y, z],
        }
        await self._save_odette_offers()
        await self._worker_say(p, "odette", self._wmsg("odette_pitch", fee=f"{fee}%", cap=self._cap_text(cap)))

    async def _odette_without_contract(self, p: str, text: str, intent: str) -> str:
        offer = self._odette_pending_offers.get(p.lower())
        if offer and time.time() <= offer["expires_at"]:
            if intent == "confirm_yes" or is_hire_order(text, ("Odette",)):
                at = offer.get("at")  # she sells in the village where she asked, not where the player went meanwhile
                pos = await self.get_player_pos(p) if at else None
                if pos and (pos[3] != "minecraft:overworld" or self._blocks_from_zone(
                        self._odette_zone(at), *(math.floor(v) for v in pos[:3])) > _MAX_BLOCKS_FROM_ZONE):
                    return self._wmsg("odette_come_back", x=at[0], z=at[2])
                self._odette_pending_offers.pop(p.lower(), None)
                await self._save_odette_offers()
                return (await self._hire_worker(p, "odette", via_merchant=True, site=at))[1]
            if intent == "confirm_no":
                self._odette_pending_offers.pop(p.lower(), None)
                await self._save_odette_offers()
                await self.rcon.command(f"humanai odette cooldown {p} decline")
                await self._worker_say(p, "odette", self._wmsg("odette_declined"))
                await self._send_greeting_odette_away()
                return ""
            return self._wmsg("odette_explain", fee=f"{offer['fee']}%", cap=self._cap_text(offer["cap"]))
        if not await self.memory.get_kv(f"worker_unlocked:odette:{p.lower()}"):
            return self._wmsg("meet_odette")
        return await self._worker_without_contract(p, "odette", text, intent)

    async def _save_odette_offers(self) -> None:
        """Kept over a restart of the director, so a waiting Odette still knows whom she asked."""
        await self.memory.set_kv("odette_offers", self._odette_pending_offers)

    async def _send_greeting_odette_away(self) -> None:
        if self._odette_pending_offers:
            return
        try:
            if any(c.get("worker") == "odette" for c in await self._list_worker_contracts()):
                return
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.info("Odette's contracts unknown (%s); she is only greeting, so she leaves.", exc)
        await self._logout_worker(self._worker_name("odette"))

    async def _tick_odette_offers(self, now: float) -> None:
        for p_key, offer in list(self._odette_pending_offers.items()):
            if now <= offer["expires_at"]:
                continue
            self._odette_pending_offers.pop(p_key, None)
            await self._save_odette_offers()
            await self.rcon.command(f"humanai odette cooldown {offer['player']} ignore")
            await self._worker_say(offer["player"], "odette", self._wmsg("odette_ignored"))
            await self._send_greeting_odette_away()

    @staticmethod
    def _goods_text(items: tuple[str, ...]) -> str:
        names = [i.split(":")[1].replace("_", " ") for i in items]
        return " and ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)

    def _order_text(self, order: SellOrder) -> str:
        """ "wheat and carrot", "everything villagers buy except diamond"."""
        if not order.every:
            return self._goods_text(order.items)
        return self._wmsg("odette_everything_but", items=self._goods_text(order.kept)) if order.kept else self._wmsg("odette_everything")

    async def _odette_allow(
        self, cid: str, contract: dict[str, str], items: tuple[str, ...], reserve: int, only: bool = False, named: str = ""
    ) -> str:
        for item in ALL_GOODS if only else ():
            if item not in items:
                try:
                    await self._worker_cmd(f'humanai odette revoke {cid} "{item}"')
                except WorkerRefused as exc:
                    if exc.code != "not_allowed":
                        raise
        for item in items:
            await self._worker_cmd(f'humanai odette allow {cid} "{item}" {reserve}')
        key = "odette_allowed" if reserve else "odette_allowed_all"
        done = self._wmsg(key, items=named or self._goods_text(items), reserve=reserve)
        return f"{done} {await self._worker_next_step(contract)}"

    @staticmethod
    def _sold_text(st: dict[str, str]) -> str:
        """ "120 wheat, 48 paper" from `sold=minecraft:wheat*120,...`; "" when nothing was sold or an older mod does not say."""
        goods = re.findall(r"\w+:(\w+)\*(\d+)", st.get("sold", ""))
        return ", ".join([f"{n} {name.replace('_', ' ')}" for name, n in goods[:4]] + ["and more"] * (len(goods) > 4))

    async def _tell_odette_done(self, player: str) -> bool:
        """One report per finished order: what was sold and earned. The server keeps it until it was told, so it also waits
        for an owner who is away. At most one a game day; False when there is nothing to report."""
        p = sanitize_player(player)
        cid = f"odette-{p.lower()}"
        try:
            st = parse_record(await self._worker_cmd(f"humanai odette status {cid}"))
        except (WorkerRefused, WorkerUnreachable):
            return False
        if st.get("done") not in {"no_stock", "daily_cap"} or not self._sold_text(st):
            return False
        if time.time() - self._odette_told_at.get(p.lower(), 0.0) < _WAIT_SEC:
            return True
        self._odette_told_at[p.lower()] = time.time()
        await self._worker_say(p, "odette", self._wmsg(f"odette_done_{st['done']}", items=self._sold_text(st), earned=st.get("net", "0")))
        try:
            await self._worker_cmd(f"humanai odette reported {cid}")
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.warning("Odette's report to %s could not be ticked off, it may come again: %s", p, exc)
        return True

    async def _odette_turn(self, p: str, cid: str, contract: dict[str, str], text: str, intent: str) -> str:
        if intent in {"allow_sell", "revoke_sell"}:
            order = parse_sell_order(text)
            if not order.items:
                unknown = self._wmsg("odette_which_item")
                return unknown if contract.get("guessed") else await self._worker_talk(p, contract.get("worker", "odette"), contract, text, unknown)
            if intent == "revoke_sell":
                gone = []
                for item in order.items:
                    try:
                        await self._worker_cmd(f'humanai odette revoke {cid} "{item}"')
                        gone.append(item)
                    except WorkerRefused as exc:
                        if exc.code != "not_allowed":
                            raise
                return self._wmsg("odette_revoked", items=self._goods_text(tuple(gone))) if gone else self._wmsg("err_not_allowed")
            named = self._order_text(order)
            costly = order.grouped and "minecraft:diamond" in order.items  # he may not think of them with "all ores"
            if order.every or order.only or costly or contract.get("guessed") or not is_sell_command(text):
                self._arm_worker_confirm(p, "odette", "sell", items=order.items, reserve=order.reserve, only=order.only, named=named)
                key = "odette_ask_sell_only" if order.only else "odette_ask_sell" if order.reserve else "odette_ask_sell_all"
                return self._wmsg(key, items=named, reserve=order.reserve)
            return await self._odette_allow(cid, contract, order.items, order.reserve, named=named)
        if intent == "daily_quest":
            q = await self._issue_odette_daily_quest(p)
            if q is None:
                return self._wmsg("odette_task_none")
            if q["status"] != "active":
                return self._wmsg("odette_task_done")
            return self._wmsg("odette_task", summary=self._odette_task_text(q))
        if intent == "reroll_quest":
            q = await self._reroll_odette_daily_quest(p)
            if q is None:
                return self._wmsg("odette_no_reroll")
            return self._wmsg("odette_task_changed", summary=self._odette_task_text(q))
        if intent == "turn_in_quest":
            return await self._deliver_odette_goods(p)
        return ""

    def _odette_task_text(self, q: dict[str, Any]) -> str:
        key = {
            "deliver_item": "goods", "market_guard": "guard", "slay_bandit": "bandit",
            "villager_trade": "trade_farmer" if q["target"] == "farmer" else "trade_any",
        }[q["quest_type"]]
        item = str(q["target"]).split(":")[-1].replace("_", " ")
        return self._wmsg(f"odette_task_{key}", count=q["required_count"], item=item)

    async def _odette_quest_state(self, player: str) -> dict[str, Any]:
        p_key = player.lower()
        if p_key not in self._odette_daily_state:
            self._odette_daily_state[p_key] = await self.memory.get_kv(f"odette_daily:{p_key}") or {}
        return self._odette_daily_state[p_key]

    async def _save_odette_quest(self, player: str, st: dict[str, Any]) -> None:
        self._odette_daily_state[player.lower()] = st
        await self.memory.set_kv(f"odette_daily:{player.lower()}", st)

    def _odette_daily_candidates(self, v_raw: str, *, gear_tier: int = 1) -> list[tuple[str, str, int]]:
        """(type, target, count) the player can really do: goods the zone buys, no trading task without villagers."""
        vr = (v_raw or "").lower()
        cfg = self.worker_catalog.odette_cfg["daily_quests"]
        goods = next((item for profs, item in (
            (("farmer",), "bread"), (("librarian",), "paper"), (("fletcher",), "stick"), (("cleric",), "rotten_flesh"),
            (("butcher", "toolsmith", "armorer", "weaponsmith"), "coal"),
        ) if any(pr in vr for pr in profs)), "bread")
        out = [
            ("deliver_item", f"minecraft:{goods}", cfg["deliver_count"]),
            ("market_guard", "hostile", cfg["market_guard_kills"]),
        ]
        if "minecraft:" in vr:
            out.append(("villager_trade", "farmer" if "farmer" in vr else "any", cfg["villager_trades_count"]))
        if gear_tier >= 2:
            out.append(("slay_bandit", "any", 1))
        return out

    async def _issue_odette_daily_quest(
        self, player: str, *, day_key: str | None = None, avoid_type: str = ""
    ) -> dict[str, Any] | None:
        p = sanitize_player(player)
        today = day_key or time.strftime("%Y-%m-%d", time.gmtime())
        st = await self._odette_quest_state(p)
        if st.get("day_key") == today and st.get("qid") and not avoid_type:
            return st
        if not self.worker_catalog.odette_cfg["daily_quests"]["enabled"]:
            return None
        contract = await self._worker_contract(p, "odette") if self.together else None
        v_raw = await self.rcon.command(f"humanai odette villagers {contract['id'] if contract else f'odette-{p.lower()}'}")
        try:
            gear_tier = int(getattr(await inspect_player_gear(self.rcon, p), "gear_tier", 1))
        except Exception:  # noqa: BLE001
            gear_tier = 1
        last_type = avoid_type or str(st.get("quest_type") or "")
        options = self._odette_daily_candidates(v_raw, gear_tier=gear_tier)
        qtype, target, need = random.choice([c for c in options if c[0] != last_type] or options)
        new = {
            "qid": f"odq-{p.lower()}-{today}-{int(time.time() * 1000)}",
            "day_key": today, "quest_type": qtype, "target": target, "required_count": need, "progress": 0,
            "reward_emeralds": 0, "rerolled": bool(avoid_type), "status": "active", "on_server": False,
            "expires_at": time.time() + 86_400.0,
        }
        await self._save_odette_quest(p, new)
        await self._push_odette_quest(p, new)
        return new

    async def _push_odette_quest(self, p: str, st: dict[str, Any]) -> None:
        """The server counts trades and kills, so it has to know the task; an unanswered try is repeated each minute."""
        try:
            await self._worker_cmd(
                f'humanai odette setquest {p} {st["qid"]} {st["quest_type"]} "{st["target"]}" {st["required_count"]}'
            )
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.warning("Odette task of %s is not on the server yet: %s", p, exc)
            return
        st["on_server"] = True
        await self._save_odette_quest(p, st)

    async def _reroll_odette_daily_quest(self, player: str, *, day_key: str | None = None) -> dict[str, Any] | None:
        today = day_key or time.strftime("%Y-%m-%d", time.gmtime())
        st = await self._odette_quest_state(player)
        if st.get("day_key") != today or not st.get("qid"):
            return await self._issue_odette_daily_quest(player, day_key=today)
        if st.get("rerolled") or st.get("status") != "active":
            return None  # a finished task was already rewarded today
        return await self._issue_odette_daily_quest(player, day_key=today, avoid_type=str(st["quest_type"]))

    async def _advance_odette_bandit_quest(self, killer: str) -> None:
        p = sanitize_player(killer)
        st = await self._odette_quest_state(p)
        if st.get("status") != "active" or st.get("quest_type") != "slay_bandit" or not st.get("qid"):
            return
        st["progress"] = int(st.get("progress", 0)) + 1
        await self._save_odette_quest(p, st)
        if st["progress"] >= int(st.get("required_count", 1)):
            await self._complete_odette_daily_quest(p, str(st["qid"]))

    async def _complete_odette_daily_quest(self, player: str, qid: str) -> bool:
        """Credit a finished task. It counts as done only once the server confirms; until then it is retried."""
        p = sanitize_player(player)
        st = await self._odette_quest_state(p)
        if st.get("qid") != qid or st.get("status") == "completed":
            return False
        st["status"] = "crediting"
        await self._save_odette_quest(p, st)
        try:
            reply = await self._worker_cmd(f"humanai odette completequest {p} {qid}")
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.warning("Odette task %s of %s not credited yet, will retry: %s", qid, p, exc)
            return False
        if not reply.startswith(("QUEST_CREDITED", "QUEST_ALREADY_CREDITED")):
            return False
        st["status"] = "completed"
        await self._save_odette_quest(p, st)
        return True

    async def _settle_odette_credits(self) -> None:
        """Profile-only idempotent credit; no worker/entity is created, even offline."""
        for player, state in await self.memory.get_pending_odette_credits():
            self._odette_daily_state[player.lower()] = state
            if not await self._complete_odette_daily_quest(player, str(state["qid"])):
                raise WorkerUnreachable("NPCs suppressed; Odette quest credit settlement pending")

    @npc_purchase
    async def _deliver_odette_goods(self, p: str) -> str:
        async with self._quest_lock:
            st = await self._odette_quest_state(p)
            if st.get("status") != "active" or st.get("quest_type") != "deliver_item":
                return self._wmsg("odette_no_delivery")
            need, item = int(st["required_count"]), str(st["target"])
            if not await self.guardrails.take_item(p, item, need):
                return self._wmsg("odette_missing_goods", count=need, item=item.split(":")[-1].replace("_", " "))
            previous = dict(st)
            st.update(progress=need, status="crediting")
            try:
                # The pending quest credit, not a disappearing NPC, owns the goods.
                await transfer_purchase(self, kv={f"odette_daily:{p.lower()}": st})
            except BaseException:
                if not purchase_handoff_committed():
                    st.clear()
                    st.update(previous)
                raise
            await self._complete_odette_daily_quest(p, str(st["qid"]))
            return self._wmsg("odette_delivered")

    # ------------------------------------------------------------------ Kestrel

    async def _kestrel_turn(self, p: str, text: str, intent: str) -> str:
        if is_guild_traitor(await self.memory.get_reputation(p, "valoria_guild")):
            return self._wmsg("low_standing")
        if not await self.memory.get_kv(f"worker_unlocked:kestrel:{p.lower()}"):
            return self._meet_first_line(p, "kestrel") if intent != "ask_price" else await self._hireling_line("kestrel", p)
        if intent == "ask_price" or _clean(text) in {"map", "maps", "a map", "ban do"}:
            return await self._worker_quote(p, "kestrel")
        if intent in {"status", "queue_status"}:
            return await self._kestrel_status(p)
        if intent in {"cancel_trip", "stop"} or (intent == "pause" and is_stop_order(text)) or mentions(text, "cancel", "hủy"):
            return await self._cancel_kestrel_trips(p)
        if intent == "chat" and complains(text):
            return f"{self._wmsg('complaint')} {await self._kestrel_status(p)}"
        if intent == "chat":
            intent = self._kestrel_wish(text)
        if is_declining(text) or re.search(r"^(?:what|how) (?:is|are|does|do)\b|\bla gi$|\bthe nao$", _clean(text)) and self.lore.rule("kestrel", text):
            intent = "chat"  # "don't find a village", "what is a treasure map?"
        if intent not in {"scout_hint", "explorer_map", "treasure_map", "map_fill", "guide_escort"}:
            await self._ensure_kestrel(p)
            return await self._worker_talk(p, "kestrel", None, text)
        service = "guide" if intent == "guide_escort" else intent
        target = self._parse_kestrel_target(text, service)
        if not target:
            return self._wmsg("kestrel_unknown_place")
        locked = await self._kestrel_locked_line(p, target, service)
        if locked:
            return locked
        if service == "guide":
            return await self._kestrel_guide_quote(p, target)
        cost = self.worker_catalog.get_price("kestrel", f"{service}_emeralds", 4)
        # Paid work always needs a yes: "I lost my treasure map" is not an order for a new one.
        self._arm_worker_confirm(p, "kestrel", "trip", service=service, target=target, cost=cost)
        key = "kestrel_cost" if service == "scout_hint" else "kestrel_cost_map"
        ask = "kestrel_ask_chart" if service == "map_fill" else "kestrel_ask_trip"
        return self._wmsg(ask, place=self._place_name(target), cost=self._wmsg(key, cost=cost))

    async def _kestrel_status(self, p: str) -> str:
        pos = await self.get_player_pos(self._worker_name("kestrel")) if "kestrel" in self._active_workers else None
        trips = await self._open_kestrel_trips(p)
        lines = [self._where_line(pos) or self._wmsg("state_away" if trips else "state_resting")]
        for tid in trips[:2]:
            st = parse_record(await self._worker_cmd(f"humanai kestrel status {tid}"))
            place = self._place_name(st.get("target", ""))
            wait = int(st.get("readyAt", 0)) / 1000.0 - time.time()
            if "service" not in st:
                lines.append(self._wmsg("state_kestrel", count=len(trips)))
                break
            if st["service"] == "GUIDE":
                leading = st.get("leading") == "true"
                here = pos if pos and pos[3] == st.get("dim") else None
                dist = round(math.hypot(int(st["tx"]) - here[0], int(st["tz"]) - here[2])) if here else "?"
                lines.append(self._wmsg("state_kestrel_guide" if leading and here else "state_kestrel_turn", place=place, dist=dist))
            elif st["service"] == "MAP_FILL":
                lines.append(self._wmsg("state_kestrel_map", count=st.get("cursor", "0")))
            elif wait > 0:
                lines.append(self._wmsg("state_kestrel_out", place=place, minutes=math.ceil(wait / 60)))
            else:
                lines.append(self._wmsg("state_kestrel_ready", place=place))
        return " ".join(lines if trips else [*lines, self._wmsg("state_kestrel_free"), self._wmsg("next_trip")])

    @staticmethod
    def _place_name(target: str) -> str:
        """The server looks for a village of any kind when asked for this one."""
        return "village" if target == "minecraft:village_plains" else target.split(":")[-1].replace("_", " ")

    def _kestrel_wish(self, text: str) -> str:
        """ "find me a village", "dẫn tôi đến làng": a known place and a verb are enough, for every trip is quoted first."""
        if not self._parse_kestrel_target(text, "scout_hint"):
            return "chat"
        if corrected(text) and len(corrected(text).split()) <= 3:  # "no, a desert"
            return "scout_hint"
        if mentions(text, "take me", "bring me", "walk me", "show me the way", "chỉ đường", "dẫn tôi", "dẫn ta", "dẫn mình", "dẫn đến", "đưa tôi", "đưa ta", "đưa mình"):
            return "guide_escort"
        if mentions(text, "map to", "map of", "draw", "bản đồ tới", "bản đồ đến"):
            return "explorer_map"
        if re.match(r"(?:i|we) (?:have |just )?(?:found|saw|live|lived|was|were)\b|(?:toi|minh) (?:vua |da )?(?:tim thay|thay|song|o)\b", _clean(text)):
            return "chat"
        return "scout_hint" if mentions(text, "any", "around", "i need", "i want", "want to see", "looking for", "tôi cần", "tôi muốn", "có", "is there", "near here", "nearby", "gần đây", "find", "locate", "where", "nearest", "closest", "look for", "tìm", "ở đâu", "gần nhất") else "chat"

    async def _ensure_kestrel(self, p: str) -> None:
        await self._bring_worker(p, {"type": "kestrel"})
        self._kestrel_last_busy_at = time.time()

    async def _kestrel_locked_line(self, p: str, target: str, service: str) -> str:
        """The lore hint for a place the player may not ask about yet, or "". Any doubt keeps it locked."""
        adv_id, need, lore = self._kestrel_unlock_meta(target)
        if not need or service == "map_fill" or await self._has_advancement_now(p, adv_id):
            return ""
        try:
            aff = int(parse_record(await self._worker_cmd(f"humanai kestrel affinity {p}")).get("value", 0))
        except (WorkerRefused, WorkerUnreachable):
            aff = 0
        return "" if aff >= need else lore

    async def _has_advancement_now(self, p: str, adv_id: str) -> bool:
        try:
            return "Test passed" in (await self.rcon.command(f"execute if entity @a[name={p},advancements={{{adv_id}=true}}]") or "")
        except Exception:  # noqa: BLE001
            return False

    async def _kestrel_dispatch_cmd(self, p: str, service: str, target: str, cost: int) -> str:
        adv_id, need, _ = self._kestrel_unlock_meta(target)
        adv = not need or await self._has_advancement_now(p, adv_id)
        elytra = await self._has_advancement_now(p, "minecraft:end/elytra")
        return f'humanai kestrel dispatch {p} {service} "{target}" {str(adv).lower()} {str(elytra).lower()} {cost}'

    async def _kestrel_guide_quote(self, p: str, target: str) -> str:
        """Learn the distance from an unpaid trip that is called off at once, then name the full price."""
        async with self._worker_lock:
            trip = parse_record(await self._worker_cmd(await self._kestrel_dispatch_cmd(p, "guide", target, 0)))
            if "id" not in trip:
                raise WorkerUnreachable("dispatch reply without a trip")
            await self._worker_cmd(f"humanai kestrel cancel {trip['id']}")
        if trip.get("found") == "false":
            return self._wmsg("kestrel_not_found")
        dist = int(trip.get("dist", 0))
        per = self.worker_catalog.get_price("kestrel", "guide_blocks_per_emerald", 500)
        cost = int(trip.get("price", 0)) or max(1, -(-dist // per))
        self._arm_worker_confirm(p, "kestrel", "trip", service="guide", target=target, cost=cost)
        return self._wmsg("kestrel_guide", place=self._place_name(target), dist=dist, cost=cost)

    async def _kestrel_trip(self, p: str, service: str, target: str, cost: int) -> str:
        """Take the payment, send her off, and give it back only when the trip surely did not start."""
        price = [("minecraft:map", 1)] if service in {"explorer_map", "treasure_map", "map_fill"} else []
        price.append(("minecraft:emerald", cost))
        await self._ensure_kestrel(p)
        async with self._worker_lock:
            cmd = await self._kestrel_dispatch_cmd(p, service, target, cost)
            # Written down before anything is taken, so a crash or a lost reply can always be settled later.
            claim = {"player": p, "takes": [[self.memory.new_token(), i, n] for i, n in price], "trip": self.memory.new_token()}
            await self.memory.set_kv("kestrel_claims", [*(await self.memory.get_kv("kestrel_claims") or []), claim])
            for token, item, count in claim["takes"]:
                got, _ = await self._run_once(token, f"clear {p} {item} {count}")
                if got is None:
                    return self._wmsg("kestrel_checking")
                if got < count:
                    await self._settle_kestrel_claim(claim)
                    if item == "minecraft:map":
                        return self._wmsg("kestrel_need_map")
                    return self._wmsg("kestrel_need_emeralds", cost=cost)
            _, reply = await self._run_once(claim["trip"], cmd)
            started = await self._settle_kestrel_claim(claim)
            if started is None:
                return self._wmsg("kestrel_checking")
            if not started:
                why = f"{self._refusal_line(WorkerRefused(reply))} " if reply.startswith("ERR ") else ""
                return why + self._wmsg("kestrel_refunded")
            trip = parse_record(reply)
            if "id" in trip:
                trips = await self.memory.get_kv("kestrel_trips") or {}
                await self.memory.set_kv("kestrel_trips", {**trips, trip["id"]: p.lower()})
        minutes = int(trip.get("durSec", 0)) // 60
        return self._wmsg("kestrel_departed", minutes=minutes) if minutes else self._wmsg("kestrel_accepted")

    async def _settle_kestrel_claim(self, claim: dict[str, Any]) -> bool | None:
        """Did the trip begin? If not, everything taken goes back. None: the server cannot say yet, the claim stays."""
        started, _ = await self._run_once(claim["trip"])
        taken = []
        for token, item, _count in claim["takes"]:
            got, _ = await self._run_once(token)
            if started is None or got is None:
                return None
            if got and not started:
                taken.append((item, got))
        left = [c for c in await self.memory.get_kv("kestrel_claims") or [] if c["trip"] != claim["trip"]]
        await self.memory.add_owed(claim["player"], taken, kv={"kestrel_claims": left})
        await self._forget_ledger_tokens(claim["trip"], *(t[0] for t in claim["takes"]))
        if taken:
            await self._deliver_owed_items(claim["player"])
        return bool(started)

    async def _settle_kestrel_claims(self) -> None:
        for claim in await self.memory.get_kv("kestrel_claims") or []:
            async with self._worker_lock:
                if claim not in (await self.memory.get_kv("kestrel_claims") or []):
                    continue  # settled while we waited for the lock
                started = await self._settle_kestrel_claim(claim)
            if started is None:
                return
            await self._tell_owner(claim["player"], "kestrel", "kestrel_accepted" if started else "kestrel_refunded")

    async def _open_kestrel_trips(self, p: str = "") -> list[str]:
        trips = await self.memory.get_kv("kestrel_trips") or {}
        still = {}
        for tid, owner in trips.items():
            try:
                if parse_record(await self._worker_cmd(f"humanai kestrel status {tid}")).get("delivered") != "true":
                    still[tid] = owner
            except WorkerRefused:
                continue
        if still != trips:
            await self.memory.set_kv("kestrel_trips", still)
        return [tid for tid, owner in still.items() if not p or owner == p.lower()]

    async def _cancel_kestrel_trips(self, p: str) -> str:
        """The server pays back whatever is left of a cancelled trip."""
        done = 0
        for tid in await self._open_kestrel_trips(p):
            try:
                await self._worker_cmd(f"humanai kestrel cancel {tid}")
                done += 1
            except WorkerRefused as exc:
                log.info("Trip %s could not be cancelled: %s", tid, exc)
        return self._wmsg("kestrel_cancelled" if done else "kestrel_nothing_to_cancel")

    @staticmethod
    def _kestrel_unlock_meta(target: str) -> tuple[str, int, str]:
        t = (target or "").strip().lower()
        if t in {"minecraft:monument", "minecraft:mansion", "minecraft:trial_chambers", "minecraft:ancient_city"}:
            return (
                "minecraft:story/mine_diamond",
                30,
                "That site is perilous. Strike your own diamond vein first, or travel with me more often.",
            )
        if t in {"minecraft:fortress", "minecraft:bastion_remnant"}:
            return (
                "minecraft:story/enter_the_nether",
                40,
                "Brave the obsidian gate into the Nether yourself first, or travel with me more often.",
            )
        if t == "minecraft:stronghold":
            return (
                "minecraft:nether/obtain_blaze_rod",
                60,
                "Take a Blaze Rod from the Nether first, or travel with me until we know each other well.",
            )
        if t == "minecraft:end_city":
            return (
                "minecraft:end/kill_dragon",
                80,
                "Slay the Ender Dragon first, or travel with me until we trust each other blindly.",
            )
        return ("", 0, "")

    @staticmethod
    def _parse_kestrel_target(message: str, service: str) -> str:
        """The place the player named, or "" when it is none she knows. Nothing is ever guessed: a trip costs money."""
        if service == "treasure_map":
            return "minecraft:buried_treasure"
        if service == "map_fill":
            return "minecraft:overworld"
        return next((target for words, target in _KESTREL_PLACES if mentions(message, *words)), "")

    # ------------------------------------------------------------------ server events, wake-ups, upkeep

    async def _worker_event(self, ev: LogEvent) -> bool:
        """Mod events about hired workers. Returns False for any other event."""
        parts = ev.text.split("|")
        wid = parts[0].strip().lower()
        if ev.kind == "worker_wake":
            if self._is_worker_enabled(wid):
                self._queue_worker_wake(wid, ev.player, parts[1] if len(parts) > 1 else wid)
            else:
                log.warning("Ignored WORKER_WAKE for unknown or disabled worker %r.", wid)
        elif ev.kind == "worker_idle_logout":
            # Also for a switched-off worker type, or the bot would stay in the world.
            if wid in self.worker_catalog.characters:
                await self._logout_worker(self._worker_name(wid))
            else:
                log.warning("Ignored WORKER_IDLE_LOGOUT for unknown worker %r.", wid)
        elif ev.kind == "worker_low_pay":
            await self._tell_owner(ev.player, wid, "low_pay", remaining=parts[1] if len(parts) > 1 else "0")
        elif ev.kind == "worker_bond":
            await self._tell_bond(ev.player, wid, parts[1])
        elif ev.kind == "worker_produce_full":
            await self._tell_stop(ev.player, wid, "produce_full")
        elif ev.kind == "worker_expired":
            await self._note_expired(ev.text)
        elif ev.kind == "odette_encounter":
            fee, cap, tier, x, y, z = (int(v) for v in parts)
            await self._handle_odette_encounter(ev.player, fee=fee, cap=cap, tier=tier, x=x, y=y, z=z)
        elif ev.kind == "odette_tier_up":
            await self._tell_owner(ev.player, "odette", "tier_up", fee=f"{parts[1]}%", cap=self._cap_text(int(parts[2])))
        elif ev.kind == "odette_paybox_full":
            await self._tell_stop(ev.player, wid, "paybox_full")
        elif ev.kind == "odette_stop_reason":
            told = parts[1] in {"no_stock", "daily_cap"} and ev.player in self.online_players and await self._tell_odette_done(ev.player)
            if not told and parts[1] != "no_stock_chest":  # the answer to the hire already said what she needs
                await self._tell_stop(ev.player, wid, parts[1])
        elif ev.kind == "odette_quest_progress":
            st = await self._odette_quest_state(ev.player)
            cur, _, need = parts[1].partition("/")
            if st.get("qid") == parts[0] and st.get("status") == "active":
                st["progress"] = int(cur)
                await self._save_odette_quest(ev.player, st)
                if int(cur) >= int(need):
                    await self._complete_odette_daily_quest(ev.player, parts[0])
        elif ev.kind == "dorin_stop_reason":
            await self._tell_stop(ev.player, wid, parts[1], parts[2])
        elif ev.kind == "worker_stop_reason":
            await self._tell_stop(ev.player, wid, parts[1], parts[2])
        elif ev.kind == "dorin_cave":
            await self._handle_cave_event(ev.player, wid, parts[1], parts[2])
        elif ev.kind == "odette_move":
            await self._handle_villager_event(ev.player, wid, parts[1])
        elif ev.kind == "dorin_torch_missing":
            await self._tell_owner(ev.player, wid, "torch_missing")
        elif ev.kind == "dorin_pickaxe_returned":
            await self._tell_owner(ev.player, wid, "pickaxe_returned")
        elif ev.kind == "dorin_ore_exposed":
            ore = parts[1].split(":")[-1].replace("_ore", "").replace("_", " ")
            await self._tell_owner(ev.player, wid, "ore_exposed", ore=ore, step=parts[2])
        elif ev.kind in {"kestrel_hint", "kestrel_map_given", "kestrel_trip_done", "kestrel_guide_arrived"}:
            self._kestrel_last_busy_at = time.time()
            trips = await self.memory.get_kv("kestrel_trips") or {}
            if trips.pop(ev.text.split("|")[0], None):
                await self.memory.set_kv("kestrel_trips", trips)
        else:
            return False
        return True

    async def _tell_owner(self, player: str, wid: str, key: str, **kwargs: Any) -> None:
        if player in self.online_players:
            await self._worker_say(player, wid, self._wmsg(key, **kwargs))

    async def _tell_stop(self, player: str, wid: str, reason: str, at: str = "") -> None:
        if player not in self.online_players:
            return
        if player.lower() in self._answering:  # the log goes on meanwhile: chat and other events wait for nobody
            task = asyncio.create_task(self._tell_stop_after_answer(player, wid, reason, at))
            self._chat_tasks.add(task)
            task.add_done_callback(self._chat_tasks.discard)
            return
        contract = None
        cid = f"{self._worker_char(wid).get('worker_type', wid)}-{player.lower()}"
        if reason == "unpaid" and time.time() - self._funds_asked_at.get(cid, 0.0) < _CONFIRM_SEC:
            return  # the answer to his last words said so already
        if reason in _STOP_CHEST:
            try:
                contract = await self._worker_contract(player, str(self._worker_char(wid).get("worker_type", wid)))
            except WorkerUnreachable as exc:
                log.info("Contract of %s unknown: %s", player, exc)
            role = _STOP_CHEST[reason]
            if (contract and role not in contract.get("has", role).split("+")
                    and self._just_asked(contract["id"], role)):
                return  # he was asked for that very chest a moment ago, at the hire or with the tunnel plan
        await self._worker_say(player, wid, await self._stop_line(contract, reason, at))

    async def _tell_stop_after_answer(self, player: str, wid: str, reason: str, at: str) -> None:
        while player.lower() in self._answering:
            await asyncio.sleep(0.1)
        await self._tell_stop(player, wid, reason, at)

    async def _note_expired(self, contract_id: str) -> None:
        """Tell the owner now, or on the next visit."""
        wtype, _, owner = contract_id.partition("-")
        name = next((o for o in self.online_players if o.lower() == owner), "")
        if name:
            await self._tell_owner(name, wtype, "expired")
            return
        key = f"worker_expired:{owner}"
        await self.memory.set_kv(key, [*(await self.memory.get_kv(key) or []), wtype])

    def _queue_worker_wake(self, worker_id: str, owner: str, worker_type: str) -> None:
        key = (worker_id.strip().lower(), owner.strip().lower())
        if key[0] and all((w, o.lower()) != key for w, o, _ in self._worker_wake_queue):
            self._worker_wake_queue.append((key[0], owner.strip(), worker_type.strip()))

    async def _tick_workers(self, now: float) -> None:
        """Worker upkeep; it also runs with no real player online, because workers go on working (D16)."""
        epoch = getattr(self.rcon, "connect_epoch", 0)
        if self._worker_synced_epoch != epoch and now - self._last_worker_sync_try_at >= 30.0:
            self._last_worker_sync_try_at = now
            await self._sync_worker_config_to_java()
        if self._worker_reconciled_epoch != epoch and self._worker_synced_epoch == epoch:
            self._worker_reconciled_epoch = epoch
            await self._reconcile_workers()
        if self._worker_wake_queue and now - self._last_worker_spawn_at >= 10.0:
            await self._wake_next_worker(now)
        if self.online_players:
            for wid, info in list(self._active_workers.items()):
                aura, name = self._worker_char(wid).get("aura_particle"), info["mc_name"]
                if aura:
                    await self.rcon.command(f"execute at {name} if entity @a[name=!{name},distance=..32] run particle {aura} force")
        await self._tick_idle_words(now)
        if now - self._last_worker_minute_at >= 60.0:
            self._last_worker_minute_at = now
            await self._worker_minute(now)

    # ------------------------------------------------------------------ a word nobody asked for

    async def _open_to_talk(self, npc_id: str, player: str, dist: float, now: float) -> bool:
        """The owner stands near, is awake, in no fight or talk and did not ask for quiet. Asks the server only when all
        the snapshot knows is fine, so at most once in 15 seconds."""
        p_key = player.lower()
        if (
            self._snapshot_activity.get(p_key, {}).get("state", "ACTIVE") != "ACTIVE" or p_key in self._player_chat_busy
            or now < self._idle_retry_at.get(p_key, 0.0) or now - self.chat_rate_limit.get(p_key, 0.0) < 20.0
            or self._is_player_near_hostile_roaming(player)
        ):
            return False
        self._idle_retry_at[p_key] = now + 15.0
        p = sanitize_player(player)
        act = await self._query_player_activity(p, live=True)
        if act["state"] != "ACTIVE" or "failed" in (await self.rcon.command(f"execute if entity @a[name={p},tag=!{QUIET_TAG}]") or ""):
            return False
        return self._idle_words.can_speak(npc_id, p, dist=dist, in_combat=act["in_combat"] or act["hostile_near"], now=now)

    async def _tick_idle_words(self, now: float) -> None:
        """A worker greets its returning owner; a companion has a word after a won fight or at dusk. Positions come from the
        snapshot; an older server mod sends none, and then nobody speaks unasked."""
        reach = self._idle_words.max_dist
        for wid, info in list(self._active_workers.items()):
            owner = next((o for o in self.online_players if o.lower() == info["owner"].lower()), "")
            me, him, key = self._snapshot_bot_positions.get(info["mc_name"].lower()), self.player_positions.get(owner), (wid, info["owner"].lower())
            if not me:
                continue
            dist = self._dist(me[:3], him[:3]) if him and him[3] == me[3] else math.inf
            if dist > reach:
                self._near_at.setdefault(key, 0.0)
                continue
            away = now - self._near_at.get(key, now)
            if away >= self._idle_words.cooldown_sec and self._idle_words.ready(wid, owner, now):
                if not await self._open_to_talk(wid, owner, dist, now):
                    continue  # he is still owed the greeting
                try:
                    line = await self._greeting_line(owner, wid, info["worker_type"])
                except (WorkerRefused, WorkerUnreachable) as exc:
                    log.info("%s has no news for %s: %s", wid, owner, exc)
                    line = ""
                if line:
                    await self._worker_say(owner, wid, line, ambient=True)
                for other, o_key in list(self._near_at):  # one greeting for each return, however many work here
                    if o_key == key[1]:
                        self._near_at[(other, o_key)] = now
            self._near_at[key] = now
        for act in [a for a in self.active_roaming.values() if a.is_companion]:
            kind, until = self._companion_moment.get(act.owner_player.lower(), ("", 0.0))
            pos = self.player_positions.get(act.owner_player)
            if now >= until:
                self._companion_moment.pop(act.owner_player.lower(), None)
            if now >= until or not pos or pos[3] != act.dimension:
                continue
            if await self._open_to_talk(act.npc_id, act.owner_player, self._dist(pos[:3], (act.x, act.y, act.z)), now):
                del self._companion_moment[act.owner_player.lower()]
                cfg, p = self.roaming_cfgs[act.npc_id], sanitize_player(act.owner_player)
                line = self._pick_variant(act.npc_id, f"remark_{kind}", self.lore.remarks[act.npc_id][kind]).replace("{player}", p)
                await self.rcon.npc_say(
                    p, act.display_name, cfg["title"], cfg["chat_color"], line, cfg["icon"],
                    to_player=p, bubble_host=act.mc_name, ambient=True,
                )

    async def _greeting_line(self, owner: str, wid: str, wtype: str) -> str:
        """What he lacks, else what he did since the owner last heard of it, else a plain greeting."""
        contract = await self._worker_contract(owner, wtype) if wtype != "kestrel" else None
        if contract:
            if self._caving(contract):
                return ""  # they are on the road together
            if contract.get("paused") == "true":
                return await self._stop_line(contract, contract.get("reason", "other"))
            step = await self._worker_next_step(contract)
            if step != self._wmsg("next_none"):
                return step
            if contract.get("need"):
                return self._wmsg("state_stuck", why=self._why_text(contract["need"]))
            key, units = f"worker_seen:{contract['id']}", int(contract.get("units", 0))
            seen = await self.memory.get_kv(key)
            await self.memory.set_kv(key, [units, int(contract.get("wages", 0))])
            line = self._idle_words.format_template(self._worker_char(wid), units - seen[0]) if seen and units > seen[0] else ""
            if line:
                return line
        return self.lore.greeting(wid, sanitize_player(owner), self._pick_variant)

    async def _wake_next_worker(self, now: float) -> None:
        wid, owner, wtype = self._worker_wake_queue.pop(0)
        try:
            contract: dict[str, str] | None = {"type": wtype}
            if wtype != "kestrel":
                contract = await self._worker_contract(owner, wtype)
            pos = await self._worker_site(owner, contract) if contract else None
        except WorkerUnreachable as exc:
            log.warning("Cannot wake %s for %s now: %s", wid, owner, exc)
            self._queue_worker_wake(wid, owner, wtype)
            self._last_worker_spawn_at = now
            return
        if pos is None:
            log.warning("No known place to wake %s for %s; not spawned.", wid, owner)
            return
        await self._spawn_worker(wid, owner, wtype, pos)
        self._last_worker_spawn_at = now

    async def _worker_minute(self, now: float) -> None:
        for player in list(self.online_players):
            st = await self._odette_quest_state(player)
            if st.get("status") == "crediting":
                await self._complete_odette_daily_quest(player, str(st["qid"]))
            elif st.get("status") == "active" and st.get("on_server") is False:
                await self._push_odette_quest(sanitize_player(player), st)
        for player in [p for p in self.online_players if now - self._odette_told_at.get(p.lower(), now) >= _WAIT_SEC]:
            del self._odette_told_at[player.lower()]
            await self._tell_odette_done(player)  # an order that was done within a day of the last report
        try:
            await self._settle_cave_claims()
            await self._settle_kestrel_claims()
            idle = now - self._kestrel_last_busy_at >= _WAIT_SEC
            if "kestrel" in self._active_workers and idle and not await self._open_kestrel_trips():
                await self._logout_worker(self._worker_name("kestrel"))
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.warning("Kestrel upkeep postponed: %s", exc)

    async def _reconcile_workers(self) -> None:
        """After a restart on either side: learn which bots are here and tell owners about changed rates."""
        if not self._odette_pending_offers:
            self._odette_pending_offers = dict(await self.memory.get_kv("odette_offers") or {})
            name = self._worker_name("odette")
            for offer in self._odette_pending_offers.values():
                if name.lower() in await self._online_names():
                    self._active_workers["odette"] = {"mc_name": name, "owner": offer["player"], "worker_type": "odette"}
        try:
            contracts = await self._list_worker_contracts()
        except (WorkerRefused, WorkerUnreachable) as exc:
            log.warning("Worker contracts could not be listed: %s", exc)
            return
        for c in contracts:
            if (
                c.get("online") == "true" and c.get("turn") == "true"
                and c["type"] in _WORKER_TYPES and c["worker"] in self.worker_catalog.characters
            ):
                self._active_workers[c["worker"]] = {
                    "mc_name": self._worker_name(c["worker"]), "owner": c["owner"], "worker_type": c["type"],
                }
            owner = next((o for o in self.online_players if o.lower() == c["owner"].lower()), "")
            if owner:
                await self._announce_new_rate(owner, c)

    async def _announce_new_rate(self, player: str, contract: dict[str, str]) -> None:
        """A changed rate counts only after the owner heard it; until then the server keeps charging the old one."""
        if contract.get("held") != "true":
            return
        await self._worker_say(player, contract["worker"], self._wmsg("price_change", quote=await self._worker_quote(player, contract["type"], contract)))
        await self.rcon.command(f"humanai worker acceptprices {contract['id']}")

    async def _seen_contracts(self, player: str, *, shared: bool = True) -> list[dict[str, str]]:
        out = []
        for wtype in CONTRACT_TYPES:
            if not self._is_worker_enabled(wtype):
                continue
            try:
                contract = await self._worker_contract(player, wtype, shared=shared)
            except WorkerUnreachable as exc:
                log.warning("No %s news for %s: %s", wtype, player, exc)
                continue
            if contract and "units" in contract:
                out.append(contract)
        return out

    async def _remember_worker_progress(self, player: str) -> None:
        """What the owner has seen so far; the summary on the next visit counts from here."""
        for c in await self._seen_contracts(player, shared=False):
            await self.memory.set_kv(f"worker_seen:{c['id']}", [int(c["units"]), int(c["wages"])])

    async def _deliver_worker_join_notices(self, player: str) -> None:
        p = sanitize_player(player)
        for ctx in self._worker_pending_summaries.pop(p.lower(), []):
            await self._worker_say(p, "bram", self._wmsg("summary_bram", units=ctx.units_done))
        paused = await self._paused_builder_news(p)
        if paused:
            await self._worker_say(p, "bram", paused)
        for wtype in await self.memory.get_kv(f"worker_expired:{p.lower()}") or []:
            await self._worker_say(p, wtype, self._wmsg("expired"))
        await self.memory.set_kv(f"worker_expired:{p.lower()}", [])
        await self._tell_cave_news(p)
        await self._tell_villager_news(p)
        if p.lower() in self.active_builders:
            await self._tell_bond(p, "bram", "bram")
        for c in await self._seen_contracts(p, shared=False):
            seen = await self.memory.get_kv(f"worker_seen:{c['id']}")
            units, wages = int(c["units"]), int(c["wages"])
            if seen and units > seen[0]:
                line = self._wmsg("summary", units=units - seen[0], what=self._wmsg(f"what_{c['type']}"), wages=max(0, wages - seen[1]))
                if c["type"] == "dorin" and await self._dorin_is_through(c["id"]):
                    line = f"{line} {self._wmsg('going_dorin_done')}"
                await self._worker_say(p, c["worker"], line)
            stopped = c.get("reason", "none") if c.get("paused") == "true" else "unpaid" if c.get("unpaid") == "true" else "owner"
            if stopped != "owner":  # it may have stopped while nobody was there to hear it
                await self._worker_say(p, c["worker"], await self._stop_line(c, stopped))
            if c["type"] == "odette":
                await self._tell_odette_done(p)
            await self._announce_new_rate(p, c)
            await self._tell_bond(p, c["worker"], c["type"])
        await self._remember_worker_progress(p)

    # ------------------------------------------------------------------ settings pushed to the server

    async def _sync_worker_config_to_java(self) -> bool:
        """Push flags, limits, prices and Mira's groups. True when every command was delivered."""
        s = self.settings
        cmds = [
            f"humanai worker config {s.worker_mode} {s.worker_rotate_minutes} {s.worker_max_per_type} "
            f"{s.worker_max_online} {s.worker_extra_price_percent} {s.worker_extra_max_mspt:.1f}",
            f"humanai worker syncprices {self.worker_catalog.to_java_sync_json()}",
        ]
        if not s.worker_tomas:
            cmds.append("humanai tomas releaseall")  # before the flag hides his contracts from that command
        cmds += [f"humanai {wtype} flag {str(self._is_worker_enabled(wtype)).lower()}" for wtype in _WORKER_TYPES]
        cmds += [
            f"humanai odette synccfg {self.worker_catalog.to_odette_synccfg_str()}",
            f"humanai dorin synccfg {self.worker_catalog.to_dorin_synccfg_str()}",
            f"humanai companionv2 flag {str(s.companion_v2).lower()}",
            f"humanai builder flag {str(s.bram_contract_v2).lower()}",
            f"humanai together {str(self.together).lower()}",
            *self._mira_category_commands(),
        ]
        ok = True
        for cmd in cmds:
            try:
                resp = await self.rcon.command(cmd) or ""
                if any(u in resp for u in _UNKNOWN_COMMAND):
                    log.warning("Server mod did not accept: %s (%s)", cmd[:80], resp[:80])
            except Exception as exc:  # noqa: BLE001
                ok = False
                log.warning("Worker settings not delivered (%s): %s", cmd[:80], exc)
        if ok:
            self._own_bot_names = True
            self._worker_synced_epoch = getattr(self.rcon, "connect_epoch", 0)
        return ok

    def _mira_category_commands(self) -> list[str]:
        """Mira's item groups: an empty object clears them, then pieces that each fit one RCON command are merged."""
        prefix = "humanai mira synccats "
        chunks: list[dict[str, list[str]]] = [{}]
        for item, cats in sorted(self._mira_custom_cats.items()):
            if len((prefix + json.dumps({**chunks[-1], item: cats}, separators=(",", ":"))).encode()) > MAX_RCON_CMD_BYTES - 64:
                chunks.append({})
            chunks[-1][item] = cats
        return [prefix + "{}", *(prefix + json.dumps(c, separators=(",", ":")) for c in chunks if c)]

    def _load_mira_categories_json(self) -> dict[str, list[str]]:
        path = self.settings.personas_dir / "mira_categories.yaml"
        if not path.is_file():
            return {}
        try:
            raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            cats = raw.get("categories") if isinstance(raw, dict) else {}
            inverted: dict[str, list[str]] = {}
            if isinstance(cats, dict):
                for cat, items in cats.items():
                    if not isinstance(items, list):
                        continue
                    ck = str(cat).strip().lower()
                    for item in items:
                        ik = str(item).strip().lower()
                        if ik:
                            inverted.setdefault(ik, []).append(ck)
            return inverted
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not load mira_categories.yaml: %s", exc)
            return {}

    def _worker_team_specs(self) -> list[tuple[str, str, str]]:
        return [
            (f"mc1_{wid}", str(ch.get("chat_color", "gold")), str(ch.get("team_prefix", "")))
            for wid, ch in self.worker_catalog.characters.items()
            if ch.get("team_prefix") and wid != "bram"  # Bram's team comes with the roaming NPCs
        ]
