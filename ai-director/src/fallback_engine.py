"""Deterministic Rule-Based Fallback Engine for MC1 Living World NPCs.

Ensures ALL 10 Western High Fantasy NPCs remain interactive, responsive, and
mechanically functional (God blessings/weather/locate, Bandit escalation/parley,
Barnaby VIP bargaining, Orin bounty payouts, Aldric real SQLite chronicle)
even when mllm-gateway / qwen4-35B-A3B is offline, overloaded, or crashing.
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
    """Produce an in-character Vietnamese High Fantasy response + gameplay action without LLM."""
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
# 1. NPC GOD: Seraph Aetherion Deterministic Script
# =============================================================================
def _god_fallback(player: str, msg: str) -> NpcDecision:
    # Dismiss
    if _has_any(msg, ("tạm biệt", "lui đi", "biến đi", "bye", "cảm ơn thần", "cảm ơn aetherion", "thôi nhé")):
        return NpcDecision(
            speech=random.choice([
                f"Chúc ánh sao dẫn lối cho bước chân ngươi, {player}. Hãy gọi khi Valoria cần ta.",
                f"Ta sẽ trở về tầng mây cổ xưa. Bảo trọng nhé, nhà thám hiểm {player}.",
            ]),
            emotion="solemn",
            tool="dismiss",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Forbidden overpowered items -> graceful in-character refusal
    if _has_any(msg, ("kim cương", "diamond", "netherite", "elytra", "totem", "beacon", "mending", "spawner", "creative", "/op", "lên op")):
        return NpcDecision(
            speech=random.choice([
                f"Định luật cổ xưa của Valoria cấm ta ban báu vật hay quyền năng phá vỡ cân bằng, {player}. Hãy tự rèn vinh quang bằng đôi tay ngươi!",
                f"Những bảo vật ấy phải được đoạt lấy qua thử thách thực sự, {player}. Ta chỉ có thể trợ giúp nhu yếu phẩm và ánh sáng dẫn đường.",
            ]),
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Weather clear
    if _has_any(msg, ("mưa", "bão", "tạnh", "quang mây", "weather", "rain", "sấm")):
        return NpcDecision(
            speech=f"Ta nghe thấy lời khẩn cầu của ngươi, {player}. Hãy để mây đen tan biến khỏi bầu trời Valoria!",
            emotion="solemn",
            tool="set_weather_clear",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Time day
    if _has_any(msg, ("trời tối", "trời sáng", "bình minh", "ban ngày", "time day", "set day", "đêm tối")):
        return NpcDecision(
            speech=f"Màn đêm sẽ nhường chỗ cho bình minh rực rỡ. Hãy tiếp tục công trình của ngươi đi, {player}!",
            emotion="solemn",
            tool="set_time_day",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Heal & feed
    if _has_any(msg, ("hồi máu", "ít máu", "sắp chết", "đói quá", "hồi phục", "heal", "cứu mạng")):
        return NpcDecision(
            speech=f"Ánh sáng chữa lành sẽ nâng đỡ ngươi lúc nguy nan, {player}. Hãy thận trọng hơn trong chuyến đi!",
            emotion="friendly",
            tool="heal_and_feed",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Clear nearby monsters
    if _has_any(msg, ("quái vây", "nhiều quái", "xua quái", "creeper", "zombie", "bị quái", "dọn quái")):
        return NpcDecision(
            speech=f"Kết giới thánh quang khai mở! Lũ sinh vật bóng tối quanh {player} hãy tan biến!",
            emotion="solemn",
            tool="clear_hostile_nearby",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Minor buffs
    buff_map = [
        (("nhìn đêm", "night vision", "tối quá", "hang tối"), "night_vision", "Tầm nhìn bóng đêm"),
        (("kháng lửa", "dung nham", "lava", "cháy", "fire"), "fire_resistance", "Kháng Hỏa"),
        (("thở nước", "lặn", "biển", "water breathing"), "water_breathing", "Hơi Thở Đại Dương"),
        (("chạy nhanh", "tốc độ", "speed"), "speed", "Phong Tốc"),
        (("rơi chậm", "slow falling", "nhảy cao"), "slow_falling", "Lông Vũ Nhẹ"),
    ]
    for keys, eff, label in buff_map:
        if _has_any(msg, keys):
            return NpcDecision(
                speech=f"Ta ban cho ngươi bùa {label} trong chốc lát, {player}. Hãy tận dụng thật khéo!",
                emotion="friendly",
                tool="buff_minor",
                args={"effect": eff, "duration": 120},
                reputation_delta=0,
                memory_note="",
            )

    # Basic whitelisted item blessings
    item_map = [
        (("bánh mì", "đồ ăn", "thức ăn", "bread", "food"), "bread", 8, "bánh mì"),
        (("thịt", "beef", "bò"), "cooked_beef", 6, "thịt nướng"),
        (("đuốc", "torch", "thắp sáng"), "torch", 16, "đuốc"),
        (("gỗ", "wood", "oak"), "oak_log", 16, "gỗ sồi"),
        (("la bàn", "compass", "lạc đường"), "compass", 1, "la bàn"),
        (("thuyền", "boat"), "oak_boat", 1, "thuyền gỗ"),
        (("xô nước", "water bucket"), "water_bucket", 1, "xô nước"),
        (("ống nhòm", "spyglass"), "spyglass", 1, "ống nhòm"),
        (("lửa trại", "campfire"), "campfire", 1, "lửa trại"),
    ]
    for keys, item, count, label in item_map:
        if _has_any(msg, keys):
            return NpcDecision(
                speech=f"Ân điển nhỏ bé gửi tới {player}: hãy nhận lấy chút {label} cho hành trình dài phía trước.",
                emotion="friendly",
                tool="grant_blessing",
                args={"item": item, "count": count},
                reputation_delta=0,
                memory_note="",
            )

    # Locate hints (no teleport!)
    locate_map = [
        (("làng", "village"), "structure", "village_plains"),
        (("anh đào", "cherry"), "biome", "cherry_grove"),
        (("rừng rậm", "jungle"), "biome", "jungle"),
        (("sa mạc", "desert"), "biome", "desert"),
        (("nấm", "mushroom"), "biome", "mushroom_fields"),
        (("ancient", "thành cổ", "deep dark"), "structure", "ancient_city"),
        (("trial", "thử thách"), "structure", "trial_chambers"),
        (("pháo đài", "fortress"), "structure", "fortress"),
        (("đền biển", "monument"), "structure", "monument"),
    ]
    for keys, kind, target in locate_map:
        if _has_any(msg, keys):
            return NpcDecision(
                speech=f"Ta mở thiên nhãn soi chiếu phương hướng cho ngươi, {player}...",
                emotion="solemn",
                tool="locate_hint",
                args={"kind": kind, "target": target},
                reputation_delta=0,
                memory_note="",
            )

    # Server QoL mod help knowledge base
    if _has_any(msg, ("litematica", "blueprint", "bản vẽ")):
        return NpcDecision(
            speech="Với Litematica, nhấn phím M mở menu, dùng gậy gỗ (Stick) để chọn vùng hoặc nạp bản vẽ .litematic. MiniHUD (H+C) sẽ hỗ trợ dựng khung tròn chuẩn xác!",
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(msg, ("tom", "kho", "storage", "rương")):
        return NpcDecision(
            speech="Để lập kho trung tâm bằng Tom's Simple Storage, hãy đặt Inventory Connector chạm vào dàn rương rồi gắn Crafting Terminal lên nó để tìm & craft mọi món!",
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    if _has_any(msg, ("giúp được gì", "làm được gì", "quyền hạn", "help")):
        return NpcDecision(
            speech="Ta có thể làm tạnh mưa, gọi bình minh, hồi máu, ban bùa nhẹ, soi hướng biome/làng, xua quái gần nhà, ban đồ cơ bản (đuốc/bánh mì/la bàn) và giải đáp về mod!",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    return NpcDecision(
        speech=random.choice([
            f"Ta đang lắng nghe ngươi đây, {player}. Ngươi cần lời khuyên sinh tồn, làm quang bầu trời, hay soi hướng khám phá vùng đất mới?",
            f"Ánh sáng Valoria chào đón {player}. Hãy nói rõ điều ngươi mong cầu — trong khuôn khổ luật cân bằng, ta sẽ trợ giúp.",
            f"Thế giới quanh ngươi luôn ẩn chứa thử thách lẫn lũ cướp đường, {player}. Hỏi ta bất cứ điều gì về sinh tồn hay các báu vật QoL nhé!",
        ]),
        emotion="solemn",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )


# =============================================================================
# 2. ROAMING NPCs Deterministic Scripts (Warning -> Escalation / Parley)
# =============================================================================
def _roaming_fallback(ctx: FallbackContext, msg: str) -> NpcDecision:
    npc = ctx.npc_id
    p = ctx.player

    hostile_words = ("không", "cút", "đánh", "chiến", "solo", "mơ đi", "biến", "ngu", "láo", "chết", "rút kiếm", "chơi luôn", "chấp")
    peaceful_words = ("tha", "xin lỗi", "bạn hiền", "hòa bình", "lui", "đừng đánh", "tôn trọng", "tạm biệt", "bye")

    if npc == "garrett":
        if _has_any(msg, hostile_words):
            return NpcDecision(
                speech=f"Mạnh miệng lắm {p}! Không chịu nộp sắt thì nếm lưỡi dao của Garrett ta đi!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        if _has_any(msg, peaceful_words) and random.random() < 0.45:
            return NpcDecision(
                speech=f"Hừm, coi như {p} biết điều đấy! Hôm nay ta tạm tha, lần sau gặp lại nhớ mang sắt nhé!",
                emotion="amused",
                tool="stand_down",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Nói nhiều làm gì {p}, gõ `!pay garrett` nộp 3 thỏi sắt đi rồi đường ai nấy đi, không thì ta rút dao đấy!",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "riven":
        if _has_any(msg, hostile_words) or len(msg) > 2:
            return NpcDecision(
                speech=f"Kẻ yếu mới thích nói lý lẽ, {p}. Rút kiếm ra — Riven Nightstalker không tha cho ai bước vào lãnh địa này!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Lùi lại khỏi khu rừng này đi {p}, trước khi kiếm của ta nhuốm đỏ.",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "vexia":
        if _has_any(msg, hostile_words) or len(msg) > 2:
            return NpcDecision(
                speech=f"Haha, {p} to gan thật! Thử xem ngươi né được bao nhiêu mũi tên từ bóng đêm của Vexia nhé!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Đứng yên đó nào {p}, ngươi đang ở ngay giữa tâm ngắm cung của ta đấy!",
            emotion="warning",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    if npc == "kaelen":
        if _has_any(msg, peaceful_words):
            return NpcDecision(
                speech=f"Ngươi biết giữ lễ nghi của bậc quân tử, {p}. Ta tôn trọng lời xin lui — ta sẽ tiếp tục lang thang cho tới khi gặp đối thủ xứng tầm.",
                emotion="solemn",
                tool="stand_down",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        if _has_any(msg, hostile_words + ("ok", "đồng ý", "lên", "chơi")):
            return NpcDecision(
                speech=f"Rất có khí phách, {p}! Nhân danh danh dự kỵ sĩ cổ xưa, hãy đón lấy lưỡi kiếm của Sir Kaelen!",
                emotion="hostile",
                tool="escalate_combat",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        return NpcDecision(
            speech=f"Hãy chọn đi, {p}: rút kiếm quyết đấu danh dự cùng Sir Kaelen, hay nói lời xin lui bước?",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Rowan the Ranger (friendly)
    if _has_any(msg, ("tạm biệt", "bye", "đi đi")):
        return NpcDecision(
            speech=f"Hẹn gặp lại nhé {p}! Chúc căn cứ của các bạn luôn bình an trước màn đêm!",
            emotion="friendly",
            tool="stand_down",
            args={},
            reputation_delta=1,
            memory_note="",
        )
    return NpcDecision(
        speech=random.choice([
            f"Chào {p}! Ta vừa tuần tra quanh bìa rừng — nhớ thắp đuốc kỹ nhé, lũ Riven và Vexia hay rình lúc chạng vạng lắm.",
            f"Gặp người quen giữa rừng thật vui, {p}! Nếu hạ được bọn cướp đường thì ghé Orin Ironforge (`!bounty`) nhận thưởng Emerald nhé!",
            f"Vùng đất quanh căn cứ các bạn đẹp thật đấy, {p}. Chúc chuyến phiêu lưu hôm nay bội thu!",
        ]),
        emotion="friendly",
        tool="none",
        args={},
        reputation_delta=1,
        memory_note="",
    )


# =============================================================================
# 3. SPECIAL ROLE NPCs Deterministic Scripts (Bargain, Bounty, Alchemy, Lore)
# =============================================================================
def _role_fallback(ctx: FallbackContext, msg: str) -> NpcDecision:
    npc = ctx.npc_id
    p = ctx.player

    if npc == "barnaby":
        if _has_any(msg, ("ngu", "cút", "lừa đảo", "đắt quá chó mua", "cướp")):
            return NpcDecision(
                speech=f"Ấy chà, {p} ăn nói nặng lời quá! Kiểu này Barnaby không giảm giá nổi đâu nhé!",
                emotion="warning",
                tool="none",
                args={},
                reputation_delta=-2,
                memory_note="",
            )
        if _has_any(msg, ("giảm giá", "mặc cả", "vip", "ưu đãi", "rẻ", "bạn hiền", "khách quen", "đẹp trai")):
            if ctx.vip_unlocked:
                return NpcDecision(
                    speech=f"Gói hàng VIP đã mở sẵn cho khách quý {p} rồi! Click chuột phải vào ta hoặc gõ `!trades barnaby` để chọn món hiếm nhé!",
                    emotion="amused",
                    tool="none",
                    args={},
                    reputation_delta=0,
                    memory_note="",
                )
            if ctx.reputation >= 5 or _has_any(msg, ("bạn hiền", "khách quen", "đẹp trai", "làm ơn", "xin")):
                return NpcDecision(
                    speech=f"Haha, {p} khéo miệng thật đấy! Được rồi, Barnaby mở khóa ngay Gói Hàng VIP (Name Tag 3 Emerald, Heart of the Sea, Trứng Sniffer) cho ngươi!",
                    emotion="amused",
                    tool="unlock_vip_discount",
                    args={},
                    reputation_delta=2,
                    memory_note=f"Đã mở khóa gói VIP cho {p} nhờ mặc cả khéo.",
                )
            return NpcDecision(
                speech=f"Giá này đã mềm lắm rồi {p} ơi! Cứ giao dịch thêm hoặc diệt vài tên cướp tăng Danh vọng (>=5) rồi quay lại mặc cả với ta nhé!",
                emotion="amused",
                tool="none",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            speech=random.choice([
                f"Chào quý khách {p}! Yên ngựa, Name Tag, Slimeball, Nautilus Shell đều có sẵn — click chuột phải vào ta hoặc gõ `!trades barnaby` nhé!",
                f"Hàng hiếm xuyên lục địa đây {p}! Muốn xem kho VIP bí mật thì cứ thử trổ tài mặc cả với Barnaby xem sao!",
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
                speech=f"Khá lắm chiến binh {p}! Ta nghe tin ngươi đã dọn sạch {ctx.unclaimed_bounties} tên cướp đường quanh đây — cầm ngay tiền thưởng từ lò rèn Ironforge!",
                emotion="friendly",
                tool="claim_bounty",
                args={},
                reputation_delta=2,
                memory_note="",
            )
        return NpcDecision(
            speech=random.choice([
                f"Hừm, {p}! Lò rèn Orin có Anvil, Armor Trim hiếm và phôi sắt (`!trades orin`). Hạ được lũ Riven hay Kaelen thì về báo ta lĩnh thưởng Emerald!",
                f"Kiếm cùn thì đừng ra rừng đêm nhé {p}! Xem hàng lò rèn của ta bằng cách click chuột phải hoặc gõ `!trades orin`.",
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
                speech=f"Ánh sao kể rằng {p} vừa gặp nạn ({recent_death[:80]}). Hãy ghé kệ thuốc của Lyra (`!trades lyra`) đổi thêm Cà Rốt Vàng và nguyên liệu giả kim phòng thân nhé!",
                emotion="friendly",
                tool="none",
                args={},
                reputation_delta=1,
                memory_note="",
            )
        return NpcDecision(
            speech=random.choice([
                f"Tinh tú đêm nay thật êm dịu, {p}. Cần bình XP, Nether Wart, Blaze Powder hay Cà Rốt Vàng thì click chuột phải hoặc gõ `!trades lyra` nhé.",
                f"Mỗi lọ thuốc đều mang một giọt ma thuật của Valoria, {p}. Hãy chuẩn bị kỹ trước khi đặt chân xuống Địa Ngục!",
            ]),
            emotion="friendly",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )

    # Aldric the Chronicler — reads REAL SQLite events & death leaderboard!
    if _has_any(msg, ("chết", "tử nạn", "death", "ai chết", "bảng")):
        board = ctx.death_leaderboard or []
        if not board:
            return NpcDecision(
                speech="Sổ biên niên sử của Aldric vẫn còn trắng tinh — chưa có vị anh hùng nào ngã xuống trên Valoria! Thật đáng nể!",
                emotion="amused",
                tool="none",
                args={},
                reputation_delta=0,
                memory_note="",
            )
        summary = ", ".join(f"{name} ({cnt} lần)" for name, cnt in board[:4])
        return NpcDecision(
            speech=f"Theo ghi chép tử nạn trên biên niên sử Valoria: {summary}. Xin chia buồn cùng các vị anh hùng!",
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
            speech=f"Trang mới nhất trong sử ký Valoria ghi lại: {highlights[:210]}",
            emotion="solemn",
            tool="none",
            args={},
            reputation_delta=0,
            memory_note="",
        )
    return NpcDecision(
        speech=f"Chào {p}! Biên niên sử Valoria vừa mở trang đầu tiên. Hỏi ta về lịch sử tử nạn, chiến tích hạ cướp hoặc đổi bản đồ/Vỏ Shulker (`!trades aldric`) nhé!",
        emotion="solemn",
        tool="none",
        args={},
        reputation_delta=0,
        memory_note="",
    )
