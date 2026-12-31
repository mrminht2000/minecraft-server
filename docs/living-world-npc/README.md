# Living World NPC System — Technical Reference (`v4.3.0`)

> **Tài liệu nguồn chuẩn (Single Source of Truth)** cho tính năng **Living World NPC** (**36 NPCs**, gồm 1 Thần Hộ Mệnh `Seraph Aetherion`, 11 Thương nhân/Nghề nghiệp, 24 NPC Lang thang/Boss/Biome/Đồng minh & Thợ xây `Bram`) trên server **Minecraft Java Edition `26.4.1` (Fabric, Java 25)** — tương thích **100% client Vanilla** (không yêu cầu cài mod phía client).
>
> **Điểm mới `v4.3.0`**: Ghi SQLite nguyên tử + backup tự động mỗi 6h, event bus không nghẽn chat, `/humanai snapshot` gom vị trí/AFK/Bell trong 1 lệnh RCON, thanh toán `take_item` chống mất/nhân đôi đồ, sổ khối `escrow` + lưu NBT cho Bram `MOVE` (`BRAM_MOVE_ENABLED=false` mặc định) + tùy chọn `MC1_BUILD_OWNERSHIP=false`, bảo vệ Totem & chặn Second Wind với Wither/Dragon/Warden, `/humanai cleanse`, phản xạ PvP tự nhiên hơn và hội thoại song ngữ Anh–Việt tách thông báo hệ thống.
>
> Bộ tài liệu này được xây dựng trực tiếp từ mã nguồn đang chạy thực tế và bản đồ phụ thuộc **CodeGraph** (`32 files • 1,018 nodes • 3,026 edges • 0 circular imports`) để bất kỳ kỹ sư nào cũng có thể hiểu, mở rộng hoặc triển khai lại hoàn chỉnh từ đầu.

---

**Optional air support:** [`!airsupport [status|cancel]`](./air-support.md) requires a small Fabric client companion **only for the authorized gunner**. The NPC system and ordinary server access remain vanilla-compatible. The current offline-profile trust policy is unchanged.

## 1. Mục lục tài liệu

| Tài liệu | Nội dung trọng tâm |
|---|---|
| **[01. Architecture & Protocol](./architecture-and-protocol.md)** | Kiến trúc 2 tầng Java 20 TPS ↔ Python Async, hợp đồng RCON (`/humanai`), Event Bus từ `latest.log`, 3D A* Pathfinding, Camp tạm, God Hover, Zero-Disconnect CI/CD |
| **[02. LLM, Memory & Personality](./llm-memory-and-personality.md)** | 9Router Dual-Combo Routing, Prefix Cache, JSON Schema, Offline Fallback Brain 100%, SQLite WAL + FTS5 DDL (15 bảng), Personality Engine & Hidden PvP Grudge |
| **[03. Combat PvP 26.4.1 & Harness](./combat-pvp-and-harness.md)** | Bộ kỹ năng PvP 26.4.1 (Mace, Spear, Trident, Fire Charge, Multishot Crossbow), Thú cưỡi 20 TPS, Harness v4.6 tự học, Dynamic Elo, Chống Cheese 3 tầng & Bảo hộ AFK/Auto-Farm/Sanctuary Bell 4 lớp |
| **[04. NPC Catalog, Spawn & Economy](./npc-catalog-and-economy.md)** | Đặc tả đủ 36 NPC (gồm 5 NPC theo Biome, Thợ xây `Bram` giao tiếp tự nhiên), cơ chế Spawn độc lập từng NPC chống Nemesis nuốt sóng, Loot Guard `FULL/BASIC_ONLY/NONE`, Nemesis, Trials & Mythic Trade |
| **[05. Deployment, Testing & Maintenance](./deployment-and-reproduction.md)** | Hướng dẫn dựng lại từ con số 0 (Docker Compose, biến môi trường, build Java mod), Live Bot-vs-Bot PvP Arena Test, vận hành CodeGraph |
| **[Configuration](./CONFIG.md)** (English) | Mọi thiết lập của mod và director, cách thêm, bớt, đổi tên NPC bằng YAML |
| **[06. Game QA Test Plan (28 Cases)](./qa-test-plan.md)** | Kế hoạch & kịch bản Game QA đầy đủ cho toàn bộ 36 NPC (PvP Anti-Cheese, Nemesis, Grudge, Biome Spawn, God, Guild Builder, Kinh tế & MSPT) |
| **[07. Live Game QA Execution Report](./qa-test-report.md)** | Kết quả kiểm thử thực tế 19/28 ca live (19/19 PASS) + bộ test tự động `unittest` cho `v4.3.0` |

