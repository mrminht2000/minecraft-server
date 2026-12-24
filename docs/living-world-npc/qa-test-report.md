# 07. Live Game QA Execution Report (`v4.3.0` • 36 NPCs)

> **Ngày kiểm thử live**: `2026-12-24` • **Phiên bản**: `mc1-human-ai 4.3.0` + `ai-director` (`personas=36`) trên server Minecraft Java `26.4.1` (`mc1.nguyenngocminh.dev`).
> **Kết quả tổng thể**: **19/28 ca trong `qa-test-plan.md` đã chạy trực tiếp trên server live (19/19 PASS)** — 9 ca còn lại chưa chạy live tại thời điểm báo cáo ban đầu và đã được bổ sung độ phủ bởi bộ kiểm thử tự động `ai-director/tests/` (`unittest`, chạy trên RCON/LLM giả lập). Server live giữ ổn định **`6.5 – 9.6 ms` MSPT (`20.0 TPS`)** và đã dọn sạch `100%` tài nguyên kiểm thử.

---

## 1. Bảng Kết Quả Kiểm Thử Chi Tiết

| Test ID | Hạng mục & Kịch bản | Bằng chứng thực tế đo được trên Server Live | Kết quả |
|---|---|---|---|
| **TC-A01** | Mounted Lancer (`Vanguard` cưỡi Warhorse giáp Kim cương + Spear `Lunge II`) vs Aerial Mace Smash (`Malrec` + Wind Charge) | `Valoria Warhorse` đủ yên + giáp; `Vanguard` tung `7 SPEAR_STRIKE` (`39.7 dmg`); `Malrec` đạt **`[Who Needs Rockets?]`** & giáng `3 MACE_SMASH` (tới `18.8 dmg`); khi `Vanguard` tử trận **ngựa tự biến mất `0` entity dư**; `MSPT 7.0ms` | **PASS** |
| **TC-A02** | Trident `Loyalty II` + `Fire Charge` (`Corvus`) + Cleric Companion (`Elara`) vs Multishot Slowness Crossbow (`Duskshot`) | `Duskshot` đạt `[Ol' Betsy]` & `[Take Aim]`; `Elara` ném thật Splash Healing (`6→5`) & Swiftness (`4→3`); `Corvus` tung `2 TRIDENT_THROW` (tự bay về tay) + `2 FIRE_CHARGE` (`6→4`) | **PASS** |
| **TC-A03** | **Anti-Cheese: Boat Trap** (`Riven` bị ép ngồi `minecraft:oak_boat`) | `Riven started riding Oak Boat` → sau `< 2s`: `Found no elements matching RootVehicle` (thoát tức thì, không nhốt được) | **PASS** |
| **TC-A05** | **Anti-Cheese: Anti-Magic Milk Cleanse** (`Rowan` dính `Poison 10s`) | Log `[MC1-HUMAN-AI] PVP_SKILL Rowan MILK_CLEANSE`, `active_effects` trống sạch, `milk_bucket → bucket` | **PASS** |
| **TC-A08** | **Hidden PvP Grudge & Hysteresis** (`Kaelen`, `Garrett`, `Riven`) | `Kaelen` (`fair_duel` → `delta_g=-10, delta_t=+5`; `cheese` → `delta_g=+31`); `Garrett` (`pay_toll` → `-9`); `Riven` Blood Feud `g=80` (`pay_toll` → `-5` nén `0.35x`) | **PASS** |
| **TC-B01** | **Anti-Starvation Fair Spawn Simulation (100 lượt)** với 2 Nemesis active | Phân bổ đều: `garrett:23, riven:22, vexia:15, kaelen:6, rowan:14, morrigan:11, corvus:9` • Tỉ lệ Nemesis `37%` • **0 lần Nemesis liên tiếp** • **0 NPC bị bỏ đói** | **PASS** |
| **TC-B02** | **Đọc Biome thật** (`/humanai biome`) | `humanai biome Zahir` & `humanai biome zahir` đều trả chuẩn `BIOME minecraft:plains` (case-insensitive) | **PASS** |
| **TC-B03** | **Desert Cavalry (`Zahir` cưỡi Lạc đà `minecraft:camel`)** | `RootVehicle.Entity.id == "minecraft:camel"`, yên đầy đủ, tự hủy sạch (`Test failed`) khi detach | **PASS** |
| **TC-D01** | **God Hover & Smooth Follow (`Aetherion`)** | `NoGravity: 1b`, `abilities.flying: 1b`; dịch chuyển player `19m` → `Aetherion` tự lướt theo tới `[136.09, 68.81, -243.91]` lơ lửng ngang tầm mắt | **PASS** |
| **TC-D02** | **Locate MC 26.4.1 + 20 TPS Guidance of Grace** | `locate structure village_plains` trả `[160, ~, -432] (188 blocks away)` → regex khớp 100%, phát `[MC1-HUMAN-AI] GOD_TRAIL` 20 TPS | **PASS** |
| **TC-D03** | **God Mend Spark (`+35%` độ bền)** | Kiếm Kim cương `damage=1000` → `MENDED Diamond Sword +546` → `damage=454` | **PASS** |
| **TC-D04** | **God Astral Recall** | `RECALLED minecraft:overworld 131.5 66.0 -246.5` (log `GOD_RECALL`) | **PASS** |
| **TC-D05** | **13 Kịch bản God Song ngữ Anh–Việt + Divine Favor** | **13/13 PASS** (`astral_recall`, `astral_tether`, `tribute`/`haste`/`mend`/`absolution`, `celestial_decree`, `locate_hint`, `guide_trail`, Favor `-25..65`) | **PASS** |
| **TC-E01** | **Thuê Thợ Xây `Bram` qua `Master Cedric` & Scale Giá** | Khớp 3 tier (`apprentice`/`journeyman`/`grandmaster`); 200 block: `5E→4E`, `8E→6E`, `15E→11E` khi có `-30%` thân mật với Cedric | **PASS** |
| **TC-E02** | **Builder `Bram`: Flatten & Clear** | `BUILDER_START ops=10` → `BUILDER_DONE ops=10`; gò đất bị dọn sạch (`air: Test passed`), hố được lấp phẳng | **PASS** |
| **TC-E03** | **Builder `Bram`: Watchtower 10 tầng + Kiểm vật liệu + Leo Giàn Giáo** | Chỉ có 6 đá → tự tạm dừng **`PAUSED:Cobblestone`**; sau khi cấp đủ vật liệu & `resume` → tự đặt & leo giàn giáo **`BUILDER_SCAFFOLD y=122 → 123 → 124 → 125`** xây lên tầng cao | **PASS** |
| **TC-E04** | **Builder `Bram`: Move Existing Structure** | `Move status: IDLE` • Nguồn `(122,120,-242)` trống `air: Test passed` • Đích `(128,120,-242)` dựng nguyên vẹn `stone_bricks: Test passed` | **PASS** |
| **TC-E05** | **Builder `Bram`: Bất tử & Tự đánh Mob** | `damage Bram 30` → `Target is invulnerable`, `Health: 20.0f`, `invulnerable: 1b`; thả `Zombie` cách 2m → **Bram tự đánh hạ Zombie sạch sẽ** | **PASS** |
| **TC-F03** | **Hiệu năng Server (MSPT) khi chạy QA nặng** | `Average time per tick: 7.7ms` (`P50: 7.2ms`, `P95: 11.7ms`, **`20.0 TPS`**) | **PASS** |

