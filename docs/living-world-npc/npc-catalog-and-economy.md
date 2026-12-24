# 04. NPC Catalog (30 NPCs), Spawn Rules, Economy & YAML Authoring

Tài liệu này tổng hợp danh mục đầy đủ **30 NPC**, quy tắc xuất hiện, hệ thống phần thưởng/kinh tế và **hướng dẫn mẫu để tạo thêm một NPC mới từ A–Z**.

---

## 1. Danh mục 30 NPC hiện tại (`v3.7.0`)

### 1.1 Thần Hộ Mệnh (1 NPC — `personas/god_aetherion.yaml`)
- **`god_aetherion` (Seraph Aetherion)**: Gọi mọi nơi qua `@god` / `aetherion`. Bay lơ lửng 20 TPS quanh người triệu hồi (`godhover`), tự rời sau `120s` im lặng. Đọc được context live của server (giờ, thời tiết, tọa độ người chơi khác, danh vọng), hướng dẫn và ban phước tiếp tế/quang trời (có cooldown `45m`).

### 1.2 NPC Lang Thang, Cướp, Mini-Boss, Boss & Đội hình (14 NPC — `personas/roaming_npcs.yaml`)

| ID | Tên hiển thị | Tier | Chiều | Phong cách | HP | Thú cưỡi | Trang bị / Kỹ năng đặc trưng | Tỷ lệ rơi trang bị (`FULL`) |
|---|---|---:|---|---|---:|---|---|---|
| `garrett` | Garrett the Cutpurse | T1 | Overworld | `rogue` | 22 | — | Stone Sword, 1 Gapple | Stone Sword `14%`, Leather Chest/Boots `10%` |
| `rowan` | Rowan the Ranger *(Friendly)* | T2 | Overworld | `archer` | 26 | — | Bow + 64 Arrow, tự vệ & cứu player khỏi mob | Bow `10%` *(giết bị trừ nặng Rep)* |
| `riven` | Riven Nightstalker | T2 | Overworld | `swordsman` | 28 | — | Iron Sword + Shield | Iron Sword `14%`, Chest/Axe/Shield `10%` |
| `vexia` | Vexia Duskbow | T3 | Overworld | `archer` | 32 | — | Bow + **Multishot Crossbow** + **Slowness Arrows** | Bow `15%`, Iron Boots/Crossbow `10%` |
| `morrigan` | Morrigan the Hexblade | T3 | Overworld *(Đêm)* | `hexblade` | 34 | — | Iron Sword + **Splash Weakness** + **Cobweb x2** | Iron Sword `15%`, Iron Leggings `11%` |
| `corvus` | Corvus the Stormreaver | T3 | Overworld | `knight` | 38 | — | **Trident (Loyalty II, Impaling III)** + **Fire Charge x3** + Shield | **Trident `8%`** |
| `kaelen` | Sir Kaelen the Fallen | T4 | Overworld | `knight` | 52 | **Skeleton Horse** | Diamond Sword + Shield + **Diamond Spear (Lunge)** | Diamond Sword `18%`, Chest `14%`, Axe/Shield `12%` + Spire Trim `18%` |
| `vanguard` | Valoria Vanguard *(Squad)* | T4 | Overworld | `lancer` | 48 | **Warhorse (Giáp Kim cương)** | **Diamond Spear (Lunge II)** + Axe + Shield | Squad / Trial / Hunter Pair |
| `duskshot` | Duskshot Marksman *(Squad)* | T4 | Overworld | `archer` | 40 | — | **Multishot Crossbow** + **Weakness Arrows** + Bow | Squad / Trial / Crimson Hunt |
| `acolyte` | Acolyte of Dawn *(Squad)* | T4 | Overworld | `cleric` | 42 | — | **6x Splash Strong Healing** + **4x Splash Slowness** | Squad / Trial |
| `malakor` | Malakor the Ashblade | T3 | Nether | `reaver` | 38 | — | Golden Axe (phá khiên), miễn lửa | Iron Sword `14%`, Golden Boots/Iron Axe `12%` |
| `ignis` | Ignis the Cinder Lord | T4 | Nether | `knight` | 56 | **Cinder Charger (Giáp Vàng, miễn lửa)** | Diamond Sword (Fire Aspect II) + **Mace (Breach/Density)** + **6x Wind Charge** + **4x Fire Charge** | Diamond Sword `16%`, Boots `14%`, Legs `12%` + Ancient Debris `12%` |
| `valkyr` | Valkyr the Voidwalker | T4 | The End | `voidwalker` | 50 | — | Diamond Sword + Bow + **4x Pearl** + **4x Chorus** + Anti-Void | Diamond Sword `16%`, Boots `14%`, Helmet `12%` + Shulker Shell `30%` |
| `malrec` | Lord Malrec of the Outer Isles | T5 | The End | `knight` | 68 | — | **Netherite Sword** + **Mace (Breach III/Density II/Wind Burst)** + **8x Wind Charge** + Pearl + Axe + Shield | Diamond Chest `18%`, Sword `15%`, Legs `14%` + Heavy Core `6%` + Netherite Upgrade `18%` |

