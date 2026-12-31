# 04. NPC Catalog (36 NPCs), Fair Independent Spawn Rules, Biome NPCs, Guild Builder & Economy

Tài liệu này tổng hợp danh mục đầy đủ **36 NPC** (gồm **5 NPC Biome** và **Thợ Xây Hội Hoàng Gia `Bram`**), cơ chế spawn công bằng với **timer độc lập cho từng NPC**, hệ thống phần thưởng/kinh tế và **hướng dẫn mẫu để tạo thêm một NPC mới từ A–Z**.

---

## 1. Danh mục 36 NPC hiện tại (`v4.3.0`)

### 1.1 Thần Hộ Mệnh (1 NPC — `personas/god_aetherion.yaml`, `v4.3.0`)
- **`god_aetherion` (Seraph Aetherion)**: Gọi mọi nơi qua `@god` / `aetherion`. Bay lơ lửng 20 TPS quanh người triệu hồi (`godhover`), tự rời sau `120s` im lặng.
  - **Dẫn đường Guidance of Grace (`guide_trail` / `locate_hint`)**: Sóng hạt ánh sáng vàng rực 20 TPS chạy liên tục `14 giây` tới NPC hoặc công trình/biome. Riêng với **người chơi khác**, chỉ thông báo hướng và khoảng cách làm tròn `100m` (không lộ tọa độ X/Y/Z).
  - **Hệ thống Đức Tin (`Divine Favor: -100..+100`) & Phán Xét**: Cứu thương nhân/Crimson Hunt/Cống nạp tăng Favor; tàn sát NPC hiền lành bị `-15 Favor`. `Favor <= -20` (*Forsaken*) bị khóa ban phước & teleport tới khi chuộc tội; `Favor >= 40` (*Chosen*) giảm `25%` cooldown phước lành; `Favor >= 60` kích hoạt **Second Wind** (cứu chết 1 lần/24h trước quái thường/môi trường, không can thiệp PvP, Totem, hay Wither/Ender Dragon/Warden; trừ `-25 Favor`).
  - **Teleport cân bằng**: `astral_recall` (về Giường/Spawn, `4E`/`8G` trừ sau 3s niệm, CD `45m`, chống combat-log `15s`, phạt Exhaustion) & `astral_tether` (tới người chơi khác có xác nhận `accept` & kiểm tra lại The End ở bước nhận, `2 Pearl + 8E/12G`, CD `60m`, phạt Exhaustion).
  - **Cống nạp (`divine_offering`) & Sự kiện Thiên Giới**: Đổi lễ vật lấy `Favor/Luck`, `Haste II`, `Night Vision + Water Breathing`, `Mend Spark (+35% độ bền)`, `Absolution (Rửa tội + giảm -25 Grudge)`; phát **Celestial Omen** cảnh báo + `Resistance I (45s)` trước `Crimson Hunt` cho người `Favor >= 25` và giao **Celestial Decree** (tối đa 2 lần/người/ngày). Theo **D9**, `Tribute`/`Mend`/`Haste`/`Explore` dùng chung bộ đếm giảm dần mỗi ngày UTC (`Tribute`: `+8/+4/+2/+1`, còn lại: `+4/+2/+1/+1`), còn `Absolution` nâng Favor tối đa tới `15` (đã `>= 15` thì `+0`).
  - **Bình minh & Trời quang (D8)**: Mỗi người `1 lượt/ngày` (dùng chung `set_time_day` + `set_weather_clear`); trần toàn server `4 lượt/ngày/loại`, CD server `30m`. Nếu có người chơi `ACTIVE` khác ở Overworld, God hỏi ý `20s` (gõ `không` / `phản đối` / `no` để phản đối; hủy khi đạt `ceil(N/3)`). Bị hủy không mất lượt ngày nhưng chờ `10m` mới xin lại.
  - **Kinh tế & Chống Farm (`v4.3.0`)**: Giao dịch Mythic/VIP/Special Deal thực hiện qua chat (GUI chỉ có hàng thường, với đúng giá của từng người, xem 1.4), danh vọng từ mua hàng giới hạn `+5/người/ngày`, mỗi NPC trả thưởng tối đa `3 quest/người/ngày` (quest Lyra dùng `12 amethyst_shard`), thưởng Ascension Trial có cooldown `24 giờ/tier/người` (`AI_TRIAL_COOLDOWN_SEC`), lệnh `!npc spawn_*` chỉ dành cho OP. Bram `MOVE` mặc định tắt (`BRAM_MOVE_ENABLED=false`) và cờ quyền sở hữu Bell mặc định tắt (`MC1_BUILD_OWNERSHIP=false`).

### 1.2 NPC Lang Thang, Cướp, Mini-Boss, Boss & Đội hình (14 NPC — `personas/roaming_npcs.yaml`)

| ID | Tên hiển thị | Tier | Chiều | Phong cách | HP | Thú cưỡi | Trang bị / Kỹ năng đặc trưng | Tỷ lệ rơi trang bị (`FULL`) |
|---|---|---:|---|---|---:|---|---|---|
| `garrett` | Garrett the Cutpurse | T1 | Overworld | `rogue` | 22 | — | Stone Sword, 1 Gapple | Stone Sword `14%`, Leather Chest/Boots `10%` |
| `rowan` | Rowan the Ranger *(Friendly)* | T2 | Overworld | `archer` | 26 | — | Bow + 64 Arrow (hết thì tự có thêm), **săn mọi quái trong `28` khối** | Bow `10%` *(giết bị trừ nặng Rep)* |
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

### 1.2B NPC Chuyên Biệt Theo Biome (5 NPC — `personas/roaming_npcs.yaml`)
Chỉ xuất hiện khi người chơi khám phá đúng nhóm Biome tương ứng (đọc live qua `/humanai biome <player>`):

| ID | Tên hiển thị | Biome khớp | Phong cách | HP | Thú cưỡi / Đặc tính | Trang bị chủ lực | Tỷ lệ rơi nổi bật (`FULL`) |
|---|---|---|---|---:|---|---|---|
| `thalassa` | Captain Thalassa the Tidebreaker | `ocean`, `beach`, `river` | `knight` | 38 | **Spawn được trên mặt biển** (`allow_water_spawn`, `Water Breathing`, `Dolphin's Grace`, `Depth Strider III`) | **Trident (Loyalty II, Impaling III)** + Turtle Helmet + Crossbow + Shield | **Trident `8%`**, Turtle Helmet `10%`, **Heart of the Sea `5%`**, Tide Trim `14%`, Nautilus Shell `35%` |
| `zahir` | Zahir the Mirage Blade | `desert`, `badlands` | `lancer` | 38 | **Sirocco** (*Camel* `minecraft:camel`) | **Diamond Spear (Lunge II)** + Flame Bow + 3x Fire Charge + Shield | **Diamond Spear `11%`**, Flame Bow `12%`, **Dune Trim `16%`**, Gold `75%` |
| `bjorn` | Bjorn the Frostborn | `snow`, `frozen`, `ice`, `grove`, `jagged_peaks` | `knight` | 42 | **Rimehoof** (*White Warhorse giáp Sắt*) + `Frost Walker II` (đi trên tuyết bột/nước) | **Diamond Axe (Sharpness III)** phá khiên + Iron Sword + Shield | **Diamond Axe `12%`**, Iron Chest `12%`, **Wayfinder Trim `15%`**, Packed Ice `65%` |
| `kiana` | Kiana the Canopy Stalker | `jungle`, `bamboo` | `archer` | 34 | Cơ động cao (`Feather Falling IV`, Ender Pearl, Cobweb) | **Multishot Crossbow** + **Tipped Poison Arrows** + Punch Bow | **Crossbow `14%`**, Iron Sword `12%`, **Wild Trim `16%`**, Slimeball `55%` |
| `sylas` | Sylas the Bog Alchemist | `swamp`, `mangrove`, `dark_forest` | `hexblade` | 36 | Tự giải độc bằng **Milk Bucket** + `Depth Strider II` | **4x Splash Poison + 4x Splash Slowness** + Iron Sword + Shield | Iron Sword `12%`, Glowstone `70%`, Fermented Spider Eye `55%`, Slimeball `65%` |

### 1.2C NPC có cách đánh riêng (5 NPC, `src/cast_desk.py`)

| ID | Tên | Ở đâu | Nhóm | Cách đánh | Ghi chú |
|---|---|---|---|---|---|
| `pip` | Pip the Runaway Squire | `plains`, `forest`, `meadow`, ban ngày | Dễ | Giơ kiếm 1 giây, nhảy tới chém một nhát, thở dốc 2 giây | Còn 25% máu thì xin thua và đi. Người mới gặp đầu tiên. Chỉ thưởng lần thắng đầu mỗi ngày |
| `rosalind` | Lady Rosalind Vane | Overworld | Vừa | Kiếm và khiên | Mời đấu trước; `no` hoặc im lặng thì đi, `yes` hoặc một nhát chém thì bắt đầu. Không ai chết (`SparManager`). Có tính bậc. Thưởng lần thắng đầu mỗi ngày |
| `talon` | Talon of the High Crags | Vùng núi | Khó | Khuỵu gối 1 giây, nhảy, giáng mace; trượt thì hở 1,5 giây | Đòn giáng có trần: giáp sắt đủ máu vẫn sống. Không rơi mace |
| `brute` + `doc` | Brute, Doc | Overworld | Khó | Brute báo trước nhát rìu; Doc báo trước lọ thuốc hồi máu | Luôn đi cùng nhau, tổng sức bằng một NPC. Một người gục thì người kia đầu hàng |

**Đi cùng nhau** (khoảng 15% số lần, không dành cho Recruit và người vừa thua hai trận): Garrett + Riven, Riven + Vexia, Sylas + Morrigan, Rosalind + Pip (chỉ đấu tập). Mỗi lúc một người đánh gần. Garrett, Vexia và Sylas bỏ chạy khi bạn gục. Kaelen, Zahir, Bjorn luôn đi một mình.

**Thuyền trưởng Thalassa**: rủ người đang ngồi thuyền đua qua năm mốc sáng (`block_display`, không đặt khối), thắng lần đầu mỗi ngày được 6 Emerald, prismarine crystal và nautilus shell. Hỏi cô về `shipwreck`: cô chỉ hướng tới xác tàu gần nhất (30 phút một lần, dùng chung giới hạn tìm kiếm với Kestrel) và chờ ở đó để đấu.

**Skin** của năm NPC này do `scripts/draw-npc-skins.py` vẽ, không lấy của người chơi nào. Chữ ký của Mojang đã xin một lần và lưu trong `pinned_skins.json` như mọi NPC khác.