---

**Spawn suppression:** [`!spawntoggle [on|off|status]`](./spawn-toggle.md) — OP bật ON để xóa NPC hiện có và chặn spawn; OFF chỉ cho spawn mới, không phục hồi quần thể cũ. Gồm persistence, refund và kiểm thử an toàn.

## 2. Tổng quan Kiến trúc Hệ thống

Hệ thống tách biệt triệt để **Thân thể thời gian thực (Body — Java 20 TPS)** khỏi **Bộ não chiến lược & hội thoại (Brain — Python Async + SQLite + LLM)**:

```mermaid
flowchart TB
    CLIENT["Vanilla MC 26.4.1 Client<br/>(Zero Client Mods)"] --> PROXY["Velocity Proxy 4.4.1<br/>+ Mc1ReconnectPlugin"]
    PROXY <-->|"Normal Gameplay"| MC["Fabric Server 26.4.1<br/>Carpet Fake Players + mc1-human-ai 4.3.0"]
    PROXY <-.->|"Zero-Disconnect<br/>during CI/CD"| LIMBO["PicoLimbo<br/>(700 KiB RAM)"]

    subgraph BODY["Body — Java Mod (20 TPS in-process)"]
        MC --> MGR["HumanAiManager<br/>State • Mount • Loot Guard • Events"]
        MGR --> CTRL["HumanAiController<br/>PvP 26.4.1 • Reflexes • Emotes"]
        CTRL --> ASTAR["NpcNavigator (3D A*)"]
        MGR --> CAMP["NpcCampManager<br/>Auto-reverting Wilderness Camps"]
    end

    MC -->|"latest.log<br/>[MC1-HUMAN-AI] events"| WATCH["LogWatcher (Python)"]
    DIR["WorldDirector (Python Async)"] -->|"RCON Commands<br/>/humanai • /player • /tellraw"| MC

    subgraph BRAIN["Brain — ai-director Sidecar"]
        WATCH --> DIR
        DIR <--> MEM["MemoryStore<br/>SQLite WAL + FTS5 (15 tables)"]
        DIR <--> HARN["CombatHarness v4.6<br/>Keep-or-Mutate + Dynamic Elo"]
        DIR <--> PERS["Personality & Hidden Grudge Engine"]
        DIR <--> LLM["LLMBrain<br/>9Router Dual-Combo + Circuit Breaker"]
        LLM -.->|"All LLMs Down"| FB["Offline Fallback Engine (100% playable)"]
    end

    LLM -->|"chat_combo (<= 6s)"| GW["mllm-gateway (qwen4-35b-npc)<br/>Prefix Cache TTFT ~30-250ms"]
    LLM -->|"failover & reasoning_combo"| NR["9Router Container<br/>Claude / GPT / Gemini / Qwen Thinking"]
```

---

## 3. Bản đồ Mã nguồn (Trích xuất trực tiếp từ CodeGraph)

Chạy `codegraph files` & `codegraph cycles` xác nhận toàn bộ codebase **không có circular import**:

```text
minecraft-server/
├── ai-director/                        # Python 3.12 Async Brain Sidecar
│   ├── personas/
│   │   ├── god_aetherion.yaml          # 1 God (Seraph Aetherion)
│   │   ├── roaming_npcs.yaml           # 24 Roaming / PvP / Biome / Boss / Squad / Companions & Guild Builder
│   │   └── special_roles.yaml          # 11 Merchants / Guildmasters (Master Cedric hires Bram) / Trial Herald
│   └── src/
│       ├── main.py                     # Entrypoint, wiring RCON + LogWatcher + Director (14 symbols)
│       ├── config.py                   # Env-driven Settings (10 symbols)
│       ├── world_director.py           # Core orchestration loop, spawning, events, chat (121 symbols)
│       ├── memory_store.py             # SQLite WAL + FTS5, relationships, grudge, quests (71 symbols)
│       ├── llm_brain.py                # 9Router dual-combo client, circuit breakers, schema (42 symbols)
│       ├── combat_harness.py           # Adaptive loadout, Elo, offline optimizer, reflection (34 symbols)
│       ├── rcon_client.py              # Async RCON, tellraw, 3D chat bubbles, actionbar (29 symbols)
│       ├── loot_and_combat.py          # Loot table rolls, Nemesis relics, Ascension rewards (22 symbols)
│       ├── guardrails.py               # Input sanitization, tool whitelist, anti-injection (21 symbols)
│       ├── personality.py              # 30 PersonalityProfiles + compute_grudge_shift (20 symbols)
│       ├── log_watcher.py              # Real-time latest.log tailer + structured event parser (18 symbols)
│       └── fallback_engine.py          # 100% Offline dialogue, trade, quest, banter brain (17 symbols)
├── mods-src/
│   ├── mc1-human-ai/                   # Fabric 26.4.1 Server-side Mod (Java 25, 20 TPS)
│   │   └── .../mc1/humanai/
│   │       ├── HumanAiMod.java         # Fabric entrypoint & event hooks (10 symbols)
│   │       ├── HumanAiManager.java     # Registry, damage ratio guard, mounts, duels (136 symbols)
│   │       ├── HumanAiState.java       # Per-bot 20 TPS state & timers (100 symbols)
│   │       ├── HumanAiController.java  # Combat AI, PvP 26.4.1, reflexes, cleric (88 symbols)
│   │       ├── HumanPathfinder.java    # Cell rules + capability unstuck (3D A* lives in NpcNavigator)
│   │       ├── BuilderJobManager.java  # 20 TPS Guild Master Builder (Flatten, 5 Blueprints, Move, Scaffolding)
│   │       ├── NpcCampManager.java     # Auto-reverting bandit camps / merchant stalls (49 symbols)
│   │       ├── CombatTelemetry.java    # Per-DamageType JSON telemetry emitter (33 symbols)
│   │       ├── HumanAiCommands.java    # /humanai Brigadier command tree (25 symbols)
│   │       ├── CombatStyle.java        # Archetype presets (LANCER, KNIGHT, CLERIC...) (23 symbols)
│   │       └── TacticalPolicy.java     # 12+ parameter policy synced from Harness (21 symbols)
│   └── mc1-velocity-reconnect/         # Velocity 4.4.1 Zero-Disconnect Auto-Reconnect Plugin
│       └── .../Mc1ReconnectPlugin.java # Limbo hold + whitelist/ban guard + 2s reconnect (36 symbols)
├── scripts/
│   ├── build-human-ai-mod.sh           # Zero-Gradle Docker javac compiler against MC 26.4.1 JAR
│   └── build-velocity-plugin.sh        # Docker javac compiler for Velocity plugin
├── limbo/server.toml                   # PicoLimbo config (VELOCITY_SECRET env interpolation)
└── docker-compose.yml                  # Full production stack (mc, proxy, limbo, ai-director, ninerouter)
```

---

## 4. Ba Luồng Nghiệp vụ Cốt lõi