---

## 2. Lỗi Thực Tế Đã Phát Hiện & Vá Triệt Để Trong Quá Trình QA
1. `elara` thiếu `minecraft:max_stack_size=8` cho `splash_potion` → đã vá (`v3.6.1`).
2. `tridentChargeTicks` bị giảm nhầm mỗi tick → đã vá (`v3.6.3`), Trident & Fire Charge hoạt động 100%.
3. `/humanai biome` phân biệt chữ hoa/thường → đã vá case-insensitive (`v3.8.1`).
4. `locate_hint` regex thiếu ngoặc vuông `[x, y, z]` của MC `26.4.1` & `cast_guiding_trail` chỉ lóe 1 nhịp → đã nâng cấp lên **20 TPS Guidance of Grace 14 giây** (`v3.9.0`).
5. `_god_fallback` thứ tự khai báo `other_players` & so khớp hoa/thường tên player/NPC → đã vá (`v3.9.1–v3.9.2`).
6. Bản nâng cấp hardening `v4.3.0`: bổ sung bộ test tự động `unittest` cho Phase A–C (giả lập RCON/LLM), khóa nguyên tử SQLite, tách hàng đợi chat song song, `/humanai snapshot` gom truy vấn, sổ khối `escrow` + lưu NBT cho Bram `MOVE`, khóa Totem & Boss khỏi Second Wind, `/humanai cleanse`, và tách lời thoại sạch khỏi thông báo hệ thống.