### 1.3 Đồng Minh Thuê 4 Vai Trò (4 NPC — thuê qua `Captain Thorne`)
Chi phí: **`8 Emeralds`** (`wild_rangers >= 15`) hoặc **`12 Emeralds`**, thời hạn **20 phút**, giới hạn `1/player` & `2/server`, khẩu lệnh `@tên follow` / `guard` / `come here`:
- **`sera` (Tanker)**: Diamond Sword + Shield + 3 Gapple + Water Bucket (`40 HP`).
- **`finn` (Archer)**: Bow + 64 Arrow + Iron Sword + 2 Gapple (`34 HP`).
- **`elara` (Healer & Buffer Cleric)**: **6x Splash Strong Healing** (ném khi chủ `< 62% HP`, CD `12s`) + **4x Splash Swiftness** (buff khi giao tranh, CD `25s`) + Mace + Shield (`36 HP`).
- **`garrick` (Mounted Lancer)**: Cưỡi **Garrick's Destrier** (giáp Sắt) + **Diamond Spear (Lunge II)** + **Trident (Loyalty)** + Shield (`44 HP`).
- **H5 Companion v2 (`AI_COMPANION_V2=false` mặc định):** mở trần **`4` đồng đội đồng thời** (`1/player`), `3` hạng mỗi `20` phút (`recruit=8E`, `veteran=16E`, `elite=32E`; giảm `25%` khi `wild_rangers >= 15` → `6/12/24E`), scale trang bị từ `inspect_player_gear` (trần bậc `5`, `elite` `+1` cấp enchant và nâng trang bị ở lần gia hạn kế). Thuê mới và gia hạn trả trước qua chat (`@tên gia hạn X tiếng/lượt`, không giới hạn số lượt, cả khi tắt cờ) chấp nhận cả **`minecraft:emerald` lẫn `minecraft:emerald_block`** (`1 block = 9E`, thối lại đủ Emerald lẻ, hoàn lại nguyên vẹn nếu thao tác lỗi), **không tự rút tiền túi**, hoàn đủ số dư khi nghỉ việc; chủ offline thì đồng đội logout & tạm dừng đồng hồ (giữ nguyên qua cả khởi động lạnh lẫn soft-reload). Chấm điểm vị trí mỗi `10` tick trong `12m` (Garrick chắn giữa, Finn `10–16m` chỗ cao có LOS, Elara sau lưng chủ xa quái, Sera bọc sườn), chặn bắn cung khi vướng chủ/đồng đội (`0` friendly fire), sát thương đồng đội lên NPC tính đúng 1 lần trong `playerOtherDmg` (không tăng tỷ lệ loot), `0` rơi đồ khi chết.
  - **Rương lương của lính Thorne**: nhìn vào rương và nói `@elara this is your pay chest`, hoặc `/chests elara` rồi bấm `[Choose]`. Một rương trả cho mọi lính của một người, đặt ở đâu cũng được. Gia hạn lấy từ rương này trước, thiếu mới lấy trong túi người ra lệnh.
  - **Hết hạn thì hỏi**: còn `3` phút lính hỏi có ở lại không. `yes` trả thêm một lượt, kể cả khi lính đã về. `@elara always extend` thì tự gia hạn từ rương, không hỏi nữa; `@elara stop extending automatically` để tắt. Không trả lời thì không mất gì.
  - **Chiến thuật**: `avoid` (né mọi trận), `defend` (chỉ đánh kẻ lại gần hoặc đang nhắm chủ, không đuổi xa quá `13` khối), `aggressive` (đánh mọi quái trong tầm nhìn, mặc định), `counter` (chỉ đánh kẻ đã đánh mình). Nói `@sera phòng thủ`, hỏi `@sera chiến thuật hiện tại là gì`, hoặc gõ `/ally` để bấm. Nhớ theo từng cặp chủ và lính, qua cả lần thuê sau.
  - **Elara**: bình thuốc bay theo chủ đang chạy, xuyên qua người khác, chỉ có tác dụng với chủ, lính thuê, bạn chơi chung và thú nuôi của chủ. Chủ ở xa hoặc khuất tường thì Elara chạy lại trước.
  - **Hỏi Thorne**: hỏi về một người thì trả lời riêng người đó (đồ dùng, giá, cấp với bạn, đang rảnh hay không); hỏi chung thì liệt kê cả bốn. Không qua LLM (`src/fighter_desk.py`).
  - **Trang người cho thuê trong catalogue**: `@thorne catalogue`, hoặc `[NPCs for hire]` ở trang đầu sách của Bram: mỗi NPC một trang gồm việc làm, giá, độ thân, đang làm cho ai và thuê qua ai.

### 1.3B Thợ Xây Hội Hoàng Gia (`Bram the Guild Builder` — thuê qua `Master Cedric`)
- **Cách thuê**: Nói chuyện với **`Master Cedric`** (`@cedric hire builder apprentice|journeyman|grandmaster` hoặc `@cedric thuê thợ xây`). Cedric tự đề xuất dịch vụ này trong lời chào & hội thoại.
- **3 Cấp bậc (Scale tốc độ & giá thuê theo số block)** + **Giảm giá thân mật với Cedric (`-10%` ở Trust 10, `-20%` ở Trust/Rep 20, `-30%` ở Trust/Rep 40)**:
  - **Apprentice**: `0.83 block/giây` (`24 tick/op`), `1 Emerald / 40 blocks` (tối thiểu `4E`).
  - **Journeyman**: `1.67 block/giây` (`12 tick/op`), `1 Emerald / 25 blocks` (tối thiểu `8E`).
  - **Grandmaster**: `4.0 block/giây` (`5 tick/op`), `1 Emerald / 14 blocks` (tối thiểu `14E`).
- **Giao tiếp 100% tự nhiên (LLM + Offline Brain + Nhìn vào NPC)**: Không cần nhớ cú pháp lệnh — chỉ cần **nhìn thẳng vào Bram** (hoặc tag `@bram`) và hỏi tự nhiên bằng tiếng Việt hoặc tiếng Anh (*"Có những bản vẽ nào hợp làm nhà đầu game?"*, *"Xây tháp canh hướng đông cần những vật liệu gì?"*, *"Giúp tôi san phẳng khu đất này nhé!"*). Bram nắm ngữ cảnh live (danh sách `.nbt` hiện có, tiến độ, mức giảm giá Cedric) để tư vấn tự nhiên rồi gọi đúng công cụ xây dựng.
- **Báo giá trước, làm sau**: mọi công trình đều được báo phí, vật liệu, thời gian (gồm cả đi lại) và chỉ bắt đầu khi người chơi "đồng ý". `stop`/`dừng lại` là **tạm nghỉ** (`resume` để làm tiếp); `cancel`/`hủy` hoặc cho Bram về giữa chừng phải xác nhận, phần phí chưa xây được hoàn đúng một lần. Còn công trình (kể cả đang nghỉ) thì hợp đồng `v1` không hết hạn.
- **Chỉ nêu vật liệu còn thiếu**: báo giá so danh sách với đúng những chỗ Bram sẽ lấy (túi của chủ và rương trong 12 block quanh điểm bắt đầu; san đất tính cả đá cuội và đất đào được), rồi nói "đủ rồi" hoặc 12 loại thiếu nhiều nhất. Hỏi lại lúc nào cũng được: `what is missing?`, `còn thiếu gì` (trước khi đồng ý: báo giá mới; đang làm hoặc tạm nghỉ: chỉ phần chưa xây). Jar cũ: danh sách đầy đủ như trước.
- **Khung sáng trước khi đồng ý**: cùng báo giá, chỉ người hỏi thấy khung hạt sáng của công trình trong 25 giây (nhà chuyển: ở chỗ mới; cầu: thanh nghiêng nối hai bờ). `show me` / `cho xem khung` để xem lại. Tối đa khoảng 260 hạt mỗi 2 giây dù khung lớn cỡ nào.
- **3 Nghiệp vụ xây dựng thật**:
  1. **San phẳng & Dọn đất (`@bram flatten`)**: Dọn cây/đất/đá trên mặt sàn từ trên xuống; hai góc cùng độ cao thì dọn hết 8 block phía trên (cả tường, cây), báo giá nói rõ và đếm số khối trông như do người xây. Đồ đào được vào thẳng rương hoặc thùng trong `12m` quanh góc 1; chưa có rương hoặc rương đầy thì Bram dừng và báo, không phá thêm. Hố lấp bằng đất (hết đất thì đá cuội) lấy từ chính rương đó. Quặng được chừa lại; nước và dung nham giữ nguyên, không tính tiền. Gọi theo cỡ (`flatten 40x40`) thì mặt đất dưới chân là sàn, tối đa `95×95`. Tối đa `96×72×96`, `80.000` block (file `.nbt` chỉ tính số block).
     - **Xây cầu (`@bram xây cầu gỗ sồi`, `@bram build a stone bridge`)**: đánh dấu hai bờ bằng Wand, Bram báo giá rồi chờ "đồng ý" (20 phút; bờ xuất phát giữ nguyên như báo giá). Không giới hạn chiều dài, giá theo số block. Lối đi rộng 3, có lan can, đuốc mỗi 8 block (thiếu đuốc thì bỏ qua), chạy chéo được, dốc tối đa nửa block mỗi block ngang nên không phải nhảy. Chỉ cần một loại vật liệu (`<gỗ>_planks` hoặc đá), đặt trong rương gần bờ xuất phát, là bờ gần người gọi hơn. Đất đá tự nhiên chắn lối được đào vào rương; gỗ thân cây và khối người chơi đặt thì Bram dừng và báo tọa độ (`BridgePlan`).
  2. **Xây theo Blueprint Động + Xoay 4 hướng (`@bram build <tên> [north|east|south|west]`)**:
     - Gồm **5 mẫu Fantasy cài sẵn** (`watchtower`, `cottage`, `storage_barn`, `bridge`, `wall_segment`) **VÀ không giới hạn file `.nbt` chuẩn Vanilla Structure / Litematica**!
     - **Thêm công trình mới không cần sửa code hay restart**:
       - *Trong game*: Quét `Pos1`–`Pos2` quanh công trình bất kỳ bằng Surveyor's Wand (mất gậy thì xin lại Bram hoặc thợ bất kỳ, mỗi 5 phút một cây khi trong túi không còn) → gõ **`@bram save <tên>`** (lưu thẳng vào `/data/mc1-blueprints/<tên>.nbt`, xóa bằng `@bram delete <tên>`). Lưu ý D5: Chuông Sanctuary Bell **chỉ ngăn xuất hiện NPC PvP** trong bán kính 24 block, **không** dừng trận giao tranh đang diễn ra.
      - *An toàn `MOVE` (Phase F — vẫn giữ `BRAM_MOVE_ENABLED=false` mặc định cho tới khi chạy xong F-1..F-7)*: Sổ `escrow` lưu đầy đủ `BlockState` (slab đôi, nến, tuyết nhiều lớp, hướng cửa/giường), `consumeEscrowState` **chỉ** trừ đúng `BlockState` khớp chính xác (không lấy khối cùng loại khác state), đặt nửa chính trước nửa phụ, giữ chunk nguồn/đích force-loaded trong lúc `MOVE` chạy (`forcedChunks`), và hoàn trả đúng vật phẩm rơi vanilla theo cuốc sắt không enchant (`Block.getDrops`).
- **Chặn kẻ phản bội (Traitor GUI Block) & Hướng dẫn chuộc lỗi**: Người chơi có danh vọng `valoria_guild <= -20` (`is_guild_traitor`) bị đồng bộ tag vanilla `mc1_traitor` (khi đăng nhập, khi khởi động lại `ai-director`, khi đánh thương nhân, và mỗi 60s nếu trạng thái đổi) — đồng thời được **gỡ ngay tức thì** khi trả nhiệm vụ đưa danh vọng lên `>= -19` kèm câu công nhận riêng. `redemption_options(player, npc_id)` trả các đường chuộc lỗi đang khả dụng (nhiệm vụ hiện tại / nhiệm vụ mới của chính NPC đó, hạ cướp `+3 x tier`, nghi thức Absolution của Thần `+20` khi hết cooldown, giải cứu World Event `+15/+20` khi đang có sự kiện) và được **tính lại sau khi tool chạy xong** trước khi gửi dòng hướng dẫn hệ thống EN/VI (tối đa `1 lần / 10 phút / cặp (player, NPC)`). Cả **11 thương nhân** đều có `>= 2` nhiệm vụ chuộc lỗi hợp nghề (`Vesper` dùng đồ Nether, `Xylar` dùng đồ End, còn lại Overworld): thưởng **`0 Emerald`** (kể cả bond bonus), luôn cộng vào **`valoria_guild`** (kể cả Vesper và Thorne), dùng chung giới hạn `3 nhiệm vụ/ngày/NPC` & `2 nhiệm vụ đang giữ`, khóa nguyên tử bằng `_quest_lock`; nhiệm vụ thường đã nhận trước khi danh vọng tụt vẫn trả thưởng như đã hứa.
- **Nhịp Spawn theo Nhóm (Phase G2–G3)**: Thay biến chung toàn server bằng `roaming_spawn_times` (chỉ dành cho **NPC PvP**, chu kỳ gốc `20 phút`), `friendly_roaming_spawn_times` (đồng hồ riêng `40 phút` cho **Rowan / NPC thân thiện** — không tiêu thụ chu kỳ `20 phút` của NPC PvP và không chặn lượt PvP khi người chơi rời vùng Chuông) / `special_spawn_times` lưu theo từng người chơi vào KV `spawn_clocks` (tự dọn sau 24h offline). Nhóm tính theo thành viên có mốc gần nhất, ưu tiên nhóm quá hạn lâu nhất, trong nhóm luôn **ưu tiên thành viên đủ điều kiện** (ở Overworld phải `y >= 52`, chỉ cho cả nhóm nghỉ 5 phút khi không ai đủ điều kiện / đều spawn lỗi), khoảng cách tối thiểu **60s** toàn server giữa 2 lần spawn (riêng cho từng đồng hồ), và quy tắc không sinh 2 Nemesis liên tiếp tính riêng theo nhóm. Khi điểm spawn PvP rơi vào bán kính `64 block` quanh Chuông (`minecraft:bell`), hệ thống thử thêm tối đa **4 lần** lệch về hướng xa Chuông trước khi bỏ lượt và nghỉ `5 phút`. Trần co giãn theo số nhóm (`1 cuộc gặp/nhóm`, Trial/Hunter Pair/World Event tính là `1 cuộc`) với trần cứng `AI_ROAMING_HARD_CAP=6` NPC và `AI_SPECIAL_HARD_CAP=4` thương nhân (`AI_ROAMING_MAX_ACTIVE` / `AI_SPECIAL_MAX_ACTIVE` là mức tối thiểu khi solo); World Event ưu tiên người chơi lâu chưa gặp nhất.
       - *Từ Litematica / Structure Block*: Xuất `.nbt` rồi thả vào thư mục [`blueprints/`](../../blueprints/README.md) (mount `/extras/blueprints`) hoặc `/data/mc1-blueprints/`.
     - Tự động xoay chuẩn 100% hướng cầu thang, slab, cửa, gỗ theo 4 hướng (`north/east/south/west` hoặc `0/90/180/270`) và **bắt buộc người chơi chuẩn bị đủ vật liệu** trong túi đồ hoặc Rương trong bán kính `12m` quanh góc 1. Khối đã đúng chỗ được bỏ qua và không tính tiền, nên xây dở có thể đặt lại; khối cỏ chỉ cần đất; rương, thùng trong bản vẽ không được xây, báo giá có nêu số lượng.
  3. **Di chuyển Công trình (`@bram move here`)**: Tháo dỡ công trình `[Pos1..Pos2]` từ trên xuống và xây lại nguyên vẹn `BlockState` tại vị trí đích. **Giới hạn block entity**: `hasAnyBlockEntityInBox` từ chối toàn bộ vùng nguồn nếu chứa bất kỳ `BlockEntity` nào (`ERR block_entity`, ví dụ rương, thùng, lò, biển báo, banner, phễu...) để chống mất dữ liệu/item bên trong. Lưu ý trên Minecraft `26.4.1`, `BedBlock` (`AbstractBedBlock extends HorizontalDirectionalBlock`) **không** phải block entity nên giường vẫn được phép nằm trong vùng `MOVE`.
- **AI làm việc chuẩn**: Bất tử hoàn toàn (`Invulnerable`), dùng **3D A\*** đi quanh công trình, **tự đặt & leo giàn giáo (`minecraft:scaffolding`)** để xây mái/tháp cao rồi dọn sạch 100% giàn giáo khi xong, tự thoát kẹt và chủ động đánh đuổi quái (`Zombie`/`Creeper` — đẩy Creeper ra xa công trình!).
- **Đào đúng tốc độ vanilla**: mỗi khối dùng dụng cụ nhanh nhất (cuốc, xẻng, rìu, cuốc đất, kéo). Hạng Apprentice dùng đồ sắt, Journeyman sắt Efficiency III, Grandmaster kim cương Efficiency V; đặt khối vẫn theo tốc độ của hạng. Thời gian báo trước tính theo đúng các khối sẽ đào.
- **San đất**: đào 3 lớp trong một lượt đi. Cỏ, hoa, cây con và tuyết tự vỡ theo khối bên dưới nên không tính công, hoa vẫn vào rương. Khối cỏ (`grass_block`) ở mặt nền được phá và thay bằng đất thường: không cần nguyên liệu, không tính Emerald, chỉ mất thời gian đào; việc chỉ có cỏ thì miễn phí. Cỏ mọc lại trong lúc làm được dọn khi xong. Cỏ ngoài vùng san vẫn có thể lan lại vào mép. Giàn giáo được dỡ khi Bram rời đi hoặc tạm dừng.
- **Chỗ xây**: theo mẫu thì Bram xây ở góc đánh dấu gần nhất. Góc đó cách người chơi hơn 16 block thì Bram nói rõ tọa độ; thêm `here` / `ở đây` để xây chỗ đang đứng.
- **Không xây đè lên người chơi**: khối nào rơi đúng chỗ người chơi đang đứng thì Bram để lại làm sau và cằn nhằn (tối đa 10 giây một lần, mỗi lần một câu khác). Người chơi chắn lối đi hoặc chỗ trèo giàn giáo cũng bị cằn nhằn. Ai không đi và không xoay góc nhìn suốt 10 giây sau câu đầu tiên thì bị coi là AFK: Bram đẩy sang chỗ khô ráo, có nền vững gần nhất trong `10` block, ưu tiên ngoài trời, rồi xây tiếp. Người còn hoạt động thì không bị đẩy, Bram làm phần khác trước rồi chờ. Người đang cưỡi hoặc ngủ không bị đẩy. Cầu và dời nhà giữ thứ tự nên chờ ngay.
- **Catalog bản vẽ**: hỏi `show me your blueprints` / `cho xem bản vẽ` / `catalog` thì Bram đưa một cuốn sách đã ký, không sửa được. Trang đầu là mục lục, bấm tên để xem kích thước, số khối, giá Emerald và thời gian của cả ba hạng (đã trừ giảm giá của người đọc), và toàn bộ nguyên liệu. `[Show pictures]` treo bốn bức tranh trước mặt trong 1 phút, mỗi bức nhìn từ một góc; chỉ người đó thấy và không để lại gì trong thế giới. `[Build it here]` để Bram báo giá, vẫn phải nói `yes`. `@bram catalog castle` lọc theo tên. Sách luôn lấy nội dung mới khi mở, nên bản vẽ vừa lưu hoặc vừa chép vào thư mục có mặt sau tối đa 20 giây, kể cả trong sách cũ. Giá trong sách tính cho đất trống; khối đã đứng đúng chỗ được trừ khi báo giá.
- **Không đứng yên mãi**: Bram chỉ dựng giàn giáo trên nền chắc (không dựng trên cầu thang, tấm sập, kệ, lá). Sau 3 giây không với tới khối kế tiếp, Bram chuyển sang chỗ đứng gần nhất với tới được, dựng giàn giáo ở đó nếu cần. Sau 1 phút vẫn không có chỗ đứng thì đặt luôn khối đó. Quái ngoài tầm với chỉ giữ chân Bram 20 giây, rồi Bram làm việc 15 giây. Đứng quá 30 giây ở một khối thì log ghi `BUILDER_STALLED` kèm khối và tọa độ. Bài mô phỏng `suite_bp_*` xây trọn từng bản vẽ.
- **Trại và quầy tạm của NPC**: nằm trong vùng sắp san, xây hoặc dời thì Bram dỡ trước khi báo giá, không tính tiền và không lấy đồ. Trại sót lại sau khi server sập được nhận ra theo hình dạng; quầy mà người chơi đã cất đồ vào thì để nguyên. Trong lúc Bram làm việc không NPC nào dựng trại sát công trường. Dỡ theo yêu cầu trong `16` block: `@bram tear down the camp` / `@bram dọn trại này đi`.
- **Nhiều rương vật liệu**: nhìn vào rương và nói `this is the material chest` để chọn, `this chest too` / `dùng thêm rương này` để thêm (tối đa `16`). Bram lấy và cất theo thứ tự đã chỉ, rồi tới các rương trong `12` block.
- **Nhớ qua khởi động lại**: công trình, góc đánh dấu, giá đang chờ `yes` và các câu hỏi đang mở của thợ khác đều được lưu. Bram tự làm tiếp, không cần nói `resume`.
- **OP xây miễn phí (`MC1_BRAM_OP_FREE=true` mặc định):** khi OP nhờ san phẳng, xây theo mẫu hoặc xây cầu, Bram vẫn báo đủ giá Emerald, nguyên liệu cần và còn thiếu. OP nói `yes` là làm ngay, không thu Emerald. Bram dùng hết nguyên liệu có sẵn (túi của OP, rương trong `12` block, rương vật liệu đã chỉ), thiếu thì vẫn xây tiếp, không dừng lại đòi. Đồ đào lên vào rương, không có rương thì mất. OP là người có tên trong `OPS_USERS`, giống `!npc` và `!spawntoggle`. Việc đã nhận giữ nguyên cách tính khi đổi cờ hoặc khởi động lại. Việc miễn phí vẫn tăng độ thân bằng đúng số Emerald đã báo; hủy giữa chừng thì phần chưa xây không được tính. Dời nhà (`MOVE`) vẫn tính phí. Tắt lâu dài: `MC1_BRAM_OP_FREE=false` rồi khởi động lại server Minecraft. Bật/tắt ngay, tới lần khởi động sau: `/humanai builder opfree true|false`.
- **H6 Bram v2 (`BRAM_CONTRACT_V2=false` mặc định):** chuyển sang **hợp đồng không thời hạn + hộp lương H0** (`bram-<owner>` lưu tại `bram_v2_contracts`, đọc & chuyển đổi `active_builders` cũ **đúng 1 lần** qua `bram_v2_migrated` giữ nguyên hợp đồng qua restart lạnh). Báo giá trọn gói ưu tiên trừ trực tiếp **hộp lương/credit** (`worker charge`, hoàn qua `worker refund` nếu lỗi), thiếu thì mới lấy từ **túi đồ** (`Emerald`/`Emerald Block`, thối lẻ & hoàn nguyên vẹn nếu lỗi). Bram tiếp tục làm xong công trình (gồm cả `MOVE`) khi chủ offline, ghi tóm tắt `BUILDER_DONE` gửi khi chủ vào lại, và tự logout khi hết việc mà chủ offline; gọi `@bram` tự triệu hồi lại ngay cạnh chủ. Dùng `NpcNavigator` (giữ nguyên leo giàn giáo & `SaveGuard` chỉ áp dụng cho `MOVE`).

