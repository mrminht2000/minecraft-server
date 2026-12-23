"""Deterministic Rule-Based Fallback Engine for MC1 Living World NPCs.

Always speaks authentic Western High Fantasy English matching each character's
voice, while understanding player intents in both English and Vietnamese.
Guarantees full NPC interactivity even if mllm-gateway is offline.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from .llm_brain import NpcDecision


@dataclass
class FallbackContext:
    npc_id: str
    player: str
    message: str
    reputation: int = 0
    stance: str = "neutral"
    unclaimed_bounties: int = 0
    vip_unlocked: bool = False
    recent_events: list[dict[str, Any]] | None = None
    death_leaderboard: list[tuple[str, int]] | None = None


def _has_any(text: str, keywords: tuple[str, ...]) -> bool:
    return any(k in text for k in keywords)


def fallback_decide(ctx: FallbackContext, default_speech: str) -> NpcDecision:
    """Produce an in-character Western High Fantasy English response + action without LLM."""
    msg = ctx.message.lower().strip()
    npc = ctx.npc_id

    if npc == "god_aetherion":
        return _god_fallback(ctx.player, msg)
    if npc in {"garrett", "riven", "vexia", "kaelen", "rowan"}:
        return _roaming_fallback(ctx, msg)
    if npc in {"barnaby", "orin", "lyra", "aldric"}:
        return _role_fallback(ctx, msg)

    return NpcDecision(
        speech=default_speech,
        emotion="neutral",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )


# =============================================================================
# 1. NPC GOD: Seraph Aetherion Deterministic Script (High Fantasy English)
# =============================================================================
def _god_fallback(player: str, msg: str) -> NpcDecision:
    # Dismiss
    if _has_any(msg, ("farewell", "goodbye", "dismiss", "leave", "bye", "thanks aetherion", "thank you god", "tạm biệt", "lui đi", "biến đi", "cảm ơn thần")):
        return NpcDecision(
            speech=random.choice([
                f"May starlight guide thy steps, {player}. Call upon me when Valoria hath need.",
                f"I return to the high firmament. Walk with courage, traveler {player}.",
            ]),
            emotion="solemn",
            tool="dismiss",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Forbidden overpowered items -> graceful divine refusal
    if _has_any(msg, ("diamond", "kim cương", "netherite", "elytra", "totem", "beacon", "mending", "spawner", "creative", "/op", "give op")):
        return NpcDecision(
            speech=random.choice([
                f"The ancient pact forbids me from bestowing relics of great power, {player}. Forge thy own legend through trial!",
                f"Such treasures must be won by mortal hand, {player}. I grant only humble provisions, light, and counsel.",
            ]),
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Weather clear
    if _has_any(msg, ("rain", "storm", "weather", "clear sky", "thunder", "mưa", "bão", "tạnh", "quang mây")):
        return NpcDecision(
            speech=f"Thy plea is heard, {player}. Let the storm clouds part above Valoria!",
            emotion="solemn",
            tool="set_weather_clear",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Time day
    if _has_any(msg, ("dawn", "morning", "daytime", "set day", "too dark", "night", "trời tối", "trời sáng", "bình minh", "ban ngày")):
        return NpcDecision(
            speech=f"Let shadow yield to golden dawn! Continue thy works beneath the sun, {player}.",
            emotion="solemn",
            tool="set_time_day",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Heal & feed
    if _has_any(msg, ("heal", "dying", "low health", "hungry", "starving", "save me", "hồi máu", "ít máu", "sắp chết", "đói quá", "cứu")):
        return NpcDecision(
            speech=f"Celestial grace mends thy wounds and restores thy vigor, {player}. Tread carefully ahead!",
            emotion="friendly",
            tool="heal_and_feed",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Clear nearby monsters
    if _has_any(msg, ("monsters", "mobs", "creeper", "zombie", "surrounded", "ward", "banish", "quái vây", "nhiều quái", "xua quái")):
        return NpcDecision(
            speech=f"By radiant ward, begone creatures of shadow! The ground around {player} is cleansed!",
            emotion="solemn",
            tool="clear_hostile_nearby",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Minor buffs
    buff_map = [
        (("night vision", "see in dark", "nhìn đêm", "hang tối"), "night_vision", "Sight of the Owl"),
        (("fire resistance", "lava", "burning", "kháng lửa", "dung nham"), "fire_resistance", "Ward of Embers"),
        (("water breathing", "underwater", "dive", "thở nước", "lặn"), "water_breathing", "Breath of the Tides"),
        (("speed", "swift", "faster", "chạy nhanh", "tốc độ"), "speed", "Windstride"),
        (("slow falling", "feather", "rơi chậm"), "slow_falling", "Grace of the Zephyr"),
    ]
    for keys, eff, label in buff_map:
        if _has_any(msg, keys):
            return NpcDecision(
                speech=f"I bestow the blessing of {label} upon thee, {player}. Use its fleeting moments wisely!",
                emotion="friendly",
                tool="buff_minor",
                args={"effect": eff, "duration": 120},
                reputation_delta=0,
                memory_note="",
            )

    # Basic whitelisted item blessings
    item_map = [
        (("bread", "food", "bánh mì", "đồ ăn"), "bread", 8, "loaves of bread"),
        (("beef", "steak", "meat", "thịt"), "cooked_beef", 6, "roasted rations"),
        (("torch", "light", "đuốc"), "torch", 16, "torches"),
        (("wood", "oak", "log", "gỗ"), "oak_log", 16, "oak timber"),
        (("compass", "lost", "la bàn", "lạc đường"), "compass", 1, "wayfinder's compass"),
        (("boat", "thuyền"), "oak_boat", 1, "oak skiff"),
        (("water bucket", "bucket", "xô nước"), "water_bucket", 1, "vessel of pure water"),
        (("spyglass", "ống nhòm"), "spyglass", 1, "far-seeing spyglass"),
        (("campfire", "lửa trại"), "campfire", 1, "hearthfire"),
    ]
    for keys, item, count, label in item_map:
        if _has_any(msg, keys):
            return NpcDecision(
                speech=f"Accept this humble provision of {label}, {player}, to sustain thee upon the road.",
                emotion="friendly",
                tool="grant_blessing",
                args={"item": item, "count": count},
                reputation_delta=0,
                memory_note="",
            )

    # Locate hints (no teleport!)
    locate_map = [
        (("village", "làng"), "structure", "village_plains"),
        (("cherry", "anh đào"), "biome", "cherry_grove"),
        (("jungle", "rừng rậm"), "biome", "jungle"),
        (("desert", "sa mạc"), "biome", "desert"),
        (("mushroom", "nấm"), "biome", "mushroom_fields"),
        (("ancient", "deep dark", "thành cổ"), "structure", "ancient_city"),
        (("trial", "thử thách"), "structure", "trial_chambers"),
        (("fortress", "pháo đài"), "structure", "fortress"),
        (("monument", "đền biển"), "structure", "monument"),
    ]
    for keys, kind, target in locate_map:
        if _has_any(msg, keys):
            return NpcDecision(
                speech=f"I cast my celestial gaze across the horizon for thee, {player}...",
                emotion="solemn",
                tool="locate_hint",
                args={"kind": kind, "target": target},
                reputation_delta=0,
                memory_note="",
            )

    # QoL mod guidance
    if _has_any(msg, ("litematica", "blueprint", "schematic", "bản vẽ")):
        return NpcDecision(
            speech="Press M to open Litematica's arcane tome and wield a humble Stick to select regions or load schematics. Pair it with MiniHUD (H+C) for perfect spheres and domes!",
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(msg, ("tom", "storage", "chest", "kho", "rương")):
        return NpcDecision(
            speech="To forge a unified vault with Tom's Simple Storage, place an Inventory Connector touching thy chests, then mount a Crafting Terminal upon it!",
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(msg, ("what can you do", "help", "powers", "giúp được gì", "làm được gì")):
        return NpcDecision(
            speech="I may part storms, summon dawn, mend thy wounds, grant brief wards, reveal distant lands, banish nearby monsters, bestow humble supplies, and counsel thee on Valoria's lore.",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    return NpcDecision(
        speech=random.choice([
            f"I hear thy call, {player}. Dost thou seek counsel, clear skies, a humble blessing, or sight of distant lands?",
            f"Peace unto thee, {player}. Speak thy question plainly, and within Valoria's balance I shall aid thee.",
            f"The wilds stir with brigands and ancient secrets, {player}. Ask what thou wilt of survival or this realm's artifacts.",
        ]),
        emotion="solemn",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )


# =============================================================================
# 2. ROAMING NPCs Deterministic Scripts (Western High Fantasy English)
# =============================================================================
def _roaming_fallback(ctx: FallbackContext, msg: str) -> NpcDecision:
    npc = ctx.npc_id
    p = ctx.player

    hostile_words = ("no", "never", "fight", "duel", "shut up", "scram", "die", "attack", "bring it", "không", "cút", "đánh", "chiến", "solo", "mơ đi", "chơi luôn")
    peaceful_words = ("mercy", "sorry", "peace", "retreat", "spare", "yield", "friend", "farewell", "bye", "tha", "xin lỗi", "lui", "hòa bình", "tạm biệt")

    if npc == "garrett":
        if _has_any(msg, hostile_words):
            return NpcDecision(
                speech=f"Big words for a dead traveler, {p}! No iron? Then Garrett's blade will carve its own toll!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if _has_any(msg, peaceful_words) and random.random() < 0.45:
            return NpcDecision(
                speech=f"Hah! Smooth tongue you've got there, {p}. I'll let you pass this once — bring iron next time!",
                emotion="amused",
                tool="stand_down",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Quit stalling, {p}! Type `!pay garrett` for 3 iron ingots and walk free — or draw steel!",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "riven":
        if _has_any(msg, hostile_words) or len(msg) > 2:
            return NpcDecision(
                speech=f"Talk is for tavern drunks, {p}. Draw your blade — Riven Nightstalker leaves no witnesses!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Step out of my woods, {p}, before my steel drinks crimson.",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "vexia":
        if _has_any(msg, hostile_words) or len(msg) > 2:
            return NpcDecision(
                speech=f"Bold little prey, aren't you, {p}? Let's see how gracefully you dance around my arrows!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Don't blink, {p} — you're standing squarely at the tip of my bow.",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "kaelen":
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"Thou speakest with courtesy, {p}. I honor thy wish to pass — I shall wander until a challenger steps forth.",
                emotion="solemn",
                tool="stand_down",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        if _has_any(msg, hostile_words + ("yes", "accept", "ok", "ready", "đồng ý", "lên")):
            return NpcDecision(
                speech=f"Well met, brave {p}! By the ancient code of Valoria, raise thy steel and face Sir Kaelen!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Make thy choice, {p}: accept an honorable duel with Sir Kaelen, or yield the road in peace?",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Rowan the Ranger (friendly)
    if _has_any(msg, ("farewell", "bye", "goodbye", "tạm biệt")):
        return NpcDecision(
            speech=f"Safe trails to you, {p}! May your hearths burn bright through the night!",
            emotion="friendly",
            tool="stand_down",
            args={},
            reputation_delta=1,
            memory_note="",
        )
    return NpcDecision(
        speech=random.choice([
            f"Good seeing a friendly face out here, {p}! Keep your torches lit — Riven and Vexia prowl the timberline after dusk.",
            f"Fine weather for scouting, {p}! If you bring down any brigands, report to Orin Ironforge (`!bounty`) for a pouch of Emeralds.",
            f"Your settlement's shaping up nicely, {p}. Stay sharp out in the wilds!",
        ]),
        emotion="friendly",
        tool="none",
        args={},
        reputation_delta=1,
        memory_note="",
    )


# =============================================================================
# 3. SPECIAL ROLE NPCs Deterministic Scripts (Western High Fantasy English)
# =============================================================================
def _role_fallback(ctx: FallbackContext, msg: str) -> NpcDecision:
    npc = ctx.npc_id
    p = ctx.player

    if npc == "barnaby":
        if _has_any(msg, ("scam", "rip off", "stupid", "thief", "shut up", "ngu", "cút", "lừa đảo")):
            return NpcDecision(
                speech=f"Watch that tongue, {p}! Insulting Barnaby's fine wares is a swift way to pay full price!",
                emotion="warning",
                tool="none",
                args={},
                reputation_delta=-2,
                memory_note="",
            )
        if _has_any(msg, ("discount", "haggle", "bargain", "vip", "deal", "cheaper", "friend", "handsome", "giảm giá", "mặc cả", "ưu đãi", "bạn hiền")):
            if ctx.vip_unlocked:
                return NpcDecision(
                    speech=f"My secret VIP chest is already open for you, {p}! Right-click me or type `!trades barnaby` to browse!",
                    emotion="amused",
                    tool="none",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )
            if ctx.reputation >= 5 or _has_any(msg, ("friend", "please", "handsome", "kind", "bạn hiền", "khách quen", "đẹp trai")):
                return NpcDecision(
                    speech=f"Haha, you've a silver tongue, {p}! Very well — Barnaby unlocks his secret VIP stock (3-Emerald Name Tags, Heart of the Sea & Sniffer Eggs) for you!",
                    emotion="amused",
                    tool="unlock_vip_discount",
                    args={},
                    reputation_delta=2,
                    memory_note=f"Unlocked VIP stock for {p} after clever haggling.",
                )
            return NpcDecision(
                speech=f"Steady now, {p}! My prices are fair as sunlight — earn a bit more Valoria Reputation (>=5) or flatter me better for VIP deals!",
                emotion="amused",
                tool="none",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            speech=random.choice([
                f"Welcome, {p}! Saddles, Name Tags, Slimeballs, Nautilus Shells — right-click me or type `!trades barnaby`!",
                f"Finest curiosities across the seven seas, {p}! Try haggling with Barnaby if you're after my secret VIP stock!",
            ]),
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "orin":
        if ctx.unclaimed_bounties > 0:
            return NpcDecision(
                speech=f"Hah! Fine steelwork, {p}! Word reached my forge that you felled {ctx.unclaimed_bounties} brigand(s) — take your bounty in gleaming Emeralds!",
                emotion="friendly",
                tool="claim_bounty",
                args={},
                reputation_delta=2,
                memory_note="",
            )
        return NpcDecision(
            speech=random.choice([
                f"Hmph, {p}! Need an Anvil, rare Armor Trims, or forged iron (`!trades orin`)? Bring down Riven or Sir Kaelen and I'll pay bounty coin!",
                f"Don't wander into twilight with a dull blade, {p}. Right-click me or type `!trades orin` to inspect the forge.",
            ]),
            emotion="neutral",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "lyra":
        recent = ctx.recent_events or []
        recent_death = next(
            (e["summary"] for e in recent if e.get("event_type") == "player_death" and (e.get("actor") or "").lower() == p.lower()),
            None,
        )
        if recent_death:
            return NpcDecision(
                speech=f"The stars told of thy recent misfortune, {p} ({recent_death[:75]}). Visit my apothecary (`!trades lyra`) for Golden Carrots and brewing reagents.",
                emotion="friendly",
                tool="none",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            speech=random.choice([
                f"The constellations shine kindly upon thee, {p}. Right-click me or type `!trades lyra` for XP bottles, Nether Wart, Blaze Powder, and Golden Carrots.",
                f"Every vial holds a spark of Valoria's magic, {p}. Prepare thy draughts well before descending into the Nether.",
            ]),
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Aldric the Chronicler — reads REAL SQLite events & death leaderboard!
    if _has_any(msg, ("death", "died", "kill", "leaderboard", "most", "chết", "tử nạn", "bảng")):
        board = ctx.death_leaderboard or []
        if not board:
            return NpcDecision(
                speech="My mortality ledger remains spotless — not a single hero has fallen in Valoria yet! Most admirable!",
                emotion="amused",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        summary = ", ".join(f"{name} ({cnt}x)" for name, cnt in board[:4])
        return NpcDecision(
            speech=f"According to the Royal Chronicle of Valoria, the fallen tally stands thus: {summary}. May their future blades strike truer!",
            emotion="amused",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    recent = ctx.recent_events or []
    if recent:
        highlights = " | ".join(e["summary"] for e in recent[:2])
        return NpcDecision(
            speech=f"The freshest ink in Valoria's Chronicle reads: {highlights[:210]}",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    return NpcDecision(
        speech=f"Greetings, {p}! Valoria's Chronicle awaits great deeds. Ask me of fallen heroes, recent tales, or browse my maps and Shulker Shells (`!trades aldric`).",
        emotion="solemn",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )
