# mc1.nguyenngocminh.dev — Valoria Living World AI NPC Server (Fabric 26.4.1 • Vanilla NPCs + Optional Air Support Companion)

Server **Minecraft Java Edition `26.4.1` (Fabric, Java 25)** theo triết lý **Vanilla+ Living World**: người chơi dùng **client Vanilla 100% thuần (không cần cài bất kỳ mod nào phía client)** vẫn trải nghiệm trọn vẹn hệ thống **36 AI NPC sống động như người chơi thật**, tự học chiến thuật PvP 26.4.1, Thiên Sứ dẫn đường, Thợ Xây Hội Hoàng Gia đọc `.nbt`, bảo vệ AFK/Sanctuary Bell và triển khai Zero-Disconnect CI/CD qua **Dokploy**.

> **Tài liệu kỹ thuật chi tiết & điểm vào cho Developer / QA / Code Review:**
> Xem trọn bộ 8 tài liệu chuẩn tại **[docs/living-world-npc/README.md](docs/living-world-npc/README.md)** (kiến trúc Java↔Python, hợp đồng RCON/Event Bus, 9Router LLM + SQLite FTS5 Memory, PvP 26.4.1 + Harness v4.6, danh mục 36 NPC, kế hoạch & báo cáo Game QA).

---

## 1. Kiến trúc tổng thể (Production `v4.3.0`)

```text
Vanilla MC 26.4.1 Client (Zero Client Mods)
   │
   └─► Cloudflare DNS SRV (_minecraft._tcp.mc1.nguyenngocminh.dev -> port ẩn 35421/tcp)
          └─► Velocity Edge Proxy 4.4.1 + Mc1ReconnectPlugin (Up 24/7)
                 ├──► [Khi mc đang restart] PicoLimbo (Rust, <10 MB RAM — không văng client!)
                 └──► [Chơi bình thường] Fabric 26.4.1 Backend (mc-net nội bộ)
                        ├─ Carpet Fake Players + Server-side Mod `mc1-human-ai 4.3.0` (20 TPS)
                        │    • PvP 26.4.1 (Mace, Spear, Trident, Fire Charge, Multishot Crossbow)
                        │    • 3D Grid A* Pathfinding, Thú cưỡi 20 TPS, Trại tạm tự hoàn nguyên
                        │    • Thợ Xây `Bram` (Flatten, 5 Blueprint + Dynamic `.nbt` xoay 4 hướng, Scaffolding)
                        │    • Celestial God Hover & Guidance of Grace 20 TPS
                        │    • AFK / Auto-Farm Detector & Sanctuary Bell (64 block)
                        ├─ Structured Log Bus (`latest.log` -> `[MC1-HUMAN-AI]`)
                        └── RCON nội bộ (25575, không mở public)
                               ▲
                               ▼
                      `ai-director` Sidecar (Python 3.12 Async)
                        ├─ WorldDirector, Personality & Hidden Grudge, Dynamic Elo & CombatHarness v4.6
                        ├─ SQLite WAL + FTS5 Memory (15 bảng)
                        ├─ 9Router Dual-Combo LLM Router (chat_combo <= 6s / reasoning_combo nền)
                        │    • Primary: `mllm-gateway` (`qwen4-35b-npc`, Prefix Cache)
                        │    • Failover: `9router` container (Claude / GPT / Gemini / Qwen Thinking)
                        └─ 100% Offline Fallback Brain (song ngữ Anh/Việt, phủ đủ 36/36 NPC)
```

---

## 2. Tính năng nổi bật của Hệ thống Living World NPC (`v4.3.0`)

- **41 AI NPC đa dạng (100% server-side, Skin Fantasy + Bong bóng chat 3D trên đầu):**
  - **1 NPC God (`Seraph Aetherion`)**: Bay lơ lửng quanh người chơi, nắm ngữ cảnh thực tế (giờ game, tọa độ người chơi/NPC khác), dẫn đường bằng dải ánh sáng vàng 20 TPS (**Guidance of Grace**), dịch chuyển có trả giá & chống lạm dụng (**Astral Recall / Astral Tether**), Cống nạp (**Divine Offering**), Sắc lệnh (**Celestial Decree**), **Divine Favor** & phép **Second Wind**.
  - **11 Thương nhân & Hội trưởng (`special_roles.yaml`)**: Giao dịch chuẩn kinh tế Vanilla+, mặc cả VIP, mở khóa hàng **Mythic** (`Mending`, `Nether Star`, `Ancient Debris`...) theo danh vọng cao, săn thưởng Bounty, nhận Quest, giải nguyền (`Eldrin`), thuê đồng minh (`Captain Thorne`), thuê Thợ Xây (`Master Cedric`), mua **Sanctuary Bell** (`10 Emeralds`).
  - **29 Roaming / PvP / Biome / Boss / Squad / Đồng minh & Thợ Xây (`roaming_npcs.yaml`)**:
    - Cơ chế spawn công bằng theo **timer độc lập từng NPC** + thưởng chống đói lượt + **5 NPC theo Biome** (Ocean, Desert cưỡi Lạc đà, Tundra cưỡi Chiến mã, Jungle, Swamp).
    - **PvP 26.4.1 & Tự học (`CombatHarness v4.6`)**: Dynamic Elo mục tiêu `45%` (Hard) / `35%` (Hardcore), vòng lặp Keep-or-Mutate offline + suy luận LLM nền, Nemesis có điểm yếu riêng, Chỉ số Hận thù Ẩn (`grudge_score`), phòng thủ chống cheese 3 tầng & Loot Guard (`FULL` / `BASIC_ONLY` / `NONE`).
    - **Thợ Xây Hội Hoàng Gia `Bram`**: Bất tử, thuê từ `Master Cedric` (3 cấp tốc độ + chiết khấu thân mật), giao tiếp **hoàn toàn tự nhiên Anh/Việt** (nhìn thẳng vào Bram hoặc tag `@bram`), dùng Gậy đo đạc chọn vùng, san phẳng, xây 5 mẫu sẵn + **thư viện `.nbt` động** (tương thích Litematica / Structure Block, lưu trực tiếp từ thế giới, xoay 4 hướng), di chuyển công trình, tự leo giàn giáo & đánh quái tự vệ.