### 1.4 Thương Nhân, Nghề Nghiệp & Sứ Giả (11 NPC — `personas/special_roles.yaml`)
Mở khóa hàng **Mythic** khi đạt **`Rep >= 40`** (tỷ lệ xuất hiện trong ngày **`15%`**, giá cao). Riêng 3 cổ vật tiến trình (**D7**) — **`Nether Star`** (Cedric), **`Heavy Core`** (Thorne), và **`Void-Forged Elytra`** (Xylar) — còn yêu cầu người mua đã tự đạt thành tựu vanilla tương ứng (triệu hồi Wither / chinh phục Trial Chambers / lấy Elytra ở End City), áp dụng cho cả mua thường lẫn Special Deal.

| ID | Tên | Chiều | Dịch vụ nổi bật | Hàng Mythic (`Rep >= 40`, `15%/ngày`) |
|---|---|---|---|---|
| `barnaby` | Barnaby the Peddler | Overworld | Yên ngựa, Name Tag, Slime, VIP Heart of the Sea & Sniffer Egg | **Totem of Undying** (52E) |
| `orin` | Orin Ironforge | Overworld | Trả thưởng Bounty, mở Ascension Trial, Anvil, Trims | **Netherite Upgrade Template** (56E) |
| `lyra` | Lyra Starweaver | Overworld | Bình XP, nguyên liệu pha thuốc | **Ominous Trial Key** (38E) |
| `aldric` | Aldric the Chronicler | Overworld | Kể sử thi server, Bản đồ, Shulker Shell, **Sổ nhiệm vụ & Thư quạ (`!quests`)** | **Silence Armor Trim** (48E) |
| `cedric` | Master Cedric | Overworld | Vật liệu xây dựng + **Giao Quest vật liệu** | **Nether Star** (64E) |
| `eldrin` | Eldrin the Enchanter | Overworld | Sách phù phép + **Giải Curse (8E)** | **Mending Tome** (48E) |
| `thorne` | Captain Thorne | Overworld | **Cho thuê 4 Đồng minh** (`Sera`, `Finn`, `Elara`, `Garrick`) | **Heavy Core** (64E) |
| `freya` | Freya the Harvestkeeper | Overworld | Nông sản, Golden Carrots + **Giao Quest nông sản** | **Enchanted Golden Apple** (46E) |
| `valen` | Archon Valen | Overworld | Sứ giả tự ghé thăm mời mở **Ascension Trial** | *(Tiếp tế chiến đấu Trial)* |
| `vesper` | Vesper the Ember Broker | Nether | Chợ đen giao dịch bằng **Gold Ingot**, VIP Wither Skull | **2x Ancient Debris** (48 Gold) |
| `xylar` | Xylar the Riftwright | The End | Pháo hoa Elytra, Dragon Breath, Shulker Shell | **Void-Forged Elytra** (64E) |

- **Gọi bằng thư**: `invite Cedric`, `mời Cedric tới`, `@cedric come here` từ bất kỳ đâu trong Overworld. Báo phí `3 Emerald`, sau "yes" thì 2 đến 5 phút sau thương nhân tới gần và ở lại như một chuyến thăm thường. Mỗi người một lá thư, cách nhau một ngày game. Không tới được (người gọi offline, khác chiều, 5 phút không có chỗ đứng trống, kẻ phản bội) thì hoàn phí đúng một lần. Thư giữ qua restart (KV `guild_letters`). Vesper và Xylar chỉ nhận thư khi người gọi đang ở chiều của họ.
- **Mời ở lại làng**: nói `live here` / `ở lại đây luôn đi` với thương nhân Overworld đang đứng gần (danh vọng Guild `>= 15`). Cần một giường trống có mái trong 10 block quanh chỗ anh ta đứng; "yes" là dọn vào. Tối đa 4 người, không chiếm suất khách ghé thăm. Chỉ hiện diện khi có người chơi trong 64 block quanh nhà (rời khi mọi người xa hơn 96). Mất giường thì báo, và sau 20 phút có mặt mà vẫn không có giường thì đi. Bị giết thì quay lại sau 18 phút. `move out` / `dọn đi` rồi "yes" để mời đi. KV `guild_residents`.
- **Trả nhiệm vụ**: khi người chơi đã đủ đồ hoặc đã hạ xong cướp, thương nhân giao nhiệm vụ tự quay lại trong vài phút (kiểm tra mỗi 60 giây cùng thư quạ, mỗi lần một người, cách nhau 3 phút, mỗi nhiệm vụ tối đa một lần mỗi giờ).
- **Giá thật**: phụ thu, giảm giá và ưu đãi trong ngày hiện ngay trong cửa sổ giao dịch, giống giá báo trong chat và số bị trừ. Ưu đãi trong ngày dùng được một lần, ở cửa sổ hoặc chat. Giá cao hơn giá niêm yết luôn được báo và chờ "yes" trước khi trừ.

> **HT.6 — Sổ nhiệm vụ của Aldric (`!quests`, thư quạ & bỏ nhiệm vụ an toàn):**
> - **Xem sổ riêng tư (`!quests` hoặc hỏi Aldric):** gộp nhiệm vụ thương nhân, God (`god_aetherion`) và nhiệm vụ có hạn (`expires_at`); sắp nhiệm vụ đủ điều kiện lên đầu, đếm trực tiếp túi đồ tại thời điểm hỏi, ghi `"đang đi xa"` nếu NPC không có mặt. Hoạt động cả khi LLM offline, Aldric vắng mặt hoặc danh vọng `<= -20`.
> - **Thư quạ riêng tư (`_tick_quest_ravens`):** báo `ready` (kiểm đồ mỗi 60s cho người online), `npc_near` (`<= 64` khối) và `expiring_1h`; khử trùng lặp bền vững qua `kv_state` (`raven_sent:<id>:<kind>`), giãn cách 10 phút trừ `ready`, tạm hoãn khi đang AFK hoặc giao tranh; bật/tắt bằng `!quests on` / `!quests off` (lưu qua restart).
> - **Nên làm gì tiếp (`!next`, hoặc hỏi Aldric `what should I do next?`, `giờ nên làm gì`):** tối đa 3 gợi ý theo luật cố định trong `src/next_steps.py`, việc gấp trước (Odette đang chờ, nhiệm vụ trả được, thợ dừng, tiền thưởng, nhiệm vụ dở, Bell, việc mới, thuê thợ, đồng đội, thử thách). Mỗi gợi ý nêu người, chỗ và câu cần nói; NPC không có mặt thì không được nhắc. Không cần LLM; khi có, LLM nhận cùng danh sách và không thể gọi tool từ câu hỏi này.
> - **Bỏ nhiệm vụ & Hướng dẫn có căn cứ (`personas/quest_guides.yaml`):** `complete_quest(id, player)` và `abandon_quest(player, id)` chạy nguyên tử dưới `_quest_lock` (có hoàn đồ nếu task đã đóng). Bỏ nhiệm vụ không trừ danh vọng nhưng khóa nhận lại từ cùng NPC `30 phút`, **luôn** yêu cầu xác nhận 30 giây đúng người chơi/phạm vi NPC (qua `!quests drop <npc>`, Aldric, hoặc NPC giao việc). Công cụ dùng chung `quest_info` / `abandon_quest` và `detect_quest_chat_intent` dùng cùng một bộ EN/VI cho cả LLM và offline; hướng dẫn chỉ lấy từ `quest_guides.yaml`, không lộ tọa độ PvP ẩn, và chỉ gợi ý thợ đang thuê (tắt khi `self_only`).

> **D11 — Thương nhân không thành máy farm:** khi tự vệ, thương nhân gây sát thương bằng nguồn *không gắn thực thể* (`generic()`), nên mob do thương nhân giết **không cho kinh nghiệm** và không rơi đồ chỉ-dành-cho-người-chơi (Blaze Rod...). Đồ rơi thường (thịt thối...) vẫn như vanilla; người chơi ra đòn cuối vẫn nhận đầy đủ.

---

## 2. Cơ Chế Xuất Hiện Công Bằng (Per-NPC Timers & Biome Spawning — `v3.8.0`)

```mermaid
flowchart TD
    S["Slot toàn cục trống<br/>(active_roaming < 2)"] --> B["Đọc Biome thật của Player<br/>/humanai biome <player>"]
    B --> F["Lọc ứng viên hợp lệ:<br/>Dimension + Era + Khớp Biome + Hết Cooldown riêng<br/>(Thường: 40m • Nemesis/Biome: 30m)"]
    F --> N{"Có Nemesis sẵn sàng<br/>VÀ lượt trước KHÔNG phải Nemesis?<br/>(Xác suất 35%)"}
    N -->|Có| PICK_N["Chọn Nemesis chờ lâu nhất"]
    N -->|Không| BIO{"Có NPC bản địa của Biome sẵn sàng?<br/>(Xác suất 55%)"}
    BIO -->|Có| PICK_B["Chọn NPC bản địa Biome chờ lâu nhất"]
    BIO -->|Không| FAIR["Quay Pool Công Bằng Độc Lập:<br/>Base Weight × Starvation Bonus (1.0x→2.4x)<br/>× Ngày/Đêm × Grudge nhẹ (<= 1.6x)"]
```