### 1.3 Đồng Minh Thuê 4 Vai Trò (4 NPC — thuê qua `Captain Thorne`)
Chi phí: **`8 Emeralds`** (`wild_rangers >= 15`) hoặc **`12 Emeralds`**, thời hạn **20 phút**, giới hạn `1/player` & `2/server`, khẩu lệnh `@tên follow` / `guard` / `come here`:
- **`sera` (Tanker)**: Diamond Sword + Shield + 3 Gapple + Water Bucket (`40 HP`).
- **`finn` (Archer)**: Bow + 64 Arrow + Iron Sword + 2 Gapple (`34 HP`).
- **`elara` (Healer & Buffer Cleric)**: **6x Splash Strong Healing** (ném khi chủ `< 62% HP`, CD `12s`) + **4x Splash Swiftness** (buff khi giao tranh, CD `25s`) + Mace + Shield (`36 HP`).
- **`garrick` (Mounted Lancer)**: Cưỡi **Garrick's Destrier** (giáp Sắt) + **Diamond Spear (Lunge II)** + **Trident (Loyalty)** + Shield (`44 HP`).

### 1.4 Thương Nhân, Nghề Nghiệp & Sứ Giả (11 NPC — `personas/special_roles.yaml`)
Mở khóa hàng **Mythic** khi đạt **`Rep >= 40`** (tỷ lệ xuất hiện trong ngày **`15%`**, giá cao):

| ID | Tên | Chiều | Dịch vụ nổi bật | Hàng Mythic (`Rep >= 40`, `15%/ngày`) |
|---|---|---|---|---|
| `barnaby` | Barnaby the Peddler | Overworld | Yên ngựa, Name Tag, Slime, VIP Heart of the Sea & Sniffer Egg | **Totem of Undying** (52E) |
| `orin` | Orin Ironforge | Overworld | Trả thưởng Bounty, mở Ascension Trial, Anvil, Trims | **Netherite Upgrade Template** (56E) |
| `lyra` | Lyra Starweaver | Overworld | Bình XP, nguyên liệu pha thuốc | **Ominous Trial Key** (38E) |
| `aldric` | Aldric the Chronicler | Overworld | Kể sử thi server, Bản đồ, Shulker Shell | **Silence Armor Trim** (48E) |
| `cedric` | Master Cedric | Overworld | Vật liệu xây dựng + **Giao Quest vật liệu** | **Nether Star** (64E) |
| `eldrin` | Eldrin the Enchanter | Overworld | Sách phù phép + **Giải Curse (8E)** | **Mending Tome** (48E) |
| `thorne` | Captain Thorne | Overworld | **Cho thuê 4 Đồng minh** (`Sera`, `Finn`, `Elara`, `Garrick`) | **Heavy Core** (64E) |
| `freya` | Freya the Harvestkeeper | Overworld | Nông sản, Golden Carrots + **Giao Quest nông sản** | **Enchanted Golden Apple** (46E) |
| `valen` | Archon Valen | Overworld | Sứ giả tự ghé thăm mời mở **Ascension Trial** | *(Tiếp tế chiến đấu Trial)* |
| `vesper` | Vesper the Ember Broker | Nether | Chợ đen giao dịch bằng **Gold Ingot**, VIP Wither Skull | **2x Ancient Debris** (48 Gold) |
| `xylar` | Xylar the Riftwright | The End | Pháo hoa Elytra, Dragon Breath, Shulker Shell | **Void-Forged Elytra** (64E) |