- **Bảo hộ AFK, Auto-Farm & Vùng An Toàn Sanctuary Bell (4 lớp):**
  - Tự động phát hiện `AFK` (`>= 3 phút`) & `AUTO_FARM` (`<= 4 block` suốt `>= 4 phút`), chống spawn-camp khi chết lúc AFK (`AFK-Death Guard`, không nâng Nemesis/Elo), **15 phút `Post-Death Grace`**, lệnh `!afk` (10s warm-up, chặn bật gần Bandit/khi đang combat), và **Sanctuary Bell (`minecraft:bell`, bán kính 64 block)** chặn spawn PvP & bảo vệ block căn cứ.

---

## 3. Bản đồ Mã nguồn nhanh

| Khu vực | Đường dẫn | Vai trò |
|---|---|---|
| **Tài liệu chuẩn (8 file)** | [docs/living-world-npc/README.md](docs/living-world-npc/README.md) | Kiến trúc, giao thức, LLM/Memory, PvP/AFK, danh mục 36 NPC, QA Plan & QA Report |
| **Java Mod 20 TPS (`mc1-human-ai`)** | [mods-src/mc1-human-ai/](mods-src/mc1-human-ai/) | 12 lớp Java điều khiển thân thể, PvP 26.4.1, A*, Builder `.nbt`, AFK/Bell |
| **Python AI Director** | [ai-director/src/](ai-director/src/) | 13 module: orchestration, LLM dual-combo, SQLite FTS5, Harness, Guardrails, Fallback |
| **36 NPC Personas** | [ai-director/personas/](ai-director/personas/) | `god_aetherion.yaml`, `roaming_npcs.yaml`, `special_roles.yaml` |
| **Velocity Auto-Reconnect** | [mods-src/mc1-velocity-reconnect/](mods-src/mc1-velocity-reconnect/) | Plugin giữ người chơi ở PicoLimbo khi `mc` cập nhật/restart |
| **Thư viện Blueprint `.nbt`** | [blueprints/README.md](blueprints/README.md) | Thư mục nạp sẵn `.nbt` read-only cho Thợ xây `Bram` |
| **Build & Hạ tầng** | [docker-compose.yml](docker-compose.yml), [scripts/build-human-ai-mod.sh](scripts/build-human-ai-mod.sh) | Stack Docker Compose (Limbo, Proxy, Fabric, Backup, AI Director, 9Router) |

---

## 4. Lệnh & Tương tác nhanh trong game

- **MoonGrumKnight — `!airsupport [status|cancel]`:** trực thăng cửa mở bay quanh vị trí gốc; giữ chuột trái để quay nòng rồi bắn, nhả để dừng. **Riêng tính năng này cần Fabric client companion 1.0.0 + resource pack mới**; NPC và người chơi khác vẫn dùng vanilla. [Cài đặt, giới hạn & kiểm thử](docs/living-world-npc/air-support.md).

- **OP — `!spawntoggle [on|off|status]`:** ON xóa NPC/thương nhân của dự án và chặn spawn; OFF chỉ cho spawn mới, không khôi phục NPC đã xóa. Không tham số = đảo trạng thái; `status` chỉ đọc, mọi người dùng được. [Chi tiết & hoàn tiền](docs/living-world-npc/spawn-toggle.md).

- **Trò chuyện tự nhiên (không cần gõ lệnh):** Nhìn thẳng vào NPC ở gần hoặc nhắc `@tên_npc` (`@god`, `@cedric`, `@bram`, `@riven`...).
- **Lệnh tiện ích:** `!afk` / `!afk off` (bảo hộ treo máy/farm) • `!safe` (kiểm tra Sanctuary Bell & bảo hộ) • `!rep` (Danh vọng) • `!bond` (Thân mật NPC) • `!era` (Thời đại & Nemesis) • `!trial` (Ascension Trial) • `!npc help` (Hướng dẫn).

---

## 5. Triển khai & Build

Xem hướng dẫn dựng lại hoàn chỉnh từ con số 0 tại **[docs/living-world-npc/deployment-and-reproduction.md](docs/living-world-npc/deployment-and-reproduction.md)**.

```bash
# Biên dịch Java server mod `mc1-human-ai` (Zero-Gradle, dùng Docker JDK 25)
./scripts/build-human-ai-mod.sh

# Kiểm tra cú pháp Python AI Director
python3 -m py_compile ai-director/src/*.py
```
