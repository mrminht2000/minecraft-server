# 07. Live Game QA Execution Report (`v4.3.0` • 36 NPCs)

## Air-support visual follow-up — local review candidate (2026-12-30)

**V1 review correction:** the original25-direction physical projection gate missed ordinary steep aim (50°/30°,60°/60°). A session-scoped, pilot-first-person cutaway now clips only gun/mount native quads to the bottom10% of the viewport, leaving observer geometry and all muzzle/ray positions unchanged. 7,920 expanded projection cases pass, plus actual transformed extractor/state/full DisplayRenderer.submit tests, UV/surface invariance and five scope controls. Some steep angles show no gun; the cut edge is an intentional presentation tradeoff requiring live subjective QA. Original geometry and upper70% baseline assertion retained; no aim restrictions or relaxed assertions.

Based on current main `06e3397`, preserving the fighter update. User video confirmed checkerboard helicopter materials and severe gun occlusion. Native 26.4.1 atlas reproduction found **10 existing PNG resources but zero atlas sprites**; the item-atlas extension now resolves/decodes all **10 materials across 810 model faces**. Companion **1.0.1** checks actual loaded sprites and advertises capability version 2, rejecting old companions/stale packs.

The physical gun/mount are lower and smaller; muzzle ray/particles share the actual scaled 0.90-block length. Native before/after projection checks cover 25 ordinary aim directions at FOV70/16:9/96-block target; upper **73%** remains clear, with a small gun top at the bottom at 20-degree downward aim. Updated observer previews retain coherent mount attachment.

Native local-player teleports reset both current/previous positions, bypassing usual camera interpolation. The new **render-only**, local-first-person hook bounds lag to 0.35 blocks and leaves all authoritative state/ACK logic untouched. A synthetic 20Hz orbit/60fps rendering trace reduces maximum frame step from **0.314 to 0.144 blocks**; transformed-hook active/inactive/third-person/reset/discontinuity checks pass. Reduced visual rotor/barrel angular steps address temporal aliasing; no bandwidth cause or perfect live smoothness is claimed.

**Targeted verification:** 42 Java mains; four asset/packaging tests; native atlas/projection/camera tests; all six earlier review boundaries; server/client builds, deterministic companion rebuild, source/JAR and resource-pack checks. No production Python changes or repeat of its unchanged full suite. No world/login/EULA, live restart or push in this phase. Real gameplay at other FOV/aspect/steep aim, variable network timing, shaders/culling and actual pack reload remain staging checks.

## Optional air-support local verification — 2026-12-30

This is **not live-world QA**. The feature has 42 passing Java test mains (39 baseline + policy/wire/persistence tests), 3 passing asset/packaging tests, 2 passing dedicated Python help tests and 7 existing message/help tests. Both components compile for Java 25 against exact Minecraft 26.4.1/Fabric artifacts. Isolated Fabric pre-launch checks applied all new server/client mixin targets and registered the actual feature entrypoints, then exited before any world/login/EULA. All six models pass Minecraft 26.4.1's own cuboid deserializer. Resource ZIP/hash and deterministic companion rebuild checks pass.

Independent pre-repair full Python discovery completed: 999 tests in 426 seconds, 20 failures and 1 error, all reproduced on base `ef8ea6a`. The separate authorized test-only repair `331e7c8` removes the unused import blocking lint, makes private-ownership fixture modes explicit, preserves explicit shared-mode tests and adds clean-process coverage that the production default remains shared. **Post-repair full discovery: 1,000 tests PASS in 600.477 seconds**, with `MC1_PLAY_TOGETHER` unset; full `pyflakes ai-director/src ai-director/tests` passes. No production Python, shared default, workflow gate or assertions were relaxed. Local Python is 3.14.7; remote Python-3.12 CI has not run. First-person smoothness, all world recovery transitions, third-party QoL/shader compatibility and multiplayer protection behavior still require the authorized in-game matrix in [Air Support](air-support.md). Offline previews consume captured native item-submission matrices, not screenshots of gameplay.

Review corrections R1–R6: renderer Y-pi compensation; transformed-order payload guard; shared movement guard preserving teleport acknowledgements; idempotent batched heartbeats; same-token watchdog sequence retention; verified/forced player-file read-back before recovery deletion. The no-world boundary harness passes actual Fabric/Carpet side-effect controls, full ACK bookkeeping/anchor/look, client/server sequence recovery, a real swallowed filesystem save failure, and 240 native render-coordinate checks. Test-only shells/receiver replacement are not real-world lifecycle validation.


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

---

## 3. Báo Cáo Phase `HT` (`feat/phase-h` • Jar SHA-256 `acf20ff9cd8a1f30ac713137a6a8e940703876728f09b282b1328967d3453258`)

