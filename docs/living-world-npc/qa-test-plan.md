# 06. Game QA Test Plan & Automated Scenario Suite (`v4.0.0` • 36 NPCs)

## Optional helicopter acceptance matrix

The new feature has a separate [Air Support acceptance matrix](air-support.md#acceptance-matrix): exact held-left/release/focus/timeout, authorized connection/session fencing, action lockdown, banked orbit/crosshair geometry, resourcepack/client install refusal, duration/return/obstruction/death/logout/restart/limbo, protected targets and unrelated entity/NPC-spawn-suppression safety. Unit/packaging checks do not replace the listed in-game cases.


> Tài liệu **Game QA chuẩn sản xuất** cho toàn bộ hệ thống **Living World NPC (36 NPCs)** trên Minecraft `26.4.1`. Thiết kế theo phong cách QA Engineer chuyên nghiệp: chia rõ **6 Suite kiểm thử (`TC-001` → `TC-028`)**, điều kiện tiên quyết, kịch bản thực thi, tiêu chí đạt/không đạt, kịch bản tự động hóa live trên server và checklist dọn sạch sau kiểm thử.

---

## 1. Ma trận Phủ Kiểm Thử (Coverage Matrix)

| Suite | Phạm vi kiểm thử | Số Case | Cách kiểm chứng |
|---|---|---:|---|
| **Suite A** | **NPC PvP 26.4.1, Chống Cheese, Nemesis & Hận thù ẩn** | 8 | Live Bot-vs-Bot Duel Arena + Anti-Cheese Live Injection + Harness DB |
| **Suite B** | **Spawn công bằng (Timer riêng từng NPC) & 5 NPC Biome** | 4 | Live `/humanai biome`, Camel Mount, Ocean Spawn & Fair-Pool Simulation |
| **Suite C** | **Tương tác NPC ↔ NPC & World Events** | 3 | Live Faction Skirmish Duel, World Event & Day/Night Routine check |
| **Suite D** | **Thần Hộ Mệnh (`Seraph Aetherion` v3.9)** | 5 | Live Hover, Guidance of Grace 20 TPS, Locate, Recall, Mend, Second Wind, 13-Case Bilingual Offline |
| **Suite E** | **Thợ Xây Hội Hoàng Gia (`Bram` v4.0)** | 5 | Live Flatten, Blueprint + **Scaffolding Climbing** (`watchtower` 10 block cao), Move Structure, Immortality & Mob Defense |
| **Suite F** | **Thương nhân, 4 Đồng minh, Kinh tế & LLM Offline Resilience** | 3 | Live Cleric Splash Potions, Mythic Trade Gate, 100% Offline Brain & MSPT Load Test |

---

## 2. Chi tiết Các Kịch Bản Kiểm Thử (Test Cases)

### Suite A — PvP 26.4.1, Chống Cheese, Nemesis & Hận Thù Ẩn

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt (Pass Criteria) |
|---|---|---|---|
| **TC-A01** | **Mounted Lancer vs Aerial Mace Smash** (Địa hình đồng bằng thoáng) | `/humanai duel Vanguard Malrec` (`Vanguard` cưỡi `Valoria Warhorse` giáp Kim cương + `Diamond Spear Lunge II` vs `Malrec` dùng `Mace Breach III/Density II/Wind Burst` + `Wind Charge`) | Ngựa mang đúng yên + giáp; `Vanguard` tung `SPEAR_STRIKE` từ lưng ngựa; `Malrec` nhảy Wind Charge tung `MACE_SMASH`; khi `Vanguard` tử trận **ngựa tự biến mất 100% (`0` drop)**; xuất `MATCH_REPORT` đủ trường |
| **TC-A02** | **Trident Loyalty + Fire Charge vs Multishot Crossbow + Cleric Companion** | `/humanai duel Corvus Duskshot` kèm `Elara` (`companion follow Corvus`, 6x Splash Healing + 4x Splash Swiftness) | `Corvus` tung `TRIDENT_THROW` (đinh ba Loyalty tự về tay) + bắn `FIRE_CHARGE` (trừ đạn thật); `Duskshot` bắn nỏ Multishot + Slowness Arrows; `Elara` ném thực tế cả Splash Healing & Swiftness cứu `Corvus` |
| **TC-A03** | **Anti-Cheese #1 — Bẫy Thuyền (Boat Trap)** | Đặt `minecraft:oak_boat` ép `Riven` ngồi vào khi đang chiến đấu | Trong `< 1s`, `Riven` tự `stopRiding()` thoát khỏi thuyền (không bao giờ nhốt cứng được), trong khi NPC cưỡi thú riêng (`mc1_mount`) **không bị đuổi khỏi ngựa** |
| **TC-A04** | **Anti-Cheese #2 — Hộp Cobble / Tuyết bột (`inWall`/`freeze`) & Tactical Disengage** | Đặt khối tuyết bột / hộp đá tự nhiên quanh `Riven` khi không có đường ngắm | `Riven` tự phá khối tự nhiên kẹt đầu (không phá block công trình người chơi); nếu bị đánh lén qua khe tường `> 34% HP` mà `hits=0` → kích hoạt rút lui / `DISENGAGE` 1 lần duy nhất không rơi đồ |
| **TC-A05** | **Anti-Cheese #3 — Anti-Magic Milk Cleanse & End Anti-Void Guard** | Cấp `Milk Bucket` cho `Rowan`/`Sylas` + gắn `Poison 10s`; test `Valkyr` rơi xuống `Y < 48` ở The End | Log `MILK_CLEANSE`, xóa sạch hiệu ứng, `milk_bucket -> bucket`; ở The End kích hoạt `VOID_BLINK_SAVE` kéo về đảo an toàn |
| **TC-A06** | **Loot-Balance Guard 3 Chế độ (`FULL` / `BASIC_ONLY` / `NONE`)** | Đẩy bot rơi chết không do player → kiểm tra `MODE NONE`; player chém 60% rồi để môi trường kết liễu → `MODE BASIC_ONLY`; player kết liễu trực tiếp → `MODE FULL` | Đúng tuyệt đối 3 chế độ trong log `KILLED ... MODE ...`; `NONE` không rơi đồ & không trừ danh vọng NPC hiền lành |
| **TC-A07** | **Nemesis Rank-Up & Khai thác Điểm yếu (`fire`/`ranged`/`water`/`crit`/`daylight`)** | Kiểm chứng DB `promote_nemesis` + `/humanai weakness <bot> fire` → gây sát thương lửa | Thăng Rank 1→2, gán 1 trong 5 điểm yếu, cộng sát thương thưởng + hạt hiệu ứng khi đánh đúng điểm yếu, rơi **Nemesis Trophy** khi phục thù |
| **TC-A08** | **Hidden PvP Grudge & Hysteresis theo Tính cách** | Mô phỏng chuỗi sự kiện `fair_duel`, `cheese`, `pay_toll` trên `Kaelen` (danh dự), `Garrett` (tham tiền), `Riven` (thù dai) ở 2 trạng thái Friendly vs Blood Feud | `Kaelen` giảm grudge khi thua sòng phẳng & nổ grudge khi bị cheese; `Garrett` giảm mạnh grudge khi nộp phí; Hysteresis nén tốc độ nguôi ở Blood Feud (`0.35x`) và nén tốc độ tăng thù ở Friendly (`0.35x–0.55x`) |

### Suite B — Spawn Công Bằng (Per-NPC Timers) & 5 NPC Biome

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **TC-B01** | **Anti-Starvation Fair Spawn Simulation (100 lần quay)** | Chạy mô phỏng 100 đợt spawn với 2 Nemesis đang active trên 10+ NPC Overworld | Nemesis **không bao giờ xuất hiện 2 lần liên tiếp**, tỷ lệ Nemesis giữ quanh `~25–35%` (không nuốt sóng), 100% NPC thường đều được luân phiên nhờ cooldown riêng `40m`/`30m` & Starvation Bonus `1.0x–2.4x` |
| **TC-B02** | **Đọc Biome chính xác (`/humanai biome`)** | Kiểm tra lệnh `humanai biome <Name>` cả hoa lẫn thường ở các tọa độ Plains / Desert / Ocean | Trả đúng chuẩn `BIOME minecraft:<biome_id>`, không phân biệt chữ hoa/thường |
| **TC-B03** | **Desert Cavalry (`Zahir` cưỡi Lạc đà `minecraft:camel`)** | Triệu hồi `Zahir` + lạc đà `Sirocco`, gắn `/humanai mount`, kiểm tra `RootVehicle` & detach | `RootVehicle.Entity.id == "minecraft:camel"`, có yên, tự biến mất 100% (`0` drop) khi detach/chết |
| **TC-B04** | **Ocean Raider (`Thalassa`) & 3 Biome NPC còn lại (`Bjorn`, `Kiana`, `Sylas`)** | Xác nhận YAML, personality, trang bị (`Trident`, `Turtle Helmet`, `Frost Walker`, `Tipped Poison Arrows`, `Splash Poison + Milk`) nạp sạch `personas=36` | Zero lỗi cú pháp/equipment trên MC `26.4.1`, `Thalassa` có `allow_water_spawn` & `water_breathing` |

### Suite C — Tương Tác NPC ↔ NPC & World Events

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **TC-C01** | **Faction Skirmish (NPC Chính nghĩa vs Outlaw)** | Cho `Rowan` / `Vanguard` và `Garrett` / `Corvus` giao tranh trực tiếp qua `/humanai duel` | Hai phe thật sự chiến đấu 20 TPS (kiếm/cung/thương/trident), không kẹt stance, xuất `MATCH_REPORT` khi kết thúc |
| **TC-C02** | **3 World Events Xoay vòng** | Kiểm tra logic `merchant_ambush`, `grand_caravan`, `crimson_hunt` theo `daytime` & thưởng Crimson Hunt (2 Diamond + 8 Emerald) / Action Bar Rep HUD | Ban đêm kích `crimson_hunt`, ban ngày luân phiên `grand_caravan` & `merchant_ambush`; hoàn thành cộng đúng Rep + Favor + Action Bar |
| **TC-C03** | **Day/Night Routines & Banter** | Xác minh chuyển pha `dawn` / `dusk` trong `_tick_day_night_routines` | Phát thoại đúng pha cho Thương nhân & Đồng minh, không spam lặp trong cùng pha |

### Suite D — Thần Hộ Mệnh (`Seraph Aetherion` v3.9)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **TC-D01** | **God Hover & Smooth Follow (`godhover`)** | Triệu hồi `Aetherion` bay quanh `GodTester`, dịch chuyển player đi `19m` | `NoGravity: 1b`, `abilities.flying: 1b`, bay lơ lửng ngang tầm mắt và tự lướt theo player |
| **TC-D02** | **Locate MC 26.4.1 + 20 TPS Guidance of Grace (`godtrail`)** | Chạy `locate structure village_plains` + `humanai godtrail` | Regex khớp `[x, ~, z] (N blocks away)`, log `GOD_TRAIL`, sóng hạt vàng chạy mượt 14s + la bàn Action Bar |
| **TC-D03** | **Mend Spark (`+35%` độ bền)** | Gắn kiếm Kim cương `damage=1000`, chạy `humanai mend <p> 0.35` | Hồi chính xác `+546` → `damage=454`, log `GOD_MEND` |
| **TC-D04** | **Astral Recall & Tether Guardrails** | Test `humanai recall`, kiểm tra chặn combat `15s`, chặn vượt End barrier, kiểm tra xác nhận `accept` & phạt Exhaustion | Dịch chuyển đúng respawn point (`GOD_RECALL`), áp đúng `hunger`/`weakness`/`nausea` |
| **TC-D05** | **Divine Favor, Offerings & 13 Kịch bản Song ngữ Offline** | Chạy 13 câu hỏi Anh/Việt qua `_god_fallback` + kiểm tra mốc Favor (`-25` Forsaken → `65` Radiant Chosen) | **13/13 PASS 100%**, Forsaken bị khóa ban phước tới khi `absolution`/`tribute` |

### Suite E — Thợ Xây Hội Hoàng Gia (`Bram` v4.0)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **TC-E01** | **Thuê Thợ xây từ `Master Cedric` & Scale Giá theo Block/Tier/Thân mật** | Kiểm tra fallback & tool `hire_builder` trên `Cedric` + công thức `_compute_builder_fee` với 3 tier (`apprentice`/`journeyman`/`grandmaster`) và mức trust `0 / 10 / 20 / 40` | Giá scale tuyến tính theo số block + tốc độ tier (`24t / 12t / 5t`), giảm đúng `-10% / -20% / -30%` theo thân mật với Cedric |
| **TC-E02** | **Flatten & Clear (Dọn & San phẳng Khu vực)** | Đặt mô hình gò đất + hố lõm trên vùng `5x5`, đánh dấu `box` & chạy `builder start Bram <owner> flatten grandmaster none` | Xóa sạch block trên mặt sàn `floorY`, lấp đầy hố bằng đất tái sử dụng, phát `BUILDER_DONE` |
| **TC-E03** | **Blueprint Watchtower (10 block cao) + Leo Giàn Giáo (`SCAFFOLDING`) + Tiêu thụ Vật liệu Thật** | Chuẩn bị đủ vật liệu trong Rương tiếp tế cạnh khu xây, chạy `builder start Bram <owner> blueprint grandmaster watchtower` | Tiêu thụ thật vật liệu từ Rương; khi gặp tầng cao (`Y + 4..9`) tự đặt **`minecraft:scaffolding`** (`BUILDER_SCAFFOLD`) leo lên xây; **dọn sạch 100% giàn giáo tạm** khi xong (`BUILDER_DONE`); nếu thiếu vật liệu → tự `BUILDER_PAUSED` (không đẻ block miễn phí!) |
| **TC-E04** | **Move Existing Structure (Di chuyển Công trình Có sẵn)** | Đánh dấu khối công trình có sẵn `[pos1..pos2]`, đặt `dest` cách 8 block, chạy `builder start Bram <owner> move grandmaster none` | Tháo dỡ nguồn từ trên xuống, xây dựng lại nguyên vẹn từng block ở đích từ dưới lên; **từ chối nếu còn rương chứa đồ** (`ERR protected_container`) |
| **TC-E05** | **Bất tử (Immortality), Chống Kẹt & Tự Đánh Mob** | Thả `Zombie` sát `Bram` khi đang làm việc + gây sát thương `30 dmg` vào `Bram` | `Bram` bất tử (`HP = max`, `Invulnerable: 1b`), chủ động quay lại đánh chết `Zombie`, sau đó tiếp tục xây nốt công trình |

### Suite F — Kinh Tế, Đồng Minh & Khả Năng Chịu Lỗi Offline

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **TC-F01** | **4 Vai trò Đồng minh thuê qua `Captain Thorne`** | Kiểm tra keyword routing cho `sera`, `finn`, `elara`, `garrick` + giới hạn `1/player`, `2/server` | Thuê đúng vai trò, `Garrick` có ngựa giáp sắt, `Elara` có 6 Healing + 4 Swiftness |
| **TC-F02** | **Mythic Trade Rep Gate & Anti-Chat-Trust-Farm** | Kiểm tra `min_rep >= 40` (`15%/ngày`) & trần `+3 trust / 10m` qua chat | Không thể mua Mythic khi `Rep < 40`; chat liên tục không thể farm trust vô hạn |
| **TC-F03** | **Hiệu năng Server (MSPT) dưới tải cao** | Đo `/tick query` trong lúc chạy đồng thời PvP + Thú cưỡi + Builder đang xây + Guidance of Grace | `Average MSPT < 25ms` (`20.0 TPS` ổn định), `0` lỗi Exception trong `latest.log` |

### Suite G — Thông Báo, Combat Bark & Sổ Nhiệm Vụ Aldric (Phase `HT`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **HT-1..HT-5** | **Catalog `messages.yaml`, ngôn ngữ EN/VI, ngắn gọn ≤ 90 ký tự, gộp actionbar, `!guide` ≤ 8 dòng** | `tests/test_phase_ht_messages.py` | Không chỉ số nội bộ/ALL-CAPS, đủ EN/VI, Nemesis kill ≤ 2 dòng |
| **HT-6..HT-10** | **Rate limit Combat Bark (20s NPC / 60s code / 12s squad / 10s chat quiet / AFK), fallback 40..64m, `COMBAT_SNAPSHOT` 60s** | `HtCombatBarkPolicyTest` + `tests/test_phase_ht_barks.py` + `scripts/test-phase-ht.py` (guard fake player) | Đạt mọi giới hạn; live test trên `EntityPlayerMPFake` phát 0 cue/snapshot |
| **HT-11** | **Duyệt giọng văn & nhịp nói trên client thật** | Chủ dự án đánh 3 trận thật | **chưa chạy** (chờ chủ dự án) |
| **HT-12..HT-16** | **Pre-draft LLM cô lập, 3 lối đánh, chống injection, không ngắt mạch, validation & trần 4 lần/10m** | `tests/test_phase_ht_bark_llm.py` | Không lọt chat/memory vào prompt bark; câu lỗi bị loại; không trip circuit |
| **HT-17..HT-27** | **Sổ `!quests` riêng tư, thư quạ bền vững, đếm live, bỏ nhiệm vụ 30s confirm + CD 30m, 100 race song song, 30 câu EN/VI, `quest_guides.yaml`** | `tests/test_phase_ht_quests.py` | Đạt 100% (0 double reward, 0 mất đồ, không lộ tọa độ PvP) |

### Suite H — Nền Thợ Làm Thuê (`H0`: `NpcNavigator`, `ItemEscrow`, `WorkerContractManager`, `SaveGuard`, Skins)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **H0-MIXIN** | **3 Mixin nạp sạch trên MC `26.4.1`** | `scripts/test-phase-h0.py` (`MIXIN-ZERO-ERR`) | `0` lỗi Mixin (`ChunkMapSaveGuardMixin`, `MobSetTargetMixin`, `PlayerListBroadcastMixin`) |
| **H0-SILENT** | **Ẩn thông báo vào/ra của thợ đã đăng ký** | `SILENT-JOINLEAVE` | `0` dòng `joined the game` / `left the game` |
| **H0-T2** | **Creeper trên nền đất (Hard) bỏ qua thợ** | `T2-CREEPER-SAFE` | `HP=20.0`, `abilities.invulnerable=1b`, Creeper còn sống & không nổ |
| **H0-T3** | **Reset `Stats.TIME_SINCE_REST` & `0` Phantom** | `T3-NO-PHANTOMS` (đọc `players/stats/<uuid>.json`) | `play_time >= 400`, `0 <= time_since_rest <= 250`, `0` Phantom |
| **H0-NAV** | **Vượt cổng rào, sông 4 block, hố 4m, vách thang 6m** | `NAV-OBSTACLES` (`humanai merchantwalk`) | Tới đích `<= 6.5m`, cổng đóng lại, `0` `mc1_mount` sót lại |
| **H0-PAY** | **Trừ lương 1 Emerald/tick + `SaveGuard` qua `SIGKILL` (không `save-all`)** | `PAYCHEST-SIGKILL` (chờ 15s rồi `SIGKILL`) | `drift <= 1` (`chest + wages == baseline`) sau restart |
| **H0-PAUSE** | **Pause server khi trống (`PAUSE_WHEN_EMPTY_SECONDS=20`)** | `EMPTY-PAUSE` | Log có `Server empty for 20 seconds, pausing` |
| **H0-BENCH** | **Benchmark MSPT/RAM với 5 người + 0/3/6 thợ + 2 đồng đội** | `MSPT-RAM-BENCH` | `MSPT < 45ms`, ghi số RAM thực để chốt `AI_WORKER_MAX_ONLINE` |
| **H0-SKINS** | **47 skin ký Mojang bất biến (36 cũ + 11 thợ mới)** | `test_pinned_skins.py` + duyệt ảnh `skin-candidates/` | 47 URL duy nhất, PNG hợp lệ, 10x preseed không gọi HTTP |

### Suite I — Thợ Thủ Kho `Mira` / `Isolde` (`H1`, `AI_WORKER_MIRA=false`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **H1-BENCH50** | **50 kho ngẫu nhiên: quãng đường & bảo toàn component** | `H1MiraPlannerTest` | `50/50` kho `<=` 1-by-1, giảm trung bình `>= 50%`, `100%` bảo toàn |
| **H1-CLEAN** | **Kho đã gọn không chuyển gì, không trừ tiền** | `scripts/test-phase-h1.py` (`H1-CLEAN-NOCHARGE`) | `moved=0`, `wages=0`, `pay_after=64`, `hasWork=false` |
| **H1-WH40** | **40+ rương, 1.000 stack hỗn hợp + ItemFrame + Bundle + biển EN/VI** | `H1-40CHEST-1000STACKS` | `<= 12.000` tick, trùng `hash` SHA-256 item+component, `wages == ceil(moved/54)`, rương không nhãn/Ender/Hopper/Lò nguyên vẹn |
| **H1-500** | **Quét chia lát 500 rương** | `H1-500CHEST-SCAN-MSPT` | `delta_mspt <= 5.0 ms` |
| **H1-CONC** | **Chèn/rút đồ đồng thời khi Mira đang sắp xếp** | `H1-CONCURRENT-PLAYER-OPS` | `items_after == before + added - removed` |
| **H1-DEST** | **Rương linh tinh sát rương chung, rương đá gần đầy, biển thường `Phòng chung`, đồ bỏ thêm sau khi xong** | `H1-DESTINATIONS` | Đúng rương đã lập, `moved=3`, `wages=1`, đồ mới được dọn trong 60 giây game |
| **H1-CRASH** | **Crash giữa lúc cầm `escrow > 0` (chờ 15s, không `save-all`, `SIGKILL`)** | `H1-SIGKILL-CONSERVATION` | Trùng `hash` SHA-256 + `pay_drift <= 1` |

### Suite J — Thợ Nông Trại & Chăn Nuôi `Tomas` / `Alder` (`H2`, `AI_WORKER_TOMAS=false`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **H2-POLICY** | **Giới hạn 8 ruộng `64×16×64` / `64` chunk, dự trữ hạt, trần chuồng `24`, đánh thức `64` cây / `30%`, ngủ yên khi server trống** | `H2TomasPolicyTest` | Toàn bộ assertions PASS |
| **H2-MIXIN** | **4 Mixin nạp sạch trên MC `26.4.1` (gồm `FarmlandTrampleMixin`)** | `scripts/test-phase-h2.py` (`H2-MIXIN-ZERO-ERR`) | `0` lỗi Mixin |
| **H2-CROPS** | **16 loại cây + ruộng `500` lúa mì + bể kính tảo bẹ + thả rơi Tomas từ `+3m`** | `H2-ALL-CROPS-ZERO-TRAMPLE` | `trampled=0`, `missing=[]`, `wheat_got=500`, `berry_post_age1=PASS`, `wages == ceil(harvested/128)` |
| **H2-OFFLINE** | **0 người chơi thật online, cây lớn và `WORKER_WAKE` gọi Tomas vào gặt** | `H2-OFFLINE-3DAYS` | `wake_seen=true`, `wheat_got >= 40`, đồ vào đúng rương nông sản |
| **H2-FULL** | **Rương nông sản đầy** | `H2-FULL-CHEST-NO-DROP` | `paused=true`, `reason=produce_full`, `0` vật phẩm rơi đất |
| **H2-ANIMALS** | **Cho thú ăn opt-in & trần `24` con/loài trong chuồng có rào** | `H2-ANIMAL-OPTIN-AND-CAP24` | Tắt -> `0` ăn; `24` con -> `0` ăn; `4` con -> lai tạo bình thường |
| **H2-CHUNKS** | **Nhả ép chunk khi dừng, `releaseall`, hoặc hết tiền (`unpaid`)** | `H2-CHUNK-CLEANUP` | `forcedcount == 0` ở cả 3 nhánh (gồm hợp đồng hết tiền), chunk admin ép vẫn còn (`admin_kept=true`) |
| **H2-CRASH** | **Crash giữa vụ (`625` cây, chờ 15s không `save-all`, `SIGKILL`)** | `H2-SIGKILL-CONSERVATION` | `pay_drift <= 1`, hợp đồng còn nguyên, `forced_after == 0` |

### Suite K — Người Môi Giới `Odette` / `Lucan` (`HO`, `AI_WORKER_ODETTE=false`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **HO-POLICY** | **10.000 giao dịch ngẫu nhiên qua 5 bậc, HO-19 miễn phí 64E, HO-1..HO-12, `clampModifiedCostCount`, `shouldLogoutOnStop`** | `HoOdettePolicyTest` | `10.084` assertions PASS, lệch phí `< 1.0` Emerald mỗi bậc |
| **HO-MIXIN** | **7 Mixin nạp sạch trên MC `26.4.1` (gồm `VillagerTradeMixin`, `AbstractVillagerTradeMixin`, `MobSpawnReasonMixin`)** | `scripts/test-phase-ho.py` (`HO-MIXIN-ZERO-ERR`) | `0` lỗi Mixin |
| **HO-1** | **200 lần kiểm khi chưa từng giao dịch dân làng thật (+ có merchant mod)** | `HO-1-NO-ENCOUNTER` | `enc_count == 0` |
| **HO-2-3** | **Tự gặp tại cả sảnh giao dịch (`>= 3` dân làng có nghề trong `16m`) lẫn làng (`>= 5` giường chiếm trong `48m` qua `h.is(PoiTypes.HOME)`), cooldown từ chối/bỏ qua** | `HO-2-3-ENCOUNTER-COOLDOWNS` | Nêu đúng `fee=30 cap=32 tier=1`; cả 2 cooldown trả `cd=false` |
| **HO-4-5-9-10-12-13** | **Bán khớp vanilla, giảm giá chữa Zombie Villager khi chủ offline (`specialPrice` hoàn về `0`), `0` orb XP, XP dân làng tăng, bỏ qua giao dịch mua & đồ enchant/đổi tên/shulker/giữ chỗ & dân làng hết lượt** | `HO-4-5-9-10-12-13-PARITY-GUARDS` | `slot0_left=16`, `emerald=1`, `bread=0`, `xp_orbs=Test failed`, `v_spec=0`, `v_oos_uses=12`, `sword/shulker/renamed` nguyên vẹn |
| **HO-7-8** | **Trần ngày game `24.000` tick (`time add` không đặt lại trần; `tick sprint` qua mốc đặt lại); bậc 5 không trần (`cap=0`)** | `HO-7-8-DAILY-CAP` | Dừng tại `32`, giữ `32` sau `time add 14000`, reset sau `gt=24275` |
| **HO-14-15-16-19** | **Cờ tắt chặn tự gặp; `MobSpawnReasonMixin` gắn `mc1_from_spawner` trên spawner thật; quái spawner `0` tiến độ / quái thường `+1`; `completequest` trùng + restart cộng đúng 1 lần; bậc 5 thưởng `64` Emerald miễn phí** | `HO-14-15-16-19-FLAG-QUEST-T5` | `spawner_tag_seen=true`, `prog: 0→1`, `feeFree=64` sau 3 lần gọi + restart |
| **HO-11** | **Crash giữa lúc bán (`wheat_sold_pre > 0`, chờ `15s` không `save-all`, `SIGKILL`)** | `HO-11-SIGKILL` | `em_after <= wheat_sold_after`, không tạo Emerald khống |

### Suite L — Thợ Đào Hầm `Dorin` / `Brokk` (`H3`, `AI_WORKER_DORIN=false`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **H3-POLICY** | **Chiều dài tối đa `1.024`, phí `128` khối/E, sổ tín dụng quặng `16/8/1`, chuỗi `Y 64→-54 + 500m`, đuốc mỗi `8` bước, mạch quặng `<=32 / <=6m`, ngưỡng trả cuốc `< 5%`, chất lỏng/cát sỏi** | `H3DorinPolicyTest` | `80/80` assertions PASS |
| **H3-MIXIN** | **7 Mixin nạp sạch trên MC `26.4.1`** | `scripts/test-phase-h3.py` (`H3-MIXIN-ZERO-ERR`) | `0` lỗi Mixin |
| **H3-CONS** | **Đào hầm đá `40` bước `2×3` (`240` khối, `discardcobble=false`)** | `H3-ITEM-CONSERVATION` | `cobble_out + escrow + (built - torches) == mined` (`240==240`), `wages=2`, `torches=5` |
| **H3-500M** | **Cầu thang `Y 64 → Y -54` + hầm ngang `500` khối `2×3` qua túi nước, túi lava, hang trống (sàn + tường + trần), cột sỏi trần** | `H3-STAIRS-AND-500M-HAZARDS` | `618/618`, `0` nước/lava trong hầm, cầu thang đủ bề rộng, cầu hang + cả 2 lan can `cobblestone_wall`, đỡ trần sỏi, đuốc đúng nhịp |
| **H3-ORES** | **Quặng opt-out (`mineores=false`) và opt-in (`mineores=true`)** | `H3-ORES-OPTOUT-AND-OPTIN` | Tắt -> `0` quặng/phí; Bật -> `oreC=1, oreM=1, oreR=1`, `oreWages=3`, lấp cobblestone |
| **H3-STOP-PICK** | **Dừng trước khối nhà người chơi (`oak_planks`, `chest`); trả cuốc Kim cương `< 5%` độ bền** | `H3-PLAYER-BUILT-STOP-AND-PICKAXE` | `paused=true, reason=obstacle:player_built`, khối nguyên vẹn; `pickRet >= 1`, cuốc về rương vật tư ở `damage=1483/1561` |
| **H3-CRASH** | **Restart giữa chừng + chờ `15s` (không `save-all`) `SIGKILL`** | `H3-RESTART-AND-SIGKILL` | `pay_drift <= 1`, không nhân bản đồ, `dorinActivePick` được lưu |

### Suite M — Trinh Sát & Vẽ Bản Đồ `Kestrel` / `Wren` (`H4`, `AI_WORKER_KESTREL=false`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **H4-POLICY** | **`5` dịch vụ, mở khóa thành tựu/độ thân, dimension mapping, `5/9/30 m/s` kẹp `[180s, 1200s]`, sai số SHA-256 cố định `±150m`, hoàn `paid - 1`, giới hạn `locate` `60s`, tạm dừng `>40` MSPT, chờ `>24m`, blink tiến độ `120` tick** | `H4KestrelPolicyTest` | `72/72` assertions PASS |
| **H4-PY** | **Bilingual intents, log parser, khóa 0 thu tiền, hoàn tiền khi `locate_cooldown`, mở khóa bằng `affinity`, fail-closed khi RCON lỗi, God chỉ định vị biome/làng khi cờ bật** | `tests/test_phase_h4_kestrel.py` | `11/11` OK, `pyflakes` sạch |
| **H4-MIXIN** | **7 Mixin nạp sạch; `flag=false` chặn `dispatch`** | `scripts/test-phase-h4.py` (`H4-MIXIN-ZERO-ERR`) | `0` lỗi Mixin, trả `ERR flag_off` |
| **H4-LOCKED** | **Mục tiêu khóa (`end_city`, `hasAdv=false`, `aff=0`) bị từ chối, `0` chuyến** | `H4-LOCKED-ZERO-CHARGE` | `ERR locked ...`, `KESTREL_COUNT=0` |
| **H4-HINT-10X** | **Dò tin cùng công trình `10` lần liên tiếp** | `H4-HINT-10X-DETERMINISTIC` | `10/10` trả cùng `(dir, dist)`, bội số `100`, không lộ tọa độ |
| **H4-RESTART** | **Restart server giữa chuyến còn `readyAt` tương lai** | `H4-RESTART-PERSIST` | Giữ nguyên bản ghi trong `mc1_kestrel_trips.dat`, trả `delivered=true` |
| **H4-TREASURE** | **Bản đồ kho báu thật (`minecraft:buried_treasure`)** | `H4-TREASURE-MAP-REAL-LOOT` | Có `filled_map` dấu `RED_X`, rương thật giữ nguyên `LootTable` |
| **H4-MAPFILL** | **Vẽ bản đồ `256×256` có giới hạn tốc độ** | `H4-MAP-FILL-THROTTLED` | Sau `4s` ở `20 TPS`: `1 <= cursor <= 14`; đạt `256/256` và nhận `filled_map` |
| **H4-REFUND** | **Không tìm thấy công trình (`paid=4`)** | `H4-NOT-FOUND-REFUND` | Hoàn đúng `3` Emerald (`paid - 1`) |
| **H4-MOUNT** | **Thú cưỡi `mc1_kestrel_mount` được bảo vệ** | `H4-MOUNT-PROTECTED` | `Invulnerable:1b`, `/kill` xóa sạch không rơi đồ |
| **H4-GUIDE** | **Chờ khi chủ tụt `>24m` + dẫn đường `5× 2.000` khối qua đa địa hình** | `H4-GUIDE-5X-2000M-AND-WAIT` | Đứng yên (`<=2.5m`) khi chủ cách `35m`; `5/5` tới đích, `max_stuck_ticks <= 200` và `max_no_prog_ticks <= 200` |

### Suite N — Đồng Đội Chiến Đấu v2 (`H5`, `AI_COMPANION_V2=false`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **H5-POLICY** | **Hạng `recruit`/`veteran`/`elite` (`8/16/32E`, giảm `25%` khi `wild_rangers >= 15`), trần trang bị bậc `5`, sổ trả trước, chấm điểm ô `12m` cho `4` vai trò, né vực/lava/creeper, chặn bắn đồng minh `3D LOS`, mô phỏng `200` trận mỗi hạng** | `H5CompanionPolicyTest` | `41/41` assertions PASS; tỉ lệ thắng tăng theo hạng và `elite <= 60.0%` khi chủ đứng yên |
| **H5-PY** | **Bộ phân tích hạng/số lượt gia hạn EN/VI, trần `2` (tắt cờ) vs `4` (bật cờ), thanh toán bằng Emerald lẫn Emerald Block có thối lẻ, không tự rút tiền túi khi hết hạn, nâng trang bị khi gia hạn, hoàn đủ số dư khi hủy, tạm dừng/khôi phục khi chủ offline & qua soft-reload/khởi động lạnh** | `tests/test_phase_h5_companion.py` | `9/9` OK, `pyflakes` sạch |
| **H5-MIXIN** | **7 Mixin nạp sạch; cờ `companionv2 flag` bật/tắt gọn** | `scripts/test-phase-h5.py` (`H5-MIXIN-ZERO-ERR`) | `0` lỗi Mixin, trả `COMPANIONV2_FLAG=false/true` |
| **H5-FF** | **Chủ đứng chắn thẳng giữa `Finn` (Cung) và Zombie trong `160` tick (đã xóa miễn sát thương `60` tick sau đăng nhập)** | `H5-ZERO-FRIENDLY-FIRE-ARROWS` | `hp_after == hp_before` (`0` mũi tên trúng chủ) |
| **H5-ROLES** | **Tắt tự hồi máu & xóa `saturation`, gây `10` sát thương trước khi triệu hồi `Elara`; sau đó cho `Garrick` tiếp cận cùng Zombie** | `H5-TACTICAL-ROLES-AND-HEAL` | `hp_low <= 10.5`, `hp_healed > hp_low`, `elara_pos.x <= 24.0`, `garrick_pos.x > 20.0` |
| **H5-GEAR** | **Nâng cấp trang bị `Sera` khi gia hạn `2 → 4` và kiểm trần bậc `6 → 5` ở hạng `Elite`** | `H5-GEAR-UPGRADE-AND-CAP` | Có `iron_chestplate`, `diamond_chestplate`, `gear=5`, `netherite_chestplate` + `Protection IV` |
| **H5-LOOT** | **Đồng đội `Sera` hạ `Riven` thù địch; sau đó tiêu diệt `Sera`** | `H5-NO-LOOT-BOOST-AND-NO-DROP` | `MODE` thuộc `{NONE, BASIC_ONLY}` (không `FULL`), `0` vật phẩm rơi sau khi giết `Sera` |
| **H5-FOUR** | **`4` đồng đội (`Sera`, `Finn`, `Elara`, `Garrick`) cùng hoạt động cho `4` chủ riêng** | `H5-FOUR-CONCURRENT-COMPANIONS` | Đủ `4/4` trạng thái `COMPANIONV2` đồng thời |

### Suite O — Thợ Xây `Bram` v2 (`H6`, `BRAM_CONTRACT_V2=false`)

| ID | Kịch bản kiểm thử | Cách thực hiện | Tiêu chí Đạt |
|---|---|---|---|
| **H6-POLICY** | **Trừ báo giá trọn gói (`credit → Emerald lẻ → Emerald Block`), hoàn phí, ngưỡng logout rảnh khi chủ offline (`40` tick), hạ độ cao tiếp cận mái cao, cổng leo giàn giáo (`hDist <= 4.5 && vDiff > 3.2`), điều kiện `BUILDER_NAV_BLINK`** | `H6BramPolicyTest` | `33/33` assertions PASS |
| **H6-PY** | **Tắt cờ giữ hợp đồng `30` phút cũ; bật cờ tạo hợp đồng không thời hạn + rương lương; trừ rương lương trước rồi mới trừ túi (có hoàn tiền khi start lỗi); chuyển đổi `active_builders` đúng `1` lần sống qua restart lạnh; tự triệu hồi khi chat `@bram` lúc rảnh & gửi tóm tắt `BUILDER_DONE` khi chủ vào lại** | `tests/test_phase_h6_bram.py` | `6/6` OK, `pyflakes` sạch |
| **H6-MIXIN** | **7 Mixin nạp sạch; cờ `builder flag` bật/tắt gọn** | `scripts/test-phase-h6.py` (`H6-MIXIN-ZERO-ERR`) | `0` lỗi Mixin, trả `BRAM_V2_FLAG=false/true` |
| **H6-PAYBOX** | **Rương lương có `2` Emerald Block (`18E`), trừ `14E`, kiểm hết rương + còn `credit=4`, từ chối `10E`, hoàn `14E`** | `H6-PAYBOX-FLAT-CHARGE-AND-REFUND` | `PAID fee=14 credit=4`, `ERR insufficient_funds`, `REFUNDED fee=14 credit=18` |
| **H6-NAV-SCAF** | **Xây `watchtower` (`grandmaster`) qua `NpcNavigator` + leo giàn giáo lên `Y+9`** | `H6-NAVIGATOR-AND-SCAFFOLDING` | `IDLE`, có `lantern` ở `Y+9`, `0` giàn giáo sót lại |
| **H6-OFFLINE** | **Ngắt kết nối `OwnerH6` ngay khi bắt đầu `MOVE`, chờ xong rồi chờ rảnh `>40` tick** | `H6-OFFLINE-MOVE-AND-IDLE-LOGOUT` | `src=0`, `dst=initial`, tự logout & ghi `WORKER_IDLE_LOGOUT` |
| **H6-F1-F11** | **Tái kiểm toàn bộ `14` kịch bản `F-1, F-2, F-3, F-4, F-5, F-5b, F-6, F-7, F-7b, F-8, F-9, F-10, F-10b, F-11` trên cùng jar H6 cuối (`BRAM_MOVE_ENABLED=true`, `BRAM_CONTRACT_V2=true`)** | `scripts/test-bram-move-f3.py --base-y -60 --tick-rate 100 --confirm-non-production` | `14/14` **đạt**, `dupe=0, loss=0`, `exit 0` |

---

## 3. Quy Trình Dọn Sạch Bắt Buộc Sau Mọi Đợt Chạy QA
1. Gỡ & xóa toàn bộ bot kiểm thử (`humanai detach`, `humanai builder cancel`, `humanai ungod`, `player <bot> kill`).
2. Xóa toàn bộ thú cưỡi & vật phẩm rơi thử nghiệm (`kill @e[tag=mc1_mount]`, `kill @e[type=minecraft:item,...]`).
3. Hoàn nguyên mọi block đã xây/san phẳng trong khu vực test (hoặc chạy test trong khu vực cách biệt và trả nguyên trạng).
4. Gỡ toàn bộ chunk forceload (`forceload remove ...`) và xác nhận `rcon-cli list` hiển thị `0 of a max of 20 players online` (nếu không có người chơi thật).