- **Timer / Cooldown độc lập cho từng NPC (`npc_last_spawned_at` lưu bền vững trong `kv_state`)**:
  - Mỗi NPC có đồng hồ hồi riêng: **`40 phút` (`2400s`)** cho NPC thường, **`30 phút` (`1800s`)** cho Nemesis hoặc NPC chuyên biệt theo Biome (cấu hình qua `spawn_cooldown_sec`).
  - Một NPC vừa xuất hiện **không thể quay lại liên tiếp** — việc có nhiều Nemesis **không bao giờ làm chết đói các NPC khác**.
- **Cân bằng Nemesis (Anti-Monopoly)**:
  - Xác suất Nemesis giảm từ `60%` xuống **`35%`**, bắt buộc hết cooldown riêng `30 phút` và **cấm 2 lần Nemesis xuất hiện liên tiếp** (`_last_spawn_was_nemesis`).
- **Starvation Bonus (`1.0x → 2.4x`)**: NPC nào càng lâu chưa xuất hiện thì trọng số quay thưởng càng tăng đều (tối đa `2.4x` sau 90 phút vắng mặt), đảm bảo toàn bộ dàn 35 NPC đều luân phiên xuất hiện tự nhiên.
- **Ưu tiên bản địa theo Biome (`55%`)**: Khi người chơi đi vào Ocean, Desert, Tundra, Jungle hoặc Swamp và NPC bản địa đã hết cooldown riêng → `55%` cơ hội chạm trán đúng cư dân bản địa của vùng đất đó; riêng `Thalassa` hỗ trợ **`allow_water_spawn: true`** xuất hiện ngay trên mặt biển mở (`Y = 63`).
- **Giới hạn đồng thời & An toàn địa hình**: Vẫn giữ trần `2` Roaming + `2` Special + `1` God + `2` Companion (không chiếm slot ngủ); chỉ spawn trên mặt đất thoáng (trừ Ocean NPC), kèm **Base-Edge Scout** nếu người chơi spawn-proof căn cứ.
- **Thương nhân phục vụ base chỉ tới base (`src/home_visits.py`)**: Barnaby, Orin, Aldric, Cedric, Thorne, Freya chỉ tự tới khi người chơi ở trong `128` khối quanh giường (điểm hồi sinh). Có Bell trong `64` khối quanh giường thì khoảng `16` phút một lượt, không có Bell thì khoảng `105` phút. Chưa đặt giường thì tính như không có Bell. Thư mời, nhiệm vụ đã xong và tiền thưởng của Orin vẫn gọi được họ tới bất cứ đâu.
- **Thương nhân lang thang không đổi**: Lyra, Eldrin, Valen (Overworld), Vesper (Nether), Xylar (The End) có đồng hồ và chỗ riêng, tần suất như trước.
- **NPC lành tính không chiếm chỗ của NPC PvP**: giới hạn `2` cuộc gặp (`AI_ROAMING_MAX_ACTIVE`) chỉ đếm NPC PvP. Rowan, thương nhân, thợ và đồng đội thuê không tính. Chỉ khi server quá tải (hơn `40 ms` mỗi tick) mọi NPC mới ngừng xuất hiện.
- **Lịch trình Ngày/Đêm, Faction Skirmish & 3 World Events xoay vòng (~25 phút/lần)**:
  - **Grand Caravan** *(Ban ngày)*, **Merchant Ambush** *(Ban ngày)*, **Crimson Hunt** *(Ban đêm, thưởng 2 Diamond + 8 Emerald)*.

---

## 3. Quy tắc Rơi đồ, Nemesis & Ascension Trials

- **3 chế độ Loot (`HumanAiManager.onAllowDeath`)**:
  - `FULL`: Player gây phần lớn sát thương **và** tự tay kết liễu → **mỗi món NPC đang mặc** (mũ, áo, quần, giày, khiên, vũ khí) quay riêng nên có thể rơi đủ bộ: da `30%`, xích và vàng `22%`, sắt `18%`, kim cương `8%`, netherite `3%`, càng nhiều phù phép càng hiếm (Protection IV: chia `1.4`), độ bền còn `15–55%`; không rơi vũ khí khó mở (Mace, Trident, vũ khí netherite). Thêm tối đa `1` món phụ từ `gear_drops`, đồ hiếm, Nemesis Relic & thưởng sự kiện.
  - `BASIC_ONLY`: Player gây phần lớn sát thương nhưng chết do môi trường/mob/rơi/lava → chỉ rơi đồ tạp cơ bản, **không rơi trang bị/Relic**.
  - `NONE`: Chết không do player → **không rơi gì** và **không trừ danh vọng/thân mật**.
  - **Kinh nghiệm**: hạ NPC PvP rơi `15/30/60/110/200` điểm theo Tier 1–5, `+20%` mỗi Nemesis Rank; `BASIC_ONLY` còn một nửa.
  - **Anti-Farm Cooldown** (áp cho cả đồ đang mặc và kinh nghiệm): Giết lại cùng NPC trong `20 phút` giảm `50%` tỷ lệ rơi trang bị.
- **Nemesis System (Rank 1 → 4+)**: Mỗi lần NPC hạ gục player sẽ thăng Rank, nhận danh hiệu + 1 trong 5 điểm yếu (`fire`, `ranged`, `water`, `crit`, `daylight`). Khi player phục thù (`FULL`), luôn rơi vật lý **Nemesis Trophy phát sáng** + `+6 × Rank` Rep + gói Relic khắc tên theo Rank (từ *Rival's Fang* ở Rank 1 đến *Oathbreaker's Edge* / *Totem* / *12% Heavy Core* ở Rank 4+).
- **Trial và World Event nhiều đối thủ**: đối thủ chết vì lava, quái hay đồng đội vẫn tính là đã hạ, miễn người chơi tự hạ ít nhất `1`. Trial tạm dừng nếu có đối thủ bỏ đi.
- **Sau khi hạ người chơi**, NPC đi khỏi, trừ khi có người chơi khác đang đánh nó. Chiêu của từng NPC và cách đối phó: [combat-pvp-and-harness.md](combat-pvp-and-harness.md) mục 2.4c. Rowan bỏ qua cú đánh trúng đầu tiên, đánh trả nếu bị đánh tiếp trong `10s`, và không bao giờ thành Nemesis.
- **Đồ quý chỉ rơi cho người thắng bằng trang bị xứng tầm** (`EARNED_WITH` trong `loot_and_combat.py`), áp dụng cho mọi NPC PvP, boss, Nemesis và Trial:

  | Đồ | Người chơi phải thắng với |
  |---|---|
  | Netherite (Ingot, Scrap, Template, kiếm, giáp), Heavy Core, Ancient Debris | **NPC bị hạ mặc giáp Netherite** (từ ba món), và người chơi có giáp Diamond trở lên. NPC mặc theo người chơi, nên thường phải tự mặc Netherite. Áo và quần giáp của NPC không hiện ra, nhìn **giày** để biết chất liệu. Trial: có ít nhất một đối thủ mặc Netherite |
  | Enchanted Golden Apple, Totem | giáp Diamond trở lên **và** lực chiến từ `280` |
  | Đồ Diamond, Trident, Mace, Shulker Shell, Heart of the Sea | lực chiến từ `170` |

  Tính theo bộ đồ lúc NPC được trang bị, không phải lúc ra đòn cuối, nên mặc đồ xịn vào phút chót không có tác dụng. Trial tính bộ yếu nhất trong các lượt đã thắng. Không đủ thì Trial trả `3` Golden Apple thay thế và nói trước khi đánh. Trong bảng `gear_drops`/`misc_drops`, tỷ lệ của các món này chỉ tính một nửa.
- **Ascension Trials (Tier I → V)** (`trial_desk.py`): thưởng `+12 × Tier` Rep + gói Endgame chuẩn Vanilla, trả qua sổ nợ (`owed_items`) nên chỉ trả đúng một lần, kể cả khi director bị tắt giữa chừng.

  | Trial | Diễn biến | Mục tiêu thắng khi đánh một mình |
  |---|---|---|
  | I | Kaelen; còn 55% máu thì gọi **1** hồn ma | 20% |
  | II | Vanguard; còn nửa máu (hoặc đã ngã) thì Duskshot vào | 17% |
  | III | Vanguard, rồi Duskshot và Acolyte | 14% |
  | IV | Ignis, nghỉ `20s`, Valkyr | 10% |
  | V | Vanguard và Acolyte, nghỉ `20s`, Malrec | 6% |

  - **Mở**: `!trial [bậc]`, Valen, Orin (đang ở gần, hoặc mời bằng thư), hay `@god open the trial here` / "mở trial ở đây". Trước trận nói rõ diễn biến và phần thưởng.
  - **Địa điểm** là chỗ người chơi đứng. Người mở xem bán kính `12` khối (`humanai arena`): dung nham, vực, nước, quá chật thì từ chối và chỉ cách sửa. Có nhà hoặc giường trong `24` khối thì khuyên đi xa hơn; "start trial anyway" để vẫn đánh.
  - Trong bán kính `64` khối NPC **không phá, không đặt khối nào** (cả mạng nhện, cầu ván, lửa của Fire Charge) cho tới khi Trial kết thúc.
  - **Thua hoặc rời đi** (chết, thoát game, hoặc `10s` ở xa hơn `64` khối mà không còn đối thủ nào trong `40` khối; trận đánh trôi đi thì sân đi theo): Trial chờ `10 phút` ở lượt đang dở; "start trial" để đánh tiếp, ở chỗ nào cũng được. Lượt đó bắt đầu lại từ đầu. Trong Trial mỗi NPC chỉ để lại trang bị cho cùng một người chơi `1` lần trong `24 giờ`, dù mở lại bậc nào. Trạng thái nằm ở `kv_state: trial_saves`, còn nguyên sau khi director khởi động lại.
  - **Ba cách đánh** (bậc II–V). Người chơi chưa nói thì người mở hỏi; "yes" là theo lượt. Cách đã chọn được nhớ cùng Trial, nên thua, rời đi hay khởi động lại đều đánh tiếp đúng cách đó:
    - **Theo lượt** ("in waves", "in turns", "luân phiên", "theo đợt"): như bảng trên.
    - **Đánh tay đôi** ("one on one", "1v1", "từng người một", "đánh tay đôi", "1 chọi 1"): từng đối thủ một, nghỉ `20s` trước mỗi người, không ai vào giữa chừng. Thưởng và mục tiêu thắng như theo lượt, sức từng đối thủ tính riêng (`DUEL_SHARE`). Bậc IV hai cách này giống nhau nên chỉ hỏi "one on one" hay "all at once".
    - **Tất cả cùng lúc** ("all at once", "tất cả cùng lúc"): thưởng thêm: II `3` kim cương + `1` táo vàng, III `4` kim cương + `2` táo vàng, IV `2` Netherite Scrap, V `1` Netherite Ingot + `1` khối kim cương. Bậc V nên đi từ 2 người: đánh một mình khi giả lập thua cả 20 trận, và người mở nói trước điều này.
    - **Đánh lại bao nhiêu lần cũng được**, ngay sau khi thắng. Chỉ phần thưởng phải chờ `24 giờ` (`AI_TRIAL_COOLDOWN_SEC`): trong lúc chờ, Trial không trả thưởng, đối thủ không để lại đồ, kinh nghiệm hay tiền truy nã, và thắng không làm thời gian chờ tính lại. Người mở nói trước điều này.
    - Thời gian chờ `24 giờ` sau khi thắng và luật "trang bị một lần mỗi ngày" tính chung cho cả ba cách.
  - **Đông người**: khi có thêm một người thật sự đánh nó (từ `4` sát thương), NPC được thêm `100%` máu gốc và đánh đau hơn `30%`; mỗi đồng đội được thuê tham gia thì thêm `50%` máu và `15%` sát thương (tối đa `3` người chơi và `4` đồng đội thêm vào). Áp dụng cho mọi trận PvP, không chỉ Trial, kể cả NPC vào sau như Duskshot. Người đứng xem, AFK, spectator không tính. Không bao giờ bắt buộc đi đông. Phần thưởng và bậc thuộc về người mở.
  - Action bar báo lượt, số đã hạ và thời gian còn lại; mỗi lần đánh tối đa `20 phút`, còn `3 phút` có một lời nhắc. Hỏi lúc nào cũng được: `!trial`, "how long left?", "còn bao lâu nữa?".