- **Commit range:** `7cd7451` (`HT.1`/`HT.2`/`HT.5`) → `980bc5d` (`HT.3`/`HT.4` Java) → `f96a5ca` (`HT.3` Python) → `14c2845` (`HT.4` LLM) → `fdb08ac` (`HT.6` Aldric Ledger) → final `HT` jar & smoke harness.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **6/6 suites, 203/203 assertions PASS** (`HtCombatBarkPolicyTest`: 44/44).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `unittest discover -s tests -q`: **189/190 PASS** lần đầu; sửa 1 assertion câu chữ cũ trong `test_phase_g.py:686` (`ascension_cap` đổi sang câu ngắn gọn HT.1) → `test_phase_g` **17/17 OK** (tổng **190/190 PASS**).
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-ht.py`, `127.0.0.1:25597`, `--cpus=2`, `4g`, không nối `dokploy-network`):**
  - `HT-LIVE-SMOKE`: **PASS** (`init=True`, `notechat='OK'`, `SNAPSHOT page=1/1 mspt=10.38`, `squad=sqht target=HtTarget`).
  - `HT-FAKE-GUARD`: `cues=[]`, `snaps=0`, `ticks_elapsed=240`, `0` lỗi mod (chỉ có 404 authlib profile lookup của Carpet cho tên bot `httarget`/`htbot1`, đã bỏ qua trong bộ lọc sau lần chạy).
  - *Lưu ý minh bạch:* `tickCombatBarksAndSnapshot` và `isPlayerAfkForBark` cố tình chặn `EntityPlayerMPFake` để bot không tự sủa nhau; vì vậy kiểm tra thời gian thật với client người chơi thật của `HT-6/7/8/10` dựa trên unit test `HtCombatBarkPolicyTest` (44/44) + xác nhận chung với **`HT-11` (`chưa chạy` — chờ chủ dự án đánh 3 trận client thật)**.
- **Mẫu câu `HT-12` (stubbed draft validator test trong `test_phase_ht_bark_llm.py`):**
  - `KITED`: `"Still reaching for that bow?"`
  - `SHIELDED`: `"Wood again? Come trade blows!"`
  - `FLEEING`: `"Running off after one arrow?"`
- **Container production:** cả 6 container (`ai-director-1`, `backup-1`, `limbo-1`, `mc-1`, `ninerouter-1`, `proxy-1`) giữ nguyên `restarts=0` và `StartedAt` không đổi.

---

## 4. Báo Cáo `H0.1` — Kiểm Chứng Bytecode & Live Probe `T1`–`T4` (MC `26.4.1`)

Chạy trên server cô lập `/home/ubuntu/mc1-h0-probe` (`127.0.0.1:25598`, `--cpus=2`, `4g`, flat world, `VIEW_DISTANCE=6`, `SIMULATION_DISTANCE=6`, đã dọn sạch) bằng [scripts/test-phase-h0-probes.py](../../scripts/test-phase-h0-probes.py) kết hợp đọc bytecode `server-26.4.1.jar`.

| Mã | Kết quả | Bằng chứng đo trực tiếp | Quyết định thiết kế |
|---|---|---|---|
| **T1** | **ĐẠT (`true`)** | `online=0`, `forceload add 2000 2000`, `random_tick_speed=300`, sau `213` tick: `wheat[age=0] -> age=2` (`forEachBlockTickingChunk` gọi `tickChunk` độc lập với người chơi) | Chunk `setChunkForced` vẫn lớn cây khi không có người chơi gần (miễn server chưa pause theo `PAUSE_WHEN_EMPTY_SECONDS`) |
| **T2** | **Cần mixin phòng thủ** | Bytecode `Player.canBeSeenAsEnemy()` kiểm `!getAbilities().invulnerable && super.canBeSeenAsEnemy()`; probe `humanai god ProbeInv` giữ `0b/0b` và Creeper biến mất ở cả control lẫn test (`floor_damaged=false`, `hp=20.0f` — kết luận live chưa đủ chặt) | Đặt **cả** `setInvulnerable(true)` lẫn `getAbilities().invulnerable = true`, **và** thêm `MobSetTargetMixin` chặn mọi mob nhắm vào thợ; kiểm lại live với Creeper trên nền đất ở nghiệm thu H0 |
| **T3** | **CÓ gọi Phantom (`true`)** | Bytecode `PhantomSpawner.tick` lặp toàn bộ `level.players()` (không lọc fake player), kiểm `Stats.CUSTOM.TIME_SINCE_REST >= 72000`; probe đo `ProbeAwake` tăng `1 -> 126` sau `125` tick | Worker bắt buộc reset `Stats.TIME_SINCE_REST` về `0` định kỳ mỗi `200` tick |
| **T4** | **Đo xong + có thể giảm viewDistance** | `0` bot: `0.8ms`, `1.769GiB` • `3` bot (`300m` cách nhau): `5.2ms`, `1.835GiB` (`+66MiB`) • `6` bot: `10.4ms`, `1.888GiB` (`+119MiB`, `~20MiB/bot`, `~1.6ms/bot`). `ChunkMap.getPlayerViewDistance` đọc `requestedViewDistance` clamp `[2, serverViewDistance]` | Gọi `updateOptions(ClientInformation viewDistance=2)` khi worker spawn để hạ chunk theo dõi mỗi worker về tối thiểu `2`; giữ trần mặc định `AI_WORKER_MAX_ONLINE=6` |

---

## 5. Báo Cáo Phase `H0` — Nền Thợ Làm Thuê (`feat/phase-h` • Jar SHA-256 `24fd8a1a3276562c0c4dc25c55d0000783d2fe87c9d9cee9370c97d76e214054`)

- **Final H0 Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`271,450` bytes).
- **Commits:** `935091c` (`H0.1`) → `d2eeb18` (`H0.2`) → `cdf273d` (`H0.3`/`H0.4` Java) → `e6b9078` (`H0.5`/`H0.6` Python) → `d0df035`/`9085f84` (`VIEW_DISTANCE_APPLIED`) → `479a87d` (`H0.7` 11 Fantasy skins) → contract ID hyphen fix + final jar & QA harness.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **8/8 suites, 2,320 assertions PASS** (`BuilderJobManagerClassifyTest`: 11, `H0NavigatorPolicyTest`: 48, `H0WorkerPolicyTest`: 2,069, `HpBlinkPolicyTest`: 51, `HpCombatPolicyTest`: 33, `HpGodHoverPolicyTest`: 25, `HpSwimPolicyTest`: 39, `HtCombatBarkPolicyTest`: 44).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `unittest discover -s tests -q`: **200/200 OK**.
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-h0.py`, `127.0.0.1:25599`, `--cpus=2`, `4g`, không nối `dokploy-network`, `PAUSE_WHEN_EMPTY_SECONDS=20`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **MIXIN-ZERO-ERR** | **Đạt** | `errors: []` (`ChunkMapSaveGuardMixin`, `MobSetTargetMixin`, `PlayerListBroadcastMixin` nạp sạch) |
| **SILENT-JOINLEAVE** | **Đạt** | `join_broadcasts_added: 0`, `leave_broadcasts_added: 0` |
| **T2-CREEPER-SAFE** | **Đạt** | Hard difficulty, nền đất: `mira_hp_after: 20.0`, `creeper_alive: true`, `creeper_pos: [1.06, 64.0, 1.37]`, `abilities.invulnerable: 1b` |
| **T3-NO-PHANTOMS** | **Đạt** | Đọc `players/stats/2aba1357-fc77-4e64-bb34-363bfa8fffd3.json`: `play_time: 1144`, `time_since_rest: 111`, `0` Phantom |
| **NAV-OBSTACLES** | **Đạt** | `final_dist: 1.86` (qua rào cổng, sông 4 block, hố 4m, vách thang 6m), `gate_closed_check: true`, `temp_mounts_clean: true` |
| **PAYCHEST-SIGKILL** | **Đạt** | Baseline `64`E (`save-all flush`) → trừ `20`E (`chest_before: 44`, `wages: 20`) → chờ `15s` (không `save-all`) → `SIGKILL` → restart: `chest_after: 64`, `wages_after: 0`, **`drift: 0`** |
| **EMPTY-PAUSE** | **Đạt** | `Server empty for 20 seconds, pausing` |
| **MSPT-RAM-BENCH** | **Đạt** | 5 player + 2 đồng đội (`--cpus=2`): `0` thợ = `4.5ms` / `2123.8 MiB`; `3` thợ = `18.0ms` / `2149.4 MiB` (`+25.6 MiB`); `6` thợ = `32.6ms` / `2204.7 MiB` (`+80.9 MiB`) |