### 4.1 Luồng Hội thoại Tự nhiên (Real-Time Chat Flow)
```mermaid
sequenceDiagram
    actor Player
    participant MC as Fabric MC (latest.log)
    participant WD as WorldDirector
    participant MEM as SQLite FTS5
    participant LLM as LLMBrain (chat_combo)
    participant FB as Offline Fallback

    Player->>MC: Nhìn vào NPC (hoặc gõ "@lyra hello")
    MC->>WD: LogEvent("chat", player, msg)
    WD->>WD: Kiểm tra Focus (góc nhìn / @tag) & Rate-limit
    WD->>MC: Hiển thị bong bóng 3D "..." đang suy nghĩ
    WD->>MEM: Lấy FTS5 memories + Relationship + Grudge + Quests + World Context
    alt Online (timeout <= 6s)
        WD->>LLM: System Prompt cố định (Prefix Cache Hit) + Context + Schema
        LLM-->>WD: JSON {speech, emotion, action, reputation_delta, memory_note}
    else Timeout / Circuit Open / Offline
        WD->>FB: generate_fallback_decision(...)
        FB-->>WD: NpcDecision chuẩn ngữ cảnh & tính cách
    end
    WD->>WD: Guardrails (verify tool/trade/trust cap + Personality modifiers)
    WD->>MC: /tellraw (tag @player) + 3D Chat Bubble + /humanai emote + thực thi tool
    WD->>MEM: Lưu hội thoại, memory_note (FTS5) & cập nhật trust/rep/grudge
```

### 4.2 Luồng Chiến đấu, Tự học & Chống Cheese (Combat & Harness Loop)
```mermaid
sequenceDiagram
    participant MC as HumanAiController (20 TPS)
    participant MGR as HumanAiManager
    participant WD as WorldDirector
    participant H as CombatHarness v4.6
    participant DB as SQLite (npc_tactics / faction_intel)

    MC->>MC: PvP 26.4.1 (Mace, Spear, Trident, Crossbow, Mount, Reflexes)
    MGR->>MGR: Track damageByPlayer & damageByType (melee/arrow/explosion/wolf/inWall...)
    alt NPC bị kẹt/nhốt không đánh trúng ai quá lâu
        MC->>MGR: Emit [MC1-HUMAN-AI] MATCH_REPORT + DISENGAGE
        WD->>MC: Despawn sạch (không rơi đồ farm) + tăng Grudge + học đối sách
    else NPC tử trận
        MGR->>MGR: Tính tỷ lệ sát thương -> Chọn chế độ FULL / BASIC_ONLY / NONE
        MGR->>MGR: Tự xóa thú cưỡi (clearMount, 0 drop) + hoàn nguyên Camp tạm
        MGR->>WD: Emit MATCH_REPORT + KILLED <bot> BY <player> MODE <mode>
        WD->>H: process_match_report(...) [Chạy 100% Offline ngay lập tức]
        H->>DB: Keep-or-Mutate policy, mở khóa vũ khí/đồ khắc chế, cập nhật Elo & faction_intel
        H->>DB: Đưa vào reflection_queue (chờ reasoning_combo rảnh để phân tích sâu)
        WD->>MC: Rơi vật phẩm vật lý phát sáng (theo MODE) + xử lý Nemesis / World Event
    end
```

---

## 5. Chỉ tiêu Hiệu năng Đã đo thực tế trên Server Live

| Chỉ số | Giá trị đo thực tế | Ghi chú |
|---|---|---|
| **Server Tick Time (MSPT)** khi 2–3 Bot PvP cường độ cao (Ngựa + Wind Charge + Mace + Trident + Cleric) | **`6.5 – 9.6 ms`** (`20.0 TPS`, mục tiêu `< 50 ms`) | Đo trực tiếp bằng `/tick query` trong bài test Bot-vs-Bot |
| **Chat Latency (Warm Prefix Cache, `qwen4-35b-npc`)** | **`1.1 – 1.6 giây`** (TTFT `30–250 ms`) | Trần cứng `6s`, quá ngưỡng tự chuyển Offline Brain |
| **PicoLimbo RAM / CPU** | **`~700 KiB RAM` / `0.00% CPU`** | Giữ kết nối player không bị disconnect khi `mc-1` restart |
| **Khả năng chịu lỗi (Resilience)** | **100% vận hành khi mất mọi LLM** | Offline Fallback Engine + Offline Harness Keep-or-Mutate |