- **Loạn chiến (`brawl_desk.py`)**: nói "start brawl" hay "mở loạn chiến" với Valen, Orin hoặc God, hay gõ `!brawl`, ở chỗ muốn đánh.
  - Trong `45s`, người chơi khác trong `48` khối nói "join" / "tham gia". Người mở nói "go" để vào ngay, "cancel" để thôi.
  - Mỗi người chơi và mỗi đồng đội được thuê đứng gần (trừ người được dặn tránh giao tranh) đổi lấy một đối thủ, tối đa `8`. Server đang nặng (trên `30ms` mỗi tick) thì chỉ tới mức thường của `AI_ROAMING_HARD_CAP`.
  - Đối thủ được chọn theo vai và khác vũ khí nhau: từ `2` người luôn có một boss, từ `3` người có thêm một người bắn xa và một người hồi máu. Mỗi đối thủ mặc và mạnh theo trang bị của người chơi mà nó được chia cho; hai bên đã cân nên không ai mạnh thêm vì đông.
  - **Thắng**: mỗi người nhận `4 + 2n` Emerald, `n/2` Golden Apple (ít nhất `1`), từ `3` đối thủ thêm `n/2` Diamond (`n`: số đối thủ). Người ngã vẫn có phần, người bỏ đi thì không. Không có Netherite hay Heavy Core. Thưởng `24 giờ` một lần (`AI_TRIAL_COOLDOWN_SEC`), đánh lại bao nhiêu lần cũng được.
  - Tối đa `15 phút`. Mọi người đều ngã hoặc bỏ đi thì thua. Director khởi động lại thì đối thủ rời đi; phần thưởng đã thắng vẫn được trả đúng một lần (`kv_state: brawls`).
- **Đấu tập (`!spar <tên> <1-5>`, `!spar` để xem danh sách, `!spar stop`)**: cũng gọi được bằng lời với Valen hoặc NPC PvP đứng cạnh ("spar with me", "đấu tập với Riven mức 2"). Mức `1–5` thay cho Gear Tier của người chơi trong `build_adaptive_loadout`; không dùng tactic đã học, Nemesis, Elo, thú cưỡi hay phép riêng của NPC.
  - Không ai chết: ở đòn chí tử, mod kết thúc trận, trả lại máu, độ no và hiệu ứng lúc đầu trận (trừ thời gian đã trôi), không tốn Totem. Nếu gục vì lava, rơi hay chết đuối thì về chỗ bắt đầu; `5s` sau trận không ai bị thương. Rời chiều không gian, đi quá xa, thoát game, restart hoặc quá `5 phút`: hòa.
  - Chỉ hai bên đánh được nhau; quái, người khác, thú nuôi và companion đứng ngoài. Không đồ, XP, danh vọng, bounty, Nemesis. Nghỉ `60s` giữa hai trận. Mod cũ không có lệnh `spar`: từ chối đấu.
- **Lý do ít đồ**: dòng kết quả nói ngắn gọn vì sao (vừa thắng trong `20 phút`, bẫy hoặc companion kết liễu, người khác gây phần lớn sát thương) và cách được nhiều hơn.
- **Đứng dọa hoặc đòi phí**: NPC PvP tự bỏ đi sau `2 phút` không ai trả lời hay đánh. NPC thân thiện vẫn ở một ngày game.
- **Merchant Ambush**: hai tên cướp đánh thương nhân thật (`humanai raid`). Anh ta bị thương nhưng không chết khi còn bị cướp đánh; tên cướp nào bị người chơi đánh thì quay sang người đó. Không ai đến: sau `10 phút` chúng thôi đánh, thương nhân ở lại.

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

---

## 7. Cấu hình Thợ Làm Thuê (`personas/workers.yaml`, H0.6)

Toàn bộ bảng giá và 12 nhân vật thợ làm thuê (6 loại chính + 6 nhân vật xoay vòng/phụ khi bật `AI_WORKER_MODE=multiple`) được khai báo tại `ai-director/personas/workers.yaml`:

| Loại | Nhân vật chính | Nhân vật phụ | Thuê từ | Giá mặc định | Cờ bật (`false`) |
|---|---|---|---|---|---|
| `mira` | `Mira` | `Isolde` | Barnaby | `54` chồng/Emerald | `AI_WORKER_MIRA` |
| `tomas` | `Tomas` | `Alder` | Freya | `128` cây / `16` thú mỗi Emerald | `AI_WORKER_TOMAS` |
| `odette` | `Odette` | `Lucan` | Tự gặp | `30%` (`20%` thân, `15%` gắn bó) | `AI_WORKER_ODETTE` |
| `dorin` | `Dorin` | `Brokk` | Orin | `128` khối/Emerald (+ quặng tùy chọn `16/8/1`) | `AI_WORKER_DORIN` |
| `kestrel` | `Kestrel` | `Wren` | Aldric | `4` hỏi hướng, `10`/`12`/`8` + bản đồ trống, dẫn đường `1`/`500` khối | `AI_WORKER_KESTREL` |
| `bram` | `Bram` | `Rurik` | Cedric | `40/25/14` khối/Emerald | `BRAM_CONTRACT_V2` |

- **Hỏi ai cũng biết:** mọi thương nhân Hội trả lời được ai cho thuê ai, giá, có đang nhận việc không và thương nhân đó đang ở đâu (`_guild_directory`, lấy từ cấu hình và trạng thái thật). Thương nhân chỉ cho thuê thợ của chính mình; hỏi thợ của người khác thì được chỉ tới đúng người.
- Giá trị sai hoặc `< 1` ghi `WARNING` nêu rõ tên trường và quay về mặc định.
- Khi chủ dự án đổi giá và reload, `ai-director` đồng bộ xuống Java qua `humanai worker syncprices <json>`; người chơi đang online nhận thông báo ngay, người offline giữ giá cũ cho tới khi đăng nhập lại.
- Cả 12 `mc_name` nằm trong `_managed_bot_names` nên không bị tính là người chơi thật trong ngủ, spawn hay `METRICS`.
- Toàn bộ 12 skin thợ (cùng 35 NPC cũ = 47 skin ký Mojang bất biến trong `ai-director/personas/pinned_skins.json`, ảnh gốc ở `ai-director/skins/<id>.png`, bảng ứng viên đã duyệt tại `docs/living-world-npc/skin-candidates/`):
  - `mira`: `Elvenqueen` (`slim`) | `isolde`: `Chronicler` (`classic`)
  - `tomas`: `Herbalist` (`classic`) | `alder`: `Oakwarden` (`classic`)
  - `odette`: `Countess` (`slim`) | `lucan`: `TywinLannister` (`classic`)
  - `dorin`: `DwarvenSmith` (`classic`) | `brokk`: `Dwarffighter` (`classic`)
  - `kestrel`: `Cartographer` (`classic`) | `wren`: `WoodelfArcher` (`slim`)
  - `bram`: `lumberjack` (`classic`) | `rurik`: `ForgeMaster` (`classic`)
- **Quy tắc chung khi thuê:** hỏi thăm không bao giờ là thuê. Thương nhân báo giá và chờ 60 giây; chỉ "yes"/"đồng ý" hoặc câu lệnh rõ như "thuê Dorin" mới tạo hợp đồng. Áp dụng cả cho đồng đội và Bram.
- **Rương:** thợ (và Bram v2) không tự đặt hay tự chọn rương. Thuê xong, câu đầu tiên là hỏi rương lương, rồi hỏi lần lượt từng rương nghề cần (rương chung, nông sản, đồ đào, hàng bán; rương vật tư chỉ khi ruộng trống thiếu hạt). Câu hỏi còn mở tới khi có rương, kể cả sau khi khởi động lại; "status" nhắc lại.
  - Chọn: nhìn vào rương rồi nói "this one" / "rương này" / "yes"; "the same as Mira" / "dùng chung với Mira" / "chung rương" để dùng chung; "place a chest here" / "đặt rương ở đây" để thợ đặt một rương lên khối đang nhìn (3 rương mỗi ngày). Bất cứ lúc nào: "this is the pay chest", "place an output chest here".
  - Nhiều thợ dùng chung một rương được, trong mọi vai trò, trừ rương chung của Mira: Emerald sẽ bị dọn đi. "This is the pay chest for everyone" / "rương này trả lương cho tất cả" đặt cho mọi hợp đồng của người nói. Rương lương có nhãn của Mira thì cô không cất đồ vào nữa.
  - Đánh dấu vùng bằng cách bấm hai góc trên mặt đất là đủ: vùng tự cao thêm để chứa rương (Mira, Odette: 6 block), cây trồng (Tomas: 1 block) và thú (2 block) đứng trên đó.
  - "Take your chest away" / "dọn rương đi" (đang nhìn vào rương): dọn rương thợ đã đặt nếu rỗng và không ai khác dùng. Hết hợp đồng thì rương đó cũng tự biến mất với cùng điều kiện.