- **Khuyến nghị `AI_WORKER_MAX_ONLINE` (4 vCPU host):** `6` (với `--cpus=2` đã giữ `32.6ms < 40ms` và RAM chỉ tăng `+80.9 MiB` cho 6 thợ ở `requestedViewDistance=2`; có thể hạ về `4` nếu server thường xuyên có >10 người chơi cùng khám phá chunk mới).
- **Lỗi thật bắt được qua live test & đã vá:** Brigadier `StringArgumentType.word()` từ chối dấu `:` trong contract ID (`mira:alice`) → đổi sang dấu `-` qua `H0WorkerPolicy.contractId(...)` (`mira-alice`, test đơn vị +3 assertions). Tham số `<dim>` của `setzone`/`setpaychest` cần đặt ngoặc kép (`"minecraft:overworld"`).
- **11 Skin Western High Fantasy mới đã duyệt ảnh trực quan & khóa bất biến (`pinned_skins.json` = 47 skin ký Mojang duy nhất, `docs/living-world-npc/skin-candidates/`):** `mira=Elvenqueen (slim)`, `isolde=Chronicler (classic)`, `tomas=Herbalist (classic)`, `alder=Oakwarden (classic)`, `odette=Countess (slim)`, `lucan=TywinLannister (classic)`, `dorin=DwarvenSmith (classic)`, `brokk=Dwarffighter (classic)`, `kestrel=Cartographer (classic)`, `wren=WoodelfArcher (slim)`, `rurik=ForgeMaster (classic)`.
- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).

---

## 6. Báo Cáo Phase `H1` — Thợ Thủ Kho `Mira` / `Isolde` (`feat/phase-h` • Jar SHA-256 `ae634f4d297ea435dca3389a33802ecef65153eb3fd857df5c474c3304ce7fed`)

- **Final H1 Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`318,212` bytes).
- **Commits:** `575bf82` (`H1MiraPlanner` + benchmark 50 kho) → `f3daeb3` (`MiraStorageManager` + `WorkerContractManager` + `/humanai mira`) → `c52d79a` (chặn chuyển đồ khi bot offline + rescan rương bẩn) → `832e254` (`mira_categories.yaml` + Barnaby `hire_mira` + chat EN/VI) → final H1 jar & QA harness.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **9/9 suites, 2,451 assertions PASS**.
  - **Benchmark 50 kho ngẫu nhiên (`H1MiraPlannerTest`):** giảm quãng đường trung bình **`54.6%`** (`planner=354,311` vs `naive=779,914`), `0/50` kho tệ hơn, `100%` bảo toàn `(itemId, componentKey)`.
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `unittest discover -s tests -q`: **207/207 OK** (`test_phase_h1_mira`: 7/7).
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-h1.py`, `127.0.0.1:25599`, `--cpus=2`, `4g`, không nối `dokploy-network`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **H1-CLEAN-NOCHARGE** | **Đạt** | `moved: 0`, `wages: 0`, `pay_after: 64`, `hasWork: false`, `scanMs: 3` |
| **H1-40CHEST-1000STACKS** | **Đạt** | `placed: 1000`, `moved: 1000` (gộp `1001 → 213` stack), **`ticks_elapsed: 8705`** (`7,25` phút ở 20 TPS ≤ `12.000` tick), `items: 12967 → 12967`, `hash: a270ae4f998f5c19 → a270ae4f998f5c19`, `wages: 19 == expected_wages: 19`, `paidUnits: 26`, decoy/hopper/furnace nguyên vẹn |
| **H1-500CHEST-SCAN-MSPT** | **Đạt** | `chests_scanned: 500`, `scan_ms: 1035ms`, `mspt_before: 1.8`, `peak_mspt: 1.8`, **`delta_mspt: 0.0 ms`** (≤ `5.0 ms`) |
| **H1-CONCURRENT-PLAYER-OPS** | **Đạt** | `items_before: 1600`, `added_items: 200`, `removed_items: 0`, **`items_after: 1800 == expected: 1800`** |
| **H1-SIGKILL-CONSERVATION** | **Đạt** | Mid-sort `escrow: 96` (`moved: 6`, `wages: 1`) → chờ `15s` không `save-all` → `SIGKILL` → restart: `hash: 9fe9cb747e24acfc → 9fe9cb747e24acfc`, `items: 1920 → 1920`, `pay_after: 64`, `wages_after: 0`, **`pay_drift: 0`** |

- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).

---

## 7. Báo Cáo Phase `H2` — Thợ Nông Trại & Chăn Nuôi `Tomas` / `Alder` (`feat/phase-h` • Jar SHA-256 `ad5fe0637a132ac44c973da41a6c64c5bbdde394aa3003f63617f3c871f1fb56`)

- **Final H2 Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`344,974` bytes).
- **Commits:** `4a29535` (`H2TomasPolicy` + test) → `5c0052f` (`TomasFarmManager`, `FarmlandTrampleMixin`, `/humanai tomas`) → `f94ff8a` (tích hợp Python Freya/`@tomas`/chat EN-VI/`releaseall`) → `f2f2581` (rương đôi 54 ô, nhả chunk an toàn khi dừng/tạm dừng/hết tiền, giới hạn `64×16×64`, đi dạo nhẹ khi nghỉ) → `9bd8e81` (`BooleanArgument` chuẩn MC `26.4.1`) → `31ca521` (reset `unpaidSinceMs` khi resume/start, quét lại offline dưới ngưỡng wake, chắn tràn nước tảo bẹ, hạ tốc độ cảnh báo `WORKER_LOW_PAY`) → final H2 jar & QA harness.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **10/10 suites, 2,498 assertions PASS** (`H2TomasPolicyTest`: `47` assertions).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `unittest discover -s tests -q`: **216/216 OK** (`test_phase_h2_tomas`: `9/9`).
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Lỗi thật bắt được qua live test & đã vá:**
  1. `HumanAiCommands.buildTomasCommand` dùng nhầm `BoolArgumentType` thay vì `BooleanArgument` của MC `26.4.1` → lỗi nạp datapack khi khởi động (`9bd8e81`).
  2. `TomasFarmManager` đặt `Blocks.WATER` sau khi cắt tảo bẹ ở không gian mở làm tràn nước cuốn `sweet_berry_bush` và `36` lúa mì → thêm chắn chỉ đặt nước khi kín 4 mặt hoặc có nguồn nước phía trên (`31ca521`).
  3. `c.unpaidSinceMs` không reset khi `resume`/`start` và nhánh `bot == null` không quét lại khi số cây chín `< 30% / 64` → sửa gọn + nhả chunk khi `unpaidSinceMs != 0` (`31ca521`).
  4. `WORKER_LOW_PAY` bắn liên tục mỗi viên Emerald (truyền nhầm `perEm=128.0` thay vì `1.0` và reset `lowBalanceWarned` vô điều kiện) → hết hẳn spam log (`31ca521`).
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-h2.py`, `127.0.0.1:25599`, `--cpus=2`, `4g`, không nối `dokploy-network`, nền trời thoáng `y=200`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **H2-MIXIN-ZERO-ERR** | **Đạt** | `error_lines: []` (đủ 4 Mixin gồm `FarmlandTrampleMixin`) |
| **H2-ALL-CROPS-ZERO-TRAMPLE** | **Đạt** | `wheat_pre: 500`, `wheat_got: 500`, `planted: 509`, `harvested: 515`, `trampled: 0`, `missing_crops: []`, `berry_post_age1: Test passed`, `wages: 5 == expected_wages: 5`, `pay_after: 59`, `unique_items: 18` |
| **H2-OFFLINE-3DAYS** | **Đạt** | `0` người chơi thật online, `wake_seen: true`, **`wheat_got: 58`**, `harvested: 58`, `wages: 1`, `escrow: 0` |
| **H2-FULL-CHEST-NO-DROP** | **Đạt** | `planted: 16`, `harvested: 12`, `escrow: 33`, `paused: true`, `reason: produce_full`, `0` vật phẩm rơi đất |
| **H2-ANIMAL-OPTIN-AND-CAP24** | **Đạt** | `fed_off: 0` (`wheat: 10`), `fed_cap24: 0` (`wheat: 10`), `fed_4cows: 4` (`wheat: 6`) |
| **H2-CHUNK-CLEANUP** | **Đạt** | `cnt_active: 9 → 0`, `cnt_active2: 9 → 0`, `cnt_unpaid_active: 1` → `paused=true, reason=unpaid`, **`cnt_after_unpaid: 0`** |
| **H2-SIGKILL-CONSERVATION** | **Đạt** | Mid-harvest `625/625` (`wages: 5`) → chờ `15s` không `save-all` → `SIGKILL` → restart: `planted: 625`, `mature: 625`, `pay_after: 64`, `wages_after: 0`, **`pay_drift: 0`**, **`forced_after: 0`** |

- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).

---

## 8. Báo Cáo Phase `HO` — Người Môi Giới `Odette` / `Lucan` (`feat/phase-h` • Jar SHA-256 `a7d0615c14a8d901d119ede6fc58bb5318c33eb3deb727f06f185b56910cb57d`)

- **Final HO Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`384,073` bytes).
- **Commits:** `e2b7e50` (`HoOdettePolicy` + 10k-trade test) → `f6dc463` (`OdetteBrokerManager`, 3 Mixin mới, persistence, `/humanai odette`) → `20d5922` (Python encounter/chat/daily quest/HO.5 config) → `4dc2325` (5 fix review: `h.is(PoiTypes.HOME)`, `maxStackSize` clamp, `shouldLogoutOnStop` HO.4, single-offer lock & despawn, `deliver_item`/`slay_bandit` daily quest) → OP-only test hooks → final HO jar & QA harness.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **11/11 suites, 12,582 assertions PASS** (`HoOdettePolicyTest`: `10,084` assertions, gồm `HO-6` 10.000 giao dịch ngẫu nhiên lệch phí `< 1.0` Emerald mỗi bậc và `HO-19`).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `unittest discover -s tests -q`: **223/223 OK** (sau đó thêm 2 test review trong `test_phase_ho_odette.py` → `9/9 OK`).
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Lỗi thật bắt được & đã vá:**
  1. `OdetteBrokerManager.countClaimedBeds48` gọi `h.equals(PoiTypes.HOME)` (luôn `false` với `Holder`/`ResourceKey`) → sửa sang `h.is(PoiTypes.HOME)` (`4dc2325`).
  2. `hasAnyEligibleSell` giới hạn cứng `64` thay vì `getMaxStackSize()` → tách hàm thuần `HoOdettePolicy.clampModifiedCostCount` (`4dc2325`).
  3. `HO.4`: phân biệt `daily_cap`/`no_stock`/`no_stock_chest`/`paybox_full` (luôn logout) và `villagers_out_of_stock` (chỉ logout khi còn người chơi thật online, nếu `0` người thì ngồi chờ để server không pause và dân làng bổ hàng) (`4dc2325`).
  4. Python `HO.1`/`HO.3`: dọn lời mời hết hạn trước khi khóa 1 lời mời/lúc, despawn Odette khi từ chối/hết hạn nếu chưa có hợp đồng, `deliver_item` chọn món theo nghề trong vùng + nộp qua `take_item`, `slay_bandit` chỉ mở từ Gear Tier 2 (`4dc2325`).
  5. `testHostileKillNearPlayer` thiếu `le.isAlive()` nên chọn lại xác zombie đang ở animation chết 20 tick → bổ sung `le.isAlive()`.
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-ho.py`, `127.0.0.1:25599`, `--cpus=1.5`, `--memory=3g`, không nối `dokploy-network`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **HO-MIXIN-ZERO-ERR** | **Đạt** | `error_lines: []` (đủ 7 Mixin gồm `VillagerTradeMixin`, `AbstractVillagerTradeMixin`, `MobSpawnReasonMixin`) |
| **HO-1-NO-ENCOUNTER** | **Đạt** | `enc_count: 0` sau `200` lần kiểm (bỏ qua merchant mod) |
| **HO-2-3-ENCOUNTER-COOLDOWNS** | **Đạt** | Sảnh giao dịch (`beds=0,v=3`) và làng (`>= 5` giường chiếm qua `h.is(PoiTypes.HOME)`) đều nổ `ENCOUNTER ... fee=30 cap=32 tier=1`; decline `until=72134` & ignore `until=24134` đều trả `cd=false` |
| **HO-4-5-9-10-12-13-PARITY-GUARDS** | **Đạt** | `slot0_left: 16` (`20 → 16` nhờ `major_positive Value:4`), `pay_after: {emerald: 1}`, `earnedToday: 1`, `debt: 30`, `xp_orbs: Test failed`, `v_xp: 5`, `v_spec: 0`, `base_cost_unchanged: true`, `v_uses: 1`, `v_oos_uses: 12`, `affinity: 24`, `qst.prog: 0`, `sword/shulker/renamed` nguyên vẹn |
| **HO-7-8-DAILY-CAP** | **Đạt** | Dừng đúng `earnedToday: 32` (`wheat_at_cap: 32`, `debt: 60`); `time add 14000` (`gt 2324→2337`) giữ nguyên `32`; `tick sprint` qua `gt=24275` đặt lại và bán tiếp (`earnedToday: 14`, `pay_after: 33`, `debt: 80`, `affinity: 237`) |
| **HO-14-15-16-19-FLAG-QUEST-T5** | **Đạt** | `spawner_tag_seen: true` (spawner thật), `tk_spawner fromSpawner=true → prog: 0`, `tk_real fromSpawner=false → prog: 1`, `enc_off: flag_off`, `completequest` gọi 3 lần qua restart chỉ cộng `1` lần (`feeFree: 64`, `affinity: 25000`, `tier: 5`, `cap: 0`) |
| **HO-11-SIGKILL** | **Đạt** | Pre-kill `wheat_pre: 56` (`sold: 8`), `em_pre: 6` → chờ `15s` không `save-all` → `SIGKILL` → restart: `wheat_after: 64`, `sold: 0`, `em_after: 0` |

- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).

---

## 9. Báo Cáo Phase `H3` — Thợ Đào Hầm `Dorin` / `Brokk` (`feat/phase-h` • Jar SHA-256 `73c96a6aa80e49347432d3ba3d64128e9fcba844cbaa14038ad8febe3561fd4e`)

- **Final H3 Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`417,816` bytes).
- **Commits:** `bedd764` (`H3DorinPolicy` + `80` assertions) → `2611e21` (`DorinMinerManager`, `ItemEscrow.consumeOne`, mở rộng `isPlayerBuiltBlock`, persistence, `/humanai dorin`) → `6b45a1d` (Python Orin/`@dorin`/`@brokk`, chat song ngữ có phủ định dấu tiếng Việt, cổng xác nhận `60s`, giá `128` khối/E) → `165737d` (miễn trừ khối tự đặt `dorinSelfPlaced`, bỏ `BlockTags.LOGS`, xóa chất lỏng bên trong sau khi bịt `6` mặt, cầu thang đủ bề rộng, thu drop cát/sỏi trước khi đỡ trần, lưu `dorinActivePick`) → final H3 jar & QA harness.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **12/12 suites, 12,662 assertions PASS** (`H3DorinPolicyTest`: `80` assertions).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `test_phase_h3_dorin.py`: **7/7 OK**.
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Lỗi thật bắt được & đã vá:**
  1. `BlockTags.LOGS` từng bị xem là khối nhà người chơi → đã gỡ khỏi `NpcCampManager.isPlayerBuiltBlock` (`165737d`).
  2. Chưa miễn trừ `dorinSelfPlaced` (Dorin sẽ kẹt chính vách bịt lava phía trước ở bước kế) → lưu `dorinSelfPlaced` vào NBT và bỏ qua trong `detectObstacle` (`165737d`).
  3. Chất lỏng trong lòng hầm bị lấp cobblestone thay vì xả sạch sau khi bịt `6` mặt; cầu thang `2×3` chỉ đặt `1` cột; cát/sỏi chưa thu drop trước khi đỡ trần; `activePick` chưa lưu NBT → đã vá đồng bộ ở `165737d`.
  4. Ghi nhận thực tế thêm khi test: trong lần chạy trước, một chuông làng plains sinh ngẫu nhiên dưới đất tại `(200, -54, -487)` đã khiến `dorin-h3big` tự dừng an toàn đúng luật `obstacle:bell_zone` ở bước `487/618`!
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-h3.py`, `127.0.0.1:25599`, `--cpus=1.5`, `--memory=3g`, không nối `dokploy-network`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **H3-MIXIN-ZERO-ERR** | **Đạt** | `error_lines: []` (đủ 7 Mixin) |
| **H3-ITEM-CONSERVATION** | **Đạt** | `step: 40/40`, `mined: 240`, `cobble_out: 240`, `torches_placed: 5`, `built: 5`, **`accounted: 240 == mined: 240`**, `wages: 2` |
| **H3-STAIRS-AND-500M-HAZARDS** | **Đạt** | `step: 618/618` (`Y 64→-54 + 500m`), `mined: 3858`, `built: 513`, `seals: 192`, `wages: 31`, `water_in/lava_in: Test failed`, `st_l/st_r/st_end: PASS`, `br_floor/br_rail_l/br_rail_r: PASS`, `gr_sup: PASS`, `torch_chk: PASS` |
| **H3-ORES-OPTOUT-AND-OPTIN** | **Đạt** | Opt-out: `oreC/M/R=0`, `oreWages=0`; Opt-in: `oreC=1, oreM=1, oreR=1`, **`oreWages=3 == expected_ore_fee=3`**, `coal_backfilled/diam_backfilled: PASS` |
| **H3-PLAYER-BUILT-STOP-AND-PICKAXE** | **Đạt** | `step: 3/10`, `paused: true`, `reason: obstacle:player_built`, `planks_ok/chest_ok: PASS`; `pickRet: 1`, `diamond_pickaxe` trả về rương vật tư tại `damage: 1483/1561` (`< 5%`) |
| **H3-RESTART-AND-SIGKILL** | **Đạt** | `mid_step: 47`, `st_pre_kill: 50/50`, `pay_pre: 13`, `SIGKILL` không `save-all` → restart: `step: 47/50`, `wages: 3`, `escrow: 282`, `pay_after: 13`, **`pay_drift: 0`** |

- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).

---

## 10. Báo Cáo Phase `H4` — Trinh Sát & Vẽ Bản Đồ `Kestrel` / `Wren` (`feat/phase-h` • Jar SHA-256 `9ee2421f3b0bf4c937d05295dffa09857ca0339e40693be67fcec840d30db653`)

- **Final H4 Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`446,437` bytes).
- **Commits:** `444d03b` (`H4KestrelPolicy` + test) → `e54c368` (`KestrelScoutManager` + wiring + `/humanai kestrel`) → `c82a805` (biome locate, bảo vệ thú cưỡi `onUseEntity`/`onAllowDeath`, retry túi đầy, căn `centerX/centerZ` + nạp 1 chunk `MAP_FILL`, chặng bề mặt escort, `affinity`/`dispatchguide`/`spawnmount`) → `7af373b` (Python Aldric/`@kestrel`/`@wren`, giới hạn `locate` của God, `test_phase_h4_kestrel.py` `11/11` OK) → `9b08668` (lái thuyền/ngựa tạm + tự xuống xe + hồi chiêu `40` tick, chặn blink lùi bờ biển, ngắt vận tốc khi chờ `>24m`) → `0e4e7fa` (lái thuyền thẳng qua mặt nước + blink tiến độ `120` tick/`6s` chống dao động ngang) → `022bcfb` (hàng đợi FIFO 1 chuyến `GUIDE`, `cancelTrip` + `/humanai kestrel cancel`, xử lý `GUIDE` trong `forceCompleteTrip`) → final H4 jar & QA harness.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **13/13 suites, 12,734 assertions PASS** (`H4KestrelPolicyTest`: `72` assertions).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `tests/test_phase_h4_kestrel.py`: **11/11 OK**.
  - Python full suite (`unittest discover -s tests -q`): **243/243 OK**.
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Lỗi thật bắt được & đã vá trong live acceptance:**
  1. Thuyền/ngựa tạm `mc1_mount` chưa được chủ động lái trong `NpcNavigator.stepToward` và blink ngoài giao tranh có thể lùi về bờ cũ → đã sửa ở `9b08668`.
  2. Thuyền bám bờ theo đường A* tránh nước gây dao động ngang `42m` (`x=71 <-> 113`) → đổi lái thẳng qua mặt nước tới `goal` + blink tiến độ `120` tick (`0e4e7fa`).
  3. `forceCompleteTrip` thiếu nhánh `GUIDE` khiến chuyến test chờ `w_tid` còn mở và `tick()` chạy song song nhiều chuyến `GUIDE` kéo ngược nhau → thêm FIFO 1 chuyến `GUIDE` hoạt động, `cancelTrip`, `/humanai kestrel cancel <id>` (`022bcfb`).
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-h4.py`, `127.0.0.1:25599`, `--cpus=1.5`, `--memory=3g`, world `minecraft:normal`, không nối `dokploy-network`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **H4-MIXIN-ZERO-ERR** | **Đạt** | `error_lines: []` (đủ 7 Mixin), `flag_off: KESTREL_FLAG=false`, `blocked: ERR flag_off` |
| **H4-LOCKED-ZERO-CHARGE** | **Đạt** | `ERR locked adv=minecraft:end/kill_dragon aff=80`, `KESTREL_COUNT=0 flag=true` |
| **H4-HINT-10X-DETERMINISTIC** | **Đạt** | `10/10` trả cùng `["South", "100"]` (`KESTREL_HINT kt-1-39832 OwnerH4 South 100`), không lộ tọa độ |
| **H4-RESTART-PERSIST** | **Đạt** | `kt-11-1009` (`village_plains`, `tx=16, tz=-1088, readyAt=1798241143009`) nguyên vẹn sau `docker restart`, hoàn tất `delivered=true` |
| **H4-TREASURE-MAP-REAL-LOOT** | **Đạt** | `has_map: true`, `has_red_x: true`, rương thật `(601, 62, -951)` giữ nguyên `LootTable: "minecraft:chests/buried_treasure"` |
| **H4-MAP-FILL-THROTTLED** | **Đạt** | Sau `4s` ở `20 TPS`: `mid_cursor_4s: 8` (`2.0 chunk/s`); đạt `cursor: 256`, `delivered: true`, `has_map: true` |
| **H4-NOT-FOUND-REFUND** | **Đạt** | `refunded_emeralds: 3` (`paid=4 → 3` Emerald trong túi) |
| **H4-MOUNT-PROTECTED** | **Đạt** | `Invulnerable: 1b`; sau `/kill`: `still: Test failed`, `drops: Test failed` |
| **H4-GUIDE-5X-2000M-AND-WAIT** | **Đạt** | `wait_ok: true` (`waited_dist: 0.0`); `5/5` chuyến `2.000m` tới đích: N `max_stuck=84/no_prog=108 (rem=3.7, y=110.8)`, E `113/171 (rem=2.3, y=63.0)`, S `115/115 (rem=1.4, y=63.0)`, W `104/104 (rem=5.8, y=61.8)`, NE `76/101 (rem=5.0, y=85.0)` |

- **Dọn dẹp:** `H4_TEST_EXIT=0`, `TEARDOWN_OK`.
- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).

---

## 11. Báo Cáo Phase `H5` — Đồng Đội Chiến Đấu v2 (`feat/phase-h` • Jar SHA-256 `ec1a193b4c4a4ec08f00de24a893e0b32d852e26909cd65f82120dc52b22ef7a`)

- **Final H5 Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`461,642` bytes).
- **Commits:** `78952c9` (`H5CompanionPolicy` + `H5CompanionPolicyTest` 41 assertions) → `6c7f381` (nối Java Companion v2: định vị `10t/12m`, chặn bắn đồng minh `0` friendly fire, scale trang bị, `/humanai companionv2`) → `ba09054` (Python hiring, trả trước Emerald/Block, tạm dừng offline, unit tests) → `a591ed8` (bỏ cộng đúp `playerOtherDmg` & chặn chủ vô tình gắn đồng đội làm `ownerAttackTargetUuid`) → `5ed99ed` (chấp nhận `minecraft:emerald_block` có thối lẻ cho cả thuê mới lẫn gia hạn + khôi phục `paused_companions` và các trường v2 khi reload) → final H5 jar, harness & báo cáo QA.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **14/14 suites, 12,775 assertions PASS** (`H5CompanionPolicyTest`: `41` assertions; `[SIM-200] recruit=0.0% veteran=26.0% elite=56.5%` `<= 60.0%`).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `tests/test_phase_h5_companion.py`: **9/9 OK**.
  - Python full suite (`unittest discover -s tests -q`): **252/252 OK**.
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Lỗi thật/harness bắt được & đã xử lý trong live acceptance:**
  1. `HumanAiManager.onAfterDamage` cộng đúp sát thương đồng đội vào `playerOtherDmg` và chưa chặn chủ vô tình chọn đồng đội làm mục tiêu tấn công → đã sửa ở `a591ed8`.
  2. Harness `scripts/test-phase-h5.py`: thêm polling `list` cho `spawn_bot`/`kill_bot`, giữ Zombie sống bằng `time set noon` + `iron_helmet` + `fire_resistance` + gamerule tắt quái/chu kỳ ngày đêm, đọc đúng định dạng log `MODE (\S+)`, tắt tự hồi máu & `saturation` khi kiểm `Elara` hồi máu, và `tick sprint 70` sau khi đăng nhập `OwnerH5` để xóa miễn sát thương `60` tick mặc định của Minecraft vanilla trước khi đo sát thương/chắn tên.
- **Kiểm thử live server cô lập MC `26.4.1` (`scripts/test-phase-h5.py`, `127.0.0.1:25599`, `--cpus=1.5`, `--memory=3g`, `minecraft:flat`, không nối `dokploy-network`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **H5-MIXIN-ZERO-ERR** | **Đạt** | `error_lines: []`, `flag_off: "COMPANIONV2_FLAG=false"`, `flag_on: "COMPANIONV2_FLAG=true"` |
| **H5-ZERO-FRIENDLY-FIRE-ARROWS** | **Đạt** | `cfg: COMPANIONV2_OK bot=Finn owner=OwnerH5 role=FINN tier=VETERAN gear=3 mode=COMPANION_GUARD`, `hp_before: 20.0`, `hp_after: 20.0` |
| **H5-TACTICAL-ROLES-AND-HEAL** | **Đạt** | `hp_low: 10.0`, `hp_healed: 18.0`, `elara_pos: [12.9, -60.0, -2.4]` (lùi sau chủ `x=20.5`), `garrick_pos: [29.0, -59.6, 1.9]` (áp sát Zombie `x=30.5`) |
| **H5-GEAR-UPGRADE-AND-CAP** | **Đạt** | `has_iron: true`, `has_diamond: true`, `st6: "COMPANIONV2 bot=Sera owner=OwnerH5 role=SERA tier=ELITE gear=5 mode=COMPANION_FOLLOW"`, `has_neth: true`, `has_prot4: true` |
| **H5-NO-LOOT-BOOST-AND-NO-DROP** | **Đạt** | `loot_mode: "NONE"`, `drops_after_kill: "Test failed"` (`0` vật phẩm rơi) |
| **H5-FOUR-CONCURRENT-COMPANIONS** | **Đạt** | `4/4` `COMPANIONV2` đồng thời (`Sera`, `Finn`, `elara`, `Garrick` đều `mode=COMPANION_FOLLOW`) |

- **Dọn dẹp & kiểm tra production:** `H5_TEST_EXIT=0`, `TEARDOWN_OK`; cả `6/6` container production giữ nguyên `StartedAt` và `restarts=0`.
- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).

---

## 12. Báo Cáo Phase `H6` — Thợ Xây `Bram` v2 & Tái Kiểm Toàn Bộ `F-1..F-11` (`feat/phase-h` • Jar SHA-256 `5f9306a0830d3e431db64a2d3ff70da2f62fc483a7de8f426761646a9fc4aac0`)

- **Final H6 Jar:** `mods-custom/mc1-human-ai-1.0.0.jar` (`466,291` bytes).
- **Commits:** `fed1568` (`H6BramPolicy` + `H6BramPolicyTest`) → `1d2c3c0` (nối Java `WorkerContractManager` `charge`/`refund` & chặn `WORKER_WAKE` khi rảnh, `BuilderJobManager` `NpcNavigator` + offline continuation/logout, `/humanai builder flag`, `/humanai worker charge|refund`, `architecture-and-protocol.md` Sec 15) → `671c1bf` (Python `migrate_legacy_builders_dict`, `BUILDER_DONE`, hợp đồng vô hạn & trừ rương lương trước túi đồ, `tests/test_phase_h6_bram.py`, `npc-catalog-and-economy.md` Sec 1.3B) → `9cc364a` (cổng leo giàn giáo `hDist <= 4.5` chống lặp bước xuống & sửa điều kiện/mục tiêu `BUILDER_NAV_BLINK`) → final H6 jar, harness & báo cáo QA.
- **Kiểm thử offline:**
  - Java (`scripts/test-human-ai-java.sh`): **15/15 suites, 12,808 assertions PASS** (`H6BramPolicyTest`: `33` assertions).
  - Python `pyflakes src tests`: **0 lỗi**.
  - Python `tests/test_phase_h6_bram.py`: **6/6 OK**.
  - Python full suite (`unittest discover -s tests -q`): **258/258 OK**.
  - `docker compose --env-file .env.example config --quiet`: **exit 0**.
- **Lỗi thật bắt được & đã vá trong quá trình nghiệm thu `F-1..F-11`:**
  1. Ở lượt chạy đầu với `--base-y 100` trên thế giới phẳng `y=-60`, `MoveTester` rơi xuống hố chết trong `F-1` nên Bram v2 tự logout sau `40` tick (đúng thiết kế) khiến `F-2..F-11` gặp `ERR offline` → chuyển sang `--base-y -60` (mặt đất phẳng) và tắt quái bằng gamerule MC `26.4.1` (`spawn_mobs`, `advance_time`, `advance_weather`).
  2. `F-8` bắt được lỗi thật khi `climbWithScaffolding` kích hoạt ở `hDist <= 5.5` (ngoài tầm đánh/đặt `4.6`) làm Bram leo `-59 → -58 → -57` rồi bị `moveBuilderToward` kéo rơi xuống lặp vô hạn, kèm nhánh v2 kiểm sai `navSession.noProgressTicks` và blink về `approachTarget` dưới đất → đã sửa ở `9cc364a` (`shouldClimbScaffolding` + `shouldTriggerBuilderBlink` + blink về `Vec3.atBottomCenterOf(goal)`).
  3. Trên thế giới phẳng ở `100 TPS`, cỏ từ lớp `y=-61` lan lên lớp `dirt` thử nghiệm của `F-8` (`y=-60`) nên cần đặt `gamerule random_tick_speed 0` khi chạy `scripts/test-bram-move-f3.py` trên superflat.
- **Kiểm thử live H6 (`scripts/test-phase-h6.py`, MC `26.4.1`, `127.0.0.1:25599`, `--cpus=1.5`, `--memory=3g`, `BRAM_CONTRACT_V2=true`, `BRAM_MOVE_ENABLED=false`):**

| ID | Kết quả | Bằng chứng đo trực tiếp |
|---|---|---|
| **H6-MIXIN-ZERO-ERR** | **Đạt** | `error_lines: []`, `flag_off: "BRAM_V2_FLAG=false"`, `flag_on: "BRAM_V2_FLAG=true"` |
| **H6-PAYBOX-FLAT-CHARGE-AND-REFUND** | **Đạt** | `charge1: "PAID fee=14 credit=4"`, `chest_after: "[]"`, `charge2: "ERR insufficient_funds need=10 have=4"`, `refund1: "REFUNDED fee=14 credit=18"` |
| **H6-NAVIGATOR-AND-SCAFFOLDING** | **Đạt** | `STARTED Blueprint:watchtower ops=169 speed=5t`, `final_status: "IDLE"`, `lantern_at_y9: true`, `scaffolding_left: 0` |
| **H6-OFFLINE-MOVE-AND-IDLE-LOGOUT** | **Đạt** | `STARTED MoveStructure ops=52 speed=5t`, `owner_online_during: false`, `initial: 26`, `src_after: 0`, `dst_after: 26`, `bram_online_after_idle: false`, `logout_logged: true` |

- **Tái kiểm đầy đủ `F-1..F-11` trên đúng jar H6 cuối (`scripts/test-bram-move-f3.py --base-y -60 --tick-rate 100 --confirm-non-production`, `BRAM_MOVE_ENABLED=true`, `BRAM_CONTRACT_V2=true`, gamerules `spawn_mobs=false`, `advance_time=false`, `advance_weather=false`, `random_tick_speed=0`, `53m3s`):**

| ID | Kết quả | Chi tiết |
|---|---|---|
| **F-1** | **đạt** | `reached=True initial=575 src=0 dst=575 escrow=0 chest=0 dupe=0 loss=0 dropped=0` |
| **F-2** | **đạt** | `reached=True expected=565 src=0 dst=565 escrow=0 chest=0 dupe=0 loss=0` |
| **F-3** | **đạt** | `reached=True mode_ok=True initial=575 src_pre=1 src=1 dst=0 escrow=0 chest=574 dupe=0 loss=0` |
| **F-4** | **đạt** | `10%:reached=True,src=0,dst=575,dupe=0,loss=0, 50%:reached=True,src=0,dst=575,dupe=0,loss=0, 90%:reached=True,src=0,dst=575,dupe=0,loss=0` |
| **F-5** | **đạt** | `10%#1:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=39s,autosave=48.3s, 10%#2:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=55s,no_autosave_yet(boot=70.9s), 10%#3:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=43s,no_autosave_yet(boot=58.5s), 50%#1:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=39s,no_autosave_yet(boot=78.4s), 50%#2:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=24s,no_autosave_yet(boot=63.8s), 50%#3:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=56s,no_autosave_yet(boot=96.0s), 90%#1:mode=resumed,reached=True,src=0,dst=575,dupe=0,loss=0,wait=41s,autosave=26.4s, 90%#2:mode=resumed,reached=True,src=0,dst=575,dupe=0,loss=0,wait=54s,autosave=54.7s, 90%#3:mode=resumed,reached=True,src=0,dst=575,dupe=0,loss=0,wait=27s,autosave=34.5s` |
| **F-5b** | **đạt** | `10%:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=33s,autosave=42.1s, 50%:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=52s,no_autosave_yet(boot=92.3s), 90%:mode=resumed,reached=True,src=0,dst=575,dupe=0,loss=0,wait=42s,autosave=25.9s, pre_first_autosave:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=58s,no_autosave_yet(boot=75.8s)` |
| **F-6** | **đạt** | `res=ERR blocked_target 6942 -59 5002 chest_intact=True coords=True expected=(6942,-59,5002)` |
| **F-7** | **đạt** | `initial=575,mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=38s,no_autosave_yet(boot=77.6s)` |
| **F-7b** | **đạt** | `normal:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=49s,no_autosave_yet(boot=85.9s), save_off:mode=rolled_back,src=575,dst=0,chest=0,dupe=0,loss=0,wait=33s,no_autosave_yet(boot=68.0s)` |
| **F-8** | **đạt** | `reached=True expected_total=775 src=0 dst=675 escrow=0 chest=100 chest_dirt=100 dupe=0 loss=0` |
| **F-9** | **đạt** | `30%:reached=True,src_only=0,dst=575,chest=0,dupe=0,loss=0, 70%:reached=True,src_only=0,dst=575,chest=0,dupe=0,loss=0` |
| **F-10** | **đạt** | `initial=575 restored_mode=NONE src=575 dst=0 escrow=0 chest=0 dupe=0 loss=0 autosave=49.4s` |
| **F-10b** | **đạt** | `initial=575 autosave_pct=25% restored_mode=MOVE restored_escrow=231 src=244 dst=0 escrow=0 chest=331 dupe=0 loss=0 autosave=73.2s` |
| **F-11** | **đạt** | `initial=192 chest_chunk=511 build_chunk=512 dist=4 built=44 chest=148 total=192 dupe=0 loss=0 wait=29s autosave=34.5s` |

- **Dọn dẹp & kiểm tra production:** `H6_TEST_EXIT=0`, `F11_TEST_EXIT=0`, `TEARDOWN_OK`; cả `6/6` container production giữ nguyên `StartedAt` và `restarts=0`.
- **Mục chưa chạy (giữ nguyên minh bạch):** `HP-17` (chủ dự án xem God trên client thật), `HT-11` (chủ dự án đánh 3 trận thật duyệt Combat Bark).