---

## 2. Cơ Chế Xuất Hiện & Sự Kiện Thế Giới

- **Giới hạn đồng thời**: Tối đa `2` Roaming + `2` Special + `1` God + `2` Companion (mọi slot ảo đều không chặn việc ngủ qua đêm).
- **Khoảng thời gian**: Roaming mặc định `20 phút` (rút xuống `8–9 phút` nếu `grudge >= 65`, giãn tới `~29 phút` nếu thân thiện); Special thăm lần đầu sau `2.5 phút`, sau đó mỗi `18 phút`, ở lại `20 phút`.
- **An toàn địa hình**: Chỉ spawn trên **mặt đất thoáng** (bỏ qua hang `Y < 52`, ngọn cây, nước/lava). Nếu người chơi spawn-proof toàn bộ nhà → **Base-Edge Scout** xuất hiện ngoài rìa căn cứ (`25–45m`).
- **Lịch trình Ngày/Đêm & Faction Skirmish**:
  - Chuyển pha Bình minh / Hoàng hôn kích hoạt thoại sinh hoạt của Thương nhân & Đồng minh; ban đêm tăng `1.8x` trọng số sát thủ/cướp đêm.
  - Khi NPC chính nghĩa và cướp/Syndicate cùng hiện diện trong `24m` gần người chơi → kích hoạt **Faction Skirmish** (khẩu chiến + `/humanai duel` trực tiếp).
- **3 World Events xoay vòng (~25 phút/lần ngoài trời)**:
  1. **Grand Caravan** *(Ban ngày)*: 2 Thương nhân dựng quầy cạnh nhau có Hiệp sĩ hộ tống.
  2. **Merchant Ambush** *(Ban ngày)*: Cứu Thương nhân khỏi cướp → `+15 Merchant Guild Rep`, `+12 Trust`, mở Special Deal.
  3. **Crimson Hunt** *(Ban đêm)*: Đôi sát thủ Syndicate săn đêm → **Double Bounty** (`2 Diamonds + 8 Emeralds + 20 Valoria Knights Rep`).

---

## 3. Quy tắc Rơi đồ, Nemesis & Ascension Trials

- **3 chế độ Loot (`HumanAiManager.onAllowDeath`)**:
  - `FULL`: Player gây phần lớn sát thương **và** tự tay kết liễu → rơi tối đa `1` món trang bị (độ bền `18–60%`, enchant ngẫu nhiên), đồ hiếm, Nemesis Relic & thưởng sự kiện.
  - `BASIC_ONLY`: Player gây phần lớn sát thương nhưng chết do môi trường/mob/rơi/lava → chỉ rơi đồ tạp cơ bản, **không rơi trang bị/Relic**.
  - `NONE`: Chết không do player → **không rơi gì** và **không trừ danh vọng/thân mật**.
  - **Anti-Farm Cooldown**: Giết lại cùng NPC trong `20 phút` giảm `50%` tỷ lệ rơi trang bị.
- **Nemesis System (Rank 1 → 4+)**: Mỗi lần NPC hạ gục player sẽ thăng Rank, nhận danh hiệu + 1 trong 5 điểm yếu (`fire`, `ranged`, `water`, `crit`, `daylight`). Khi player phục thù (`FULL`), luôn rơi vật lý **Nemesis Trophy phát sáng** + `+6 × Rank` Rep + gói Relic khắc tên theo Rank (từ *Rival's Fang* ở Rank 1 đến *Oathbreaker's Edge* / *Totem* / *12% Heavy Core* ở Rank 4+).
- **Ascension Trials (Tier I → V)**: Đội hình tinh nhuệ nhiều vai trò (Tank + Archer + Cleric), thưởng `+12 × Tier` Rep + gói Vanity/Endgame chuẩn Vanilla (từ Spire Trim + Gapple ở Tier I đến Heavy Core + Silence Trim + Enchanted Gapple + 2 Netherite Scrap + Vũ khí Mythic ở Tier V).

---

## 4. Ví dụ: Cách thêm 1 NPC mới từ A–Z

Chỉ cần thêm đúng **2 khối cấu hình** (không cần sửa Java trừ khi thêm kỹ năng PvP mới):

### Bước 1: Khai báo trong `ai-director/personas/roaming_npcs.yaml`
```yaml
- id: kaelith
  mc_name: Kaelith
  skin_source: FrostKnight
  combat_style: lancer
  dimension: minecraft:overworld
  display_name: Kaelith the Frostlancer
  title: Glacial Vanguard (Tier 3 • Tundra)
  chat_color: aqua
  icon: "❄"
  tier: 3
  spawn_weight: 18
  preferred_time: any
  is_bandit: true
  initial_stance: warning
  max_health: 36
  player_move_speed: 0.11
  player_attack_damage: 2.2
  knockback_resistance: 0.35
  bonus_armor: 2.5
  triggers: ["@kaelith", "kaelith"]
  equipment:
    head: minecraft:iron_helmet[minecraft:enchantments={"minecraft:protection":2}]
    chest: minecraft:diamond_chestplate[minecraft:enchantments={"minecraft:protection":2}]
    legs: minecraft:iron_leggings[minecraft:enchantments={"minecraft:protection":2}]
    feet: minecraft:iron_boots[minecraft:enchantments={"minecraft:frost_walker":2}]
    mainhand: minecraft:diamond_spear[minecraft:enchantments={"minecraft:lunge":1,"minecraft:sharpness":2}]
    offhand: minecraft:shield
  hotbar:
    hotbar.2: minecraft:golden_apple 2
    hotbar.7: minecraft:milk_bucket 1
  mount:
    entity: minecraft:horse
    variant: 0
    armor: minecraft:iron_horse_armor
    name: "Glacier Steed"
  gear_drops:
    - item: minecraft:diamond_spear
      chance: 0.12
      min_durability_pct: 0.25
      max_durability_pct: 0.50
      max_enchants: 2
      enchant_pool:
        - { id: minecraft:lunge, min_level: 1, max_level: 2, chance: 0.75 }
        - { id: minecraft:unbreaking, min_level: 1, max_level: 2, chance: 0.60 }
  misc_drops:
    - { item: minecraft:emerald, min_count: 2, max_count: 4, chance: 0.70 }
  encounter_line: "Halt, traveler. The frost claims tolls from all who cross this road."
  death_line: "The ice cracks... well fought, wanderer."
  fallback_speech: "Raise thy spear or pay thy tribute in coin."
  system_prompt: |
    You are Kaelith the Frostlancer, a disciplined cold-hearted mounted duelist (Tier 3).
    - Speak concise High Fantasy English (1 punchy sentence, <= 130 chars). Understand English & Vietnamese.
    - Never mention game commands. Allowed tools: none, pay_toll, escalate_combat, stand_down.
    RETURN STRICTLY JSON:
    {"speech":"...","emotion":"warning|hostile|solemn","action":{"tool":"none","args":{}},"reputation_delta":0,"memory_note":"..."}
```

### Bước 2: Thêm hồ sơ tính cách trong `ai-director/src/personality.py`
```python
"kaelith": PersonalityProfile(
    npc_id="kaelith", archetype="Disciplined Glacial Duelist", temperament="stoic",
    warmth=0.25, trust_gain_mult=1.0, grudge_mult=1.4, rep_influence=1.1,
    greed=0.30, volatility=0.45, courage=0.88, primary_faction="shadow_syndicate",
    likes=("fair duel", "courage", "cold"), dislikes=("cowardice", "fire", "traps"),
    speech_quirk="Crisp, frosty, terse knightly English.",
),
```
Sau đó restart `ai-director` (không cần restart `mc-1`!) — NPC mới sẽ tự động tham gia hệ thống spawn, trí nhớ, hận thù, thú cưỡi và Harness.