- **Hỏi tiến độ:** "status", "where are you?", "tới đâu rồi" luôn được trả lời ba ý: thợ đang ở đâu, đã làm được bao nhiêu, việc kế tiếp hoặc điều thợ cần (`_worker_status`).
- **Bỏ bằng lời:** "remove this field", "forget this chest", "bỏ ruộng này", "bỏ rương này", "remove the label", "forget the work area" bỏ thứ đang nhìn hoặc đang đứng trong. "list my places" / "liệt kê rương" đánh số, rồi "remove 2" (luôn hỏi lại). Rương lương, rương cuối cùng cho một vai trò, ruộng cuối và khu vực làm việc cũng hỏi lại và nói rõ hậu quả. Đồ trong rương ở nguyên chỗ, thợ giữ đồ đang cầm. Lệnh mod: `humanai worker places|forget`, `humanai mira unlabel`.
- **Nhiều rương cho một việc:** nói `this chest too` / `dùng thêm rương này` để thêm rương thay vì đổi. Áp dụng cho rương nông sản và vật tư của Tomas, rương đầu ra và vật tư của Dorin, rương Emerald của Odette (tối đa `16` mỗi loại); rương chung của Mira và rương hàng của Odette vốn đã nhận nhiều. Rương đầu đầy thì dùng rương kế. Tất cả cùng đầy thì thợ dừng và nhắc chỉ thêm rương; chỉ `this one` là đủ.
- **Bỏ rương:** nhìn vào rương và nói `remove this chest` / `bỏ rương này đi`, theo số `remove 2`, theo loại `remove the pay chest`, hoặc tất cả `remove all chests` / `bỏ hết rương đi`. Áp dụng cho mọi thợ, kể cả Bram. Không rõ rương nào ("rương cũ") thì NPC đọc danh sách có số. Bỏ tất cả luôn hỏi `yes`; đồ trong rương vẫn nằm đó. Bram sau đó vẫn dùng rương trong `12` block quanh công trình.
- **Xóa bản vẽ:** chỉ khi nêu đúng tên một bản vẽ đã lưu, Bram hỏi lại và chờ `yes`. Chỉ người đã lưu mới xóa được.
- **Bảng rương (`/chests`, mọi người chơi):** `/chests` liệt kê các NPC đang thuê, `/chests tomas` hoặc `@tomas show me your chests` / `cho tôi xem rương` mở bảng rương của NPC đó.
  - Mỗi rương một dòng: số thứ tự, màu theo loại, `1st`/`2nd` là thứ tự dùng khi nhiều rương làm cùng việc, `(full)`/`(gone)` khi đầy hoặc mất. Rê chuột xem tọa độ, khoảng cách, số ô đã dùng.
  - Cùng số đó nổi trên rương ngoài thế giới, nhìn xuyên tường trong `60` block, kèm viền cùng màu, trong một phút: lương cam vàng, nông sản xanh lá, hạt giống vàng, vật tư/vật liệu xanh dương, đồ đào tím, rương chung xanh lơ, hàng bán hồng, rương Mira xếp hàng trắng.
  - Nút: `[Find]` dựng cột sáng trên rương, `[Up]` dùng rương đó sớm hơn, `[Change]` thay bằng rương khác ở đúng thứ tự cũ, `[X]` bỏ rương (hỏi lại nếu là rương cuối cho việc bắt buộc), `Add:` thêm rương. Sau `[Change]` hoặc `Add`, bấm chuột phải vào rương muốn chọn trong một phút, `[Cancel]` để thôi. Đồ trong rương không bị động tới.
  - Hỏi bằng lời: `where is your harvest chest?`, `rương lương ở đâu`, `where do you put the harvest?`, `show chest 2` thì NPC nói vị trí và dựng cột sáng; `is this your pay chest?`, `rương này là rương gì?` thì NPC trả lời về rương đang nhìn. Các câu này không bao giờ đổi hay đặt rương.
- **Khoảng cách của rương:**
  - Rương lương: đặt ở đâu trong Overworld cũng được. Chunk của rương được nạp khi cần trả lương.
  - Rương làm việc của Tomas, Dorin, Odette: tối đa `128` block tính từ mép khu làm việc. Rương vật liệu của Bram: tối đa `128` block từ điểm bắt đầu. Xa hơn thì NPC từ chối và gợi ý Mira.
  - Mira: rương chung và rương có nhãn đặt ở đâu trong Overworld cũng được, tối đa `32` rương mỗi loại. Cô đi bộ tới từng rương nên rương càng xa càng lâu. Vẫn phải đánh dấu kho cho cô.
  - Chở hàng của Tomas đi xa: chỉ rương nông sản của Tomas cho Mira làm rương chung, rồi đứng trước rương đích nói `@mira this chest is for ...`.
- **Rương hạt giống của Tomas (tùy chọn):** `this is the seed chest` / `rương này để hạt giống và khoai tây độc`. Hạt giống và khoai tây độc vào đó, nông sản vào rương kia. Tomas cũng gieo và cho gà ăn từ rương này. Rương đầy thì hạt đi cùng nông sản. Không chỉ thì mọi thứ vào chung một rương như trước.
- **Khung sáng quanh rương:** khi thợ hỏi rương, rương người chơi đang nhìn sáng viền trong một phút; rương vừa chọn sáng 10 giây; hỏi `which chest do you use?` thì mọi rương của thợ đó cùng sáng. Chỉ người chơi đó thấy.
- **Viền sáng khu làm việc:** hỏi `show me your area` / `where do you work?` / `cho tôi xem khu vực làm việc`. Viền sáng 20 giây, chỉ người hỏi thấy: ruộng màu xanh lá, chuồng màu cam, kho của Mira và khu Villager của Odette màu xanh lơ, đường hầm của Dorin màu trắng. Vừa đánh dấu xong một khu thì viền cũng tự sáng. Với Bram, viền là khung của công trình đang làm hoặc vừa báo giá.
- **Hiểu lời người chơi (`worker_chat.py`, `_SAY` trong `worker_desk.py`):**
  - Odette hiểu nhóm hàng (nông sản, rau, trái cây, thịt, cá, đồ ăn, khoáng sản, kim loại, đồ rơi từ quái, "bán hết"), phần giữ lại ("trừ kim cương", "giữ lại kim cương, bán hết đi"), "chỉ bán lúa mì" và lỗi gõ nhẹ. "Bán hết", "chỉ bán…" và nhóm có kim cương luôn hỏi lại trước. Có món lạ trong câu ("sell all my swords") thì không tính là bán hết.
  - "Dọn kho đi", "thu hoạch hết đi": thợ làm việc tiếp. "Đào kim cương", "tìm sắt": Dorin đề nghị bậc thang xuống tầng có nhiều loại đó rồi đào ngang 64 block, nói giá trước.
  - Câu không khớp mẫu nào thì tới model. Với Odette, Mira, Tomas, Dorin, model được trả về tool `order` kèm một câu trong `_SAY`; câu đó đi lại qua đúng đường xử lý thường. Bán hàng qua đường này luôn hỏi lại; nghỉ việc, bỏ rương và "yes"/"no" thì không bao giờ nhận từ model. Không có model thì thợ nói câu gợi ý.
- **Chơi chung hay chơi riêng (`MC1_PLAY_TOGETHER`, mặc định `true`; `src/together_desk.py`, `PlayTogether.java`):** một công tắc cho mọi thứ gắn NPC với một người. OP đổi ngay bằng `!npc together on|off` (lưu lại, giữ qua khởi động lại, đè lên biến môi trường); ai cũng xem được bằng `!npc together`.

  | Cơ chế | Chơi chung | Chơi riêng |
  | :--- | :--- | :--- |
  | Mira, Tomas, Odette, Dorin | ai cũng ra lệnh, hỏi, chỉ rương, thêm ruộng; người chưa thuê dùng hợp đồng của người khác, thuê nữa không tạo hợp đồng thứ hai | mỗi người một hợp đồng |
  | Bram | ai cũng đặt việc, tạm dừng, làm tiếp, hủy; một việc một lúc | chỉ người thuê, việc của ai người nấy hủy |
  | Rương lương, rương vật liệu, rương làm việc | dùng lẫn của nhau | rương của người khác bị từ chối |
  | Bản vẽ | ai cũng xóa được (vẫn hỏi lại) | chỉ tác giả |
  | Vùng Bell (`MC1_BUILD_OWNERSHIP=true`) | không chặn ai | chặn người khác xây, phá, dời |
  | Villager trong khu Odette | ai cũng chuyển được | chỉ chủ khu |
  | Odette mời chào | không mời ai khi đã có hợp đồng | mời từng người |
  | Đi hang với Dorin | đi với người vừa gọi, kể cả không phải người thuê | chỉ đi với người thuê |
  | Đồng đội PvP | ai cũng hỏi, bảo canh, gọi lại gần, gia hạn; "follow" thì theo người thuê | chỉ người thuê |
  | Chiến lợi phẩm PvP | góp từ 10% sát thương nhận đủ | phần lớn sát thương nhận đủ, còn lại một nửa |
  | God chỉ đường tới người chơi khác | tọa độ và vệt sáng | hướng và khoảng cách làm tròn 100m |

  - Giống nhau ở cả hai chế độ: chỉ người thuê hoặc OP cho NPC nghỉ việc, đồ và số dư về người thuê; nhiệm vụ, danh vọng, hạng PvP, hồi chiêu Trial và chuyến của Kestrel là của từng người.
  - Hủy công trình của Bram: phần phí chưa xây trả về người đã trả (rương lương thì về người thuê). Phần hoàn của chuyến đi hang và chuyển Villager vào số dư chung của hợp đồng.
  - Bạn của người thuê được hưởng độ thân của hợp đồng đó, và tiền họ trả cũng cộng vào đó. Tin của thợ tới người thuê và người vừa ra lệnh; cả hai vắng thì tới mọi người đang online.
  - `BRAM_MOVE_ENABLED=false` tắt việc dời công trình với mọi người, ở cả hai chế độ.
- **Độ thân với chủ (Mira, Tomas, Dorin, Bram):** điểm là số Emerald người chơi thật sự đã trả cho loại thợ đó, cộng qua mọi hợp đồng và giữ lại khi hết hợp đồng. Thời gian rảnh không tính; tiền được hoàn thì trừ lại. Mỗi người chơi có điểm riêng.

  | Mức | Từ (Emerald) | Giá | Tốc độ | Đồ nghề của Bram, cuốc riêng của Dorin |
  |---|---|---|---|---|
  | 0 người lạ | `0` | | | như lúc thuê |
  | 1 quen biết | `32` | `-5%` | `+10%` | sắt, Efficiency III |
  | 2 cộng sự | `128` | `-10%` | `+20%` | kim cương, Efficiency III |
  | 3 tin cậy | `384` | `-15%` | `+30%` | kim cương, Efficiency V |
  | 4 gắn bó | `1024` | `-20%` | `+40%` | netherite, Efficiency V |

  - Giá: Mira, Tomas, Dorin làm được nhiều đơn vị hơn cho mỗi Emerald (làm tròn xuống). Bram giảm phí công trình, cộng với giảm giá của Cedric tối đa `40%`. Phí quặng `16/8/1` và phí đi hang không đổi. Giá đã đồng ý thì không tăng nữa.
  - Tốc độ: Bram đặt và phá khối nhanh hơn, dùng bộ đồ tốt hơn giữa cấp lúc thuê và mức thân; thời gian báo giá đã tính cả hai. Dorin đào nhanh hơn; cuốc riêng chỉ nhanh hơn, không thêm Fortune hay Silk Touch và không lấy được. Mira, Tomas đi nhanh hơn.
  - Tomas nhận ruộng rộng hơn theo mức thân `0/1/2/3/4`: mỗi ruộng tối đa `64/96/128/192/256` block mỗi cạnh (cao `16`), tổng các ruộng tối đa `64/96/128/192/320` chunk, luôn tối đa 8 ruộng. Đánh dấu lại ruộng cũ to hơn rồi nói "add this field" thì ruộng mới thay ruộng cũ. Chuồng thú giữ `64x16x64`.
  - Phí đi hang chỉ thành điểm khi chuyến đi kết thúc, sau khi trừ phần hoàn. Cuốc Fortune III của Dorin vẫn theo cách đếm riêng bên dưới.
  - Thợ báo một câu khi lên mức (hoặc ở lần đăng nhập sau). "status", "how close are we?", "thân thiết tới đâu rồi?" cho biết mức hiện tại và còn thiếu bao nhiêu Emerald.
  - Odette, Kestrel và đồng đội PvP giữ cách tính riêng của họ.
- **Mất gậy:** nói "I lost my wand" / "mất gậy rồi" với bất kỳ thợ nào hoặc Bram. Chỉ đưa khi trong túi không còn gậy, cách nhau ít nhất 5 phút.
- **Nghỉ việc:** hỏi xác nhận, sau đó đồ, cuốc mượn và số dư được trả vào rương hoặc túi. Chưa đủ chỗ thì giữ tới khi trả hết.
- **H1 Mira / Isolde (`AI_WORKER_MIRA=false`):** thuê lần đầu qua Barnaby (tự mở khóa `worker_unlocked:mira:<player>` để gọi lại bằng `@mira` bất cứ đâu trong Overworld). Bảng ánh xạ danh mục phụ đặt tại `ai-director/personas/mira_categories.yaml` và đồng bộ xuống Java qua `humanai mira synccats <json>`. Đề xuất chia kho (`propose_layout`) luôn chờ chính chủ hợp đồng xác nhận trong 60s trước khi gắn biển.
- **H2 Tomas / Alder (`AI_WORKER_TOMAS=false`):** thuê lần đầu qua Freya (tự mở khóa `worker_unlocked:tomas:<player>` để gọi lại bằng `@tomas` bất cứ đâu trong Overworld). Chăm 16 loại cây bằng `Block.getDrops`, chặn giẫm ruộng (`FarmlandTrampleMixin`), giữ hạt giống dự trữ, ruộng trống thì gieo loại hạt đầu tiên trong rương vật tư, mặc định tắt cho thú ăn (bật qua xác nhận 60s đúng chủ hợp đồng, trần `24` con/loài), không gieo gì vào ô cạnh gốc dưa/bí, giữ chunk theo mức thân (xem trên) và tự gọi `humanai tomas releaseall` khi tắt cờ.
- **HO Odette / Lucan (`AI_WORKER_ODETTE=false`):** **không thuê qua thương nhân**, tự gặp khi người chơi đã từng giao dịch Villager thật (gossip `TRADING`) và đứng cạnh làng/trading hall (`>= 5` giường chiếm trong `48m` hoặc `>= 3` dân làng có nghề trong `16m`). Chỉ bán lấy Emerald, 5 bậc thân mật (`30%/30%/20%/20%/15%`, trần `32/64/128/256/không trần` mỗi `24.000` tick), không thu phí trước, không sinh XP orb. Khi bán hết hàng được phép bán (trên mức giữ lại) hoặc chạm trần ngày, cô báo một lần đã bán gì và được bao nhiêu Emerald; chủ vắng mặt thì nghe lúc đăng nhập lại (`done`/`sold`/`net` trong `humanai odette status`, xác nhận bằng `humanai odette reported <id>`), tối đa một lần mỗi 20 phút. Nhiệm vụ hằng ngày tách riêng khỏi trần 2 nhiệm vụ thương nhân, hiện trong sổ `!quests` của Aldric, 1 nhiệm vụ + 1 lượt đổi/ngày (mốc `00:00 UTC` / `07:00 VN`), không thưởng Emerald hay XP.
- **Odette chuyển Villager:** nói `move villagers` / `di chuyển villager`. Cầm gậy Surveyor, bấm chuột phải từng Villager (phát sáng, có số), rồi bấm chỗ đặt theo thứ tự: khung cao 2 block, xanh là đứng được, đỏ là vướng. Bấm vào tường từ bên ngoài thì khung nhảy vào ô trống phía sau (lồng kín không cần cửa); ngồi xuống khi bấm thì ngược lại, bấm lên mái là ô bên dưới. Bấm lại để bỏ chọn. Xong nói `ready`, Odette báo giá, `yes` mới làm; `cancel` để thôi.
  - Giá `5E` mỗi con, thêm `1E` cho mỗi 100 block. Tối đa 10 con mỗi lượt, chỉ trong Overworld. Trả từ rương lương, thiếu thì từ túi. Con nào không chuyển được (mất, chỗ bị chặn, quá xa không tải được) thì hoàn đúng tiền con đó vào rương lương.
  - Odette đi tới từng con rồi đưa thẳng vào chỗ; không tới được trong 20 giây thì vẫn chuyển. Danh sách được lưu, server sập vẫn làm tiếp. Villager giữ nguyên nghề, cấp và giá; con chưa từng giao dịch có thể đổi nghề khi xa bàn làm việc, Odette nhắc trước.
  - Khi chơi riêng (`MC1_PLAY_TOGETHER=false`): không chuyển Villager trong khu của Odette thuộc người khác, hoặc trong vùng Bell của người khác khi `MC1_BUILD_OWNERSHIP=true`. Khi đang chuyển, việc bán hàng tạm nghỉ.
- **H3 Dorin / Brokk (`AI_WORKER_DORIN=false`):** thuê lần đầu qua Orin (tự mở khóa `worker_unlocked:dorin:<player>` để gọi lại bằng `@dorin`/`@brokk` trong Overworld). Phí đào mặc định `128` khối/Emerald; đoạn tối đa `1.024` khối (`1x2`/`2x3`/`3x3`, `horizontal`/`stairs_down`/`stairs_up`). Quặng nằm trong lòng hầm luôn được đào theo giá thường; quặng ở vách là tùy chọn (mặc định để lộ): `16` than/đồng/redstone/lapis = `1E`, `8` sắt/vàng = `1E`, `1` kim cương/Emerald = `1E`. Kiểm `6` mặt trước khi phá, bịt nước/lava bằng cobblestone trước (`no_cobble` nếu hết đá), đỡ trần cát/sỏi, bắc cầu hang có lan can, bậc thang đi bộ mượt, đuốc mỗi `8` bước, trả cuốc khi `< 5%` độ bền, dừng trước `isPlayerBuiltBlock`/khối bảo vệ/vùng Bell chưa duyệt. Mọi kế hoạch hầm đều chờ chính chủ xác nhận trong 60s. Khi dẫn lên mặt đất mà hết đá cuội, anh ta tự đục đá ở vách hang gần đó để lấp chỗ trống.
- **Đi hang cùng Dorin:** ai đã thuê Dorin nói "come caving with me" / "đi hang với tôi [1 tiếng]", từ bất cứ đâu trong Overworld hoặc Nether. Giá `caving_emeralds` (mặc định `6E` mỗi 20 phút, gồm `128` đuốc và mọi quặng), trả từ số dư, rương lương, rồi tới túi người chơi; tối đa 3 giờ một lúc, "stay another 20 minutes" để thêm giờ. Giờ chỉ chạy khi hai người ở cùng nhau; phút nguyên chưa dùng được hoàn vào số dư hợp đồng đúng một lần. Việc đào hầm nghỉ trong lúc đó.
  - Dorin tự cắm đuốc chỗ tối và đào quặng lộ trong tầm mắt. Kim cương, Emerald, ancient debris thì chỉ báo và đánh dấu bằng khung sáng (tối đa 4, trong 5 phút); "dig it" / "đào giúp ta" mới đào. Không đào trong vòng 24 block quanh Bell, trong công trình, hay ngay dưới chân người chơi.
  - "take me up" / "đưa ta lên": tìm lối đi bộ ra trời, không có thì đào bậc thang. Trong Nether thì dẫn về chỗ đã vào. "stop", "wait here", "follow me", "give me the ore", "that's enough", "status".
  - Cuốc Fortune: mỗi phút đi hang và mỗi Emerald tiền đào hầm là 1 điểm, đếm riêng với độ thân ở trên, giữ cả khi hết hợp đồng. Từ `60` điểm, Dorin dùng cuốc Fortune III của riêng mình.
- **H4 Kestrel / Wren (`AI_WORKER_KESTREL=false`):** thuê lần đầu qua Aldric (tự mở khóa `worker_unlocked:kestrel:<player>` để gọi lại bằng `@kestrel`/`@wren`). `5` dịch vụ: **Dò tin** (`4E`, sai số SHA-256 cố định `±150m` làm tròn `100m`, không lộ tọa độ), **Bản đồ chỉ đường** (`10E + 1 bản đồ trống`), **Bản đồ kho báu** (`12E + 1 bản đồ trống`, dấu `RED_X` thật), **Mở bản đồ 256×256** (`8E + 1 bản đồ trống`, tối đa `2 chunk/s`, ngừng khi `MSPT > 40`), **Dẫn đường** (`1E / 500 khối`, đi thật qua `NpcNavigator`, chờ khi người chơi tụt `> 24m`). Mở khóa bằng **thành tựu HOẶC độ thân** (`monument/mansion/trial_chambers/ancient_city`: kim cương hoặc `30`; `fortress/bastion`: Nether hoặc `40`; `stronghold`: Blaze Rod hoặc `60`; `end_city`: hạ Rồng Ender hoặc `80`) — từ chối bằng lời gợi ý lore, **`0` Emerald** khi khóa, tự hoàn `paid - 1` khi không tìm thấy và hoàn đủ `100%` khi lỗi/cooldown lúc giao. Phương tiện quyết định thời gian khứ hồi (`5/9/30 m/s`, kẹp `[3m, 20m]`). Giới hạn `locate` toàn server `60s`, thú cưỡi `mc1_kestrel_mount` bất khả tương tác và hủy sạch không rơi đồ. Khi `AI_WORKER_KESTREL=true`, God chỉ định vị **biome** và **làng**.
