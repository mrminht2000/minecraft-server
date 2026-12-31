# 05. Deployment, Reproduction, Live Testing & CodeGraph Maintenance

Hướng dẫn đầy đủ để một kỹ sư khác có thể **triển khai lại toàn bộ hệ thống Living World NPC từ con số 0**, chạy kiểm thử đấu trường PvP trực tiếp và bảo trì bằng **CodeGraph**.

---

## Optional air-support build/install

See [Air Support](air-support.md) for the isolated client/server build commands, companion installation and recovery procedures. The caller needs Fabric 26.4.1 + matching Fabric API + `mc1-air-support-client-1.0.0.jar`; both generated clientpack formats include it under `mods/`. Resourcepack download cannot install a client mod. CI checks the companion source/JAR and resource ZIP/hash. Ordinary vanilla players remain admitted. Do not start live worlds, accept an EULA or change auth/forwarding policy merely to test this optional feature.

## 1. Yêu cầu Môi trường

- **Server**: Linux (`amd64` hoặc `arm64`, khuyến nghị >= 4 vCPU, >= 8–12 GB RAM).
- **Container Runtime**: Docker + Docker Compose v2 (hoặc triển khai qua Dokploy / GitHub Auto-Deploy).
- **Minecraft Stack**:
  - `itzg/minecraft-server:java25` (Fabric `26.4.1`) kèm `fabric-api`, `carpet`, `SkinRestorer` và mod server-side `mods-custom/mc1-human-ai-1.0.0.jar`.
  - `itzg/mc-proxy` (Velocity `4.4.1`) kèm `proxy-plugins/mc1-velocity-reconnect-1.0.0.jar`.
  - `ghcr.io/quozul/picolimbo:latest` (MC `26.4.1` Limbo hold server).
  - `ai-director` (Python `3.12-slim` image tự build từ `ai-director/Dockerfile`).
  - *(Tùy chọn)* `ninerouter` (`9router`) và/hoặc `mllm-gateway` cho LLM online — **không bắt buộc**, thiếu vẫn chạy 100% ở chế độ Offline Brain.

---

## 2. Cấu hình Biến Môi trường Mẫu (`.env` — KHÔNG commit bí mật)

Danh sách đầy đủ mọi thiết lập của mod và director, cùng cách thêm, bớt, đổi tên NPC: [CONFIG.md](CONFIG.md) (tiếng Anh). Mod tự ghi `config/mc1-human-ai.properties` ở lần khởi động đầu; biến môi trường cùng tên luôn được ưu tiên hơn file này.

Ba thiết lập dưới đây đổi cách server hoạt động nên mặc định tắt trong mã nguồn; `docker-compose.yml` của repo này bật sẵn cả ba: `AI_SYNC_WHITELIST_OPS` (ghi `whitelist.json`/`ops.json`, chỉ khi `server.properties` có `online-mode=false`), `AI_SYNC_SLEEP_PERCENTAGE` (đổi gamerule ngủ) và `MC1_PLAYER_MOB_CAPS`.

```env
# --- Core Minecraft & Proxy ---
RCON_PASSWORD=<strong-random-rcon-password>
VELOCITY_SECRET=<strong-random-forwarding-secret>
MC_MAX_PLAYERS=20
WHITELIST_USERS=PlayerOne,PlayerTwo
OPS_USERS=PlayerOne
AI_SYNC_WHITELIST_OPS=true
AI_SYNC_SLEEP_PERCENTAGE=true

# --- Living World Director Tuning ---
AI_ROAMING_MAX_ACTIVE=2
AI_ROAMING_HARD_CAP=6
AI_ROAMING_SPAWN_INTERVAL_SEC=1200
AI_SPECIAL_MAX_ACTIVE=2
AI_SPECIAL_HARD_CAP=4
AI_SPECIAL_VISIT_INTERVAL_SEC=1080
AI_SPECIAL_STAY_SEC=1200
AI_GOD_IDLE_TIMEOUT_SEC=120
MC1_COMBAT_BARKS=true
MC1_COMBAT_BARK_LLM=true
MC1_COMBAT_BARK_SECONDS=20
MC1_PVP_TRICK_PAYOUT=false

# --- Worker System (H0 — tất cả cờ thợ mới mặc định tắt) ---
AI_WORKER_MODE=rotate
AI_WORKER_ROTATE_MINUTES=30
AI_WORKER_MAX_PER_TYPE=2
AI_WORKER_MAX_ONLINE=6
AI_WORKER_EXTRA_PRICE_PERCENT=50
AI_WORKER_EXTRA_MAX_MSPT=35
AI_WORKER_MIRA=false
AI_WORKER_TOMAS=false
AI_WORKER_ODETTE=false
AI_WORKER_DORIN=false
AI_WORKER_KESTREL=false
AI_COMPANION_V2=false
BRAM_CONTRACT_V2=false
MC1_BRAM_OP_FREE=true
MC1_PLAY_TOGETHER=true
MC1_NPC_CLAIM_GUARD=true
MC1_SIGNATURE_MOVES=true
MC1_NPC_EFFECTS=true
# Mira categories YAML: ai-director/personas/mira_categories.yaml (synced via `humanai mira synccats`)
# Tomas forced chunks: auto-released via `humanai tomas releaseall` when AI_WORKER_TOMAS=false
# Odette broker config: configured in ai-director/personas/workers.yaml (synced via `humanai odette flag` & `synccfg`)

# --- LLM Routing (Tùy chọn — bỏ trống vẫn chạy 100% Offline Brain) ---
# 1. Primary fast local gateway (khuyến nghị alias no-think + shared prefix cache)
MLLM_BASE_URL=http://mllm-gateway:8090/v1
MLLM_API_KEY=<service-api-key-low-priority>
MLLM_MODEL=qwen4-35b-npc
MLLM_REASONING_MODEL=qwen4-35B-A3B

# 2. Secondary Multi-Provider Router (9Router container nội bộ)
NINEROUTER_BASE_URL=http://ninerouter:20128/v1
NINEROUTER_API_KEY=<ninerouter-api-key>
NINEROUTER_CHAT_MODEL=combo-chat
NINEROUTER_REASONING_MODEL=combo-reasoning
```

---

## 3. Các Bước Triển khai lại Từ Đầu

### Bước 1: Clone repo & khởi chạy stack lần đầu
```bash
git clone <your-repo-url> minecraft-server
cd minecraft-server
cp .env.example .env   # điền các biến ở mục 2
docker compose up -d
```
Đợi `mc-1` khởi tạo xong lần đầu (`Done (...)!`) để tải `versions/26.4.1/server-26.4.1.jar` vào volume `mc-data`.

### Bước 2: Build các Mod Java trực tiếp bằng Docker (không cần cài JDK/Gradle trên host)
```bash
# Build Fabric Server Mod (mc1-human-ai 4.3.0)
./scripts/build-human-ai-mod.sh

# Build Velocity Zero-Disconnect Reconnect Plugin
./scripts/build-velocity-plugin.sh
```
Hai script tự dùng container `eclipse-temurin:25-jdk` biên dịch thẳng đối chiếu với JAR thật của server và xuất ra:
- `mods-custom/mc1-human-ai-1.0.0.jar`
- `proxy-plugins/mc1-velocity-reconnect-1.0.0.jar`

### Bước 3: Kiểm tra cú pháp Python & YAML trước khi deploy
```bash
python3 -m py_compile ai-director/src/*.py
python3 -c "
import yaml
r = yaml.safe_load(open('ai-director/personas/roaming_npcs.yaml'))['npcs']
s = yaml.safe_load(open('ai-director/personas/special_roles.yaml'))['npcs']
print(f'Loaded OK: 1 God + {len(r)} Roaming + {len(s)} Special = {1+len(r)+len(s)} personas')
"
```

### Bước 4: Cập nhật không rớt kết nối (Zero-Disconnect Deploy)
- **Spawn toggle:** release matching Java + Python together; back up `<world>/mc1-spawn-mode.txt`, `<world>/mc1-npc-names.txt` and SQLite with the world. ON bypasses soft-reload adoption and resumes pending settlement, not old population. See [feature contract and isolated staging checklist](spawn-toggle.md). New source tests: `tests.test_spawn_toggle` and `NpcSpawnPolicyTest`.
- **Khi chỉ sửa Python/YAML (`ai-director`)**: chỉ cần `docker compose up -d --build ai-director`. `startup_cleanup()` sẽ chạy **Soft-Reload Adoption**, giữ nguyên NPC đang sống trong game.
- **Khi sửa Java Mod (`mc1-human-ai`)**: đẩy mã nguồn lên một nhánh. Workflow `CI - Build Java Mod` build jar, chạy test Java, rồi commit jar cùng `MODS_SYNC_REV` mới vào nhánh đó. **Chờ dấu xanh `mod-jar` rồi mới merge**; `main` có jar không khớp mã nguồn thì workflow deploy báo lỗi và không gọi Dokploy. `Mc1ReconnectPlugin` tự giữ người chơi trong `PicoLimbo` và đưa về lại server sau ~60s mà không bị văng ra menu.

- **Khi sửa resource pack (`resourcepack/pack/`)**: chạy `python3 scripts/build-resource-pack.py` rồi commit cả zip và `docker-compose.yml`; CI báo lỗi nếu hai thứ không khớp nguồn. Client tải zip từ nhánh `main` qua `raw.githubusercontent.com`, nên pack mới chỉ có sau khi merge, và GitHub có thể trả bản cũ thêm vài phút.
  - Pack đổi hình và tên của Luck thành chuông, "Bell Sanctuary" / "Vùng Bell". Người chơi được từ chối, khi đó vẫn thấy Luck. Lễ vật dâng God cho Luck thật 5 phút cũng hiện hình chuông.
  - Tắt: đặt `MC1_RESOURCE_PACK_URL=` (để trống) trong `.env` rồi deploy lại. Khi đổi phiên bản Minecraft, sửa `min_format` và `max_format` trong `pack.mcmeta`.

### Bước 5: Kiểm tra Sức khỏe Dịch vụ
```bash
docker ps --format "table {{.Names}}\t{{.Status}}"
docker logs minecraft-server-k9wwdh-mc-1 | grep "MC1 Human AI" | tail -n 3
docker logs --tail 15 minecraft-server-k9wwdh-ai-director-1
```
Kỳ vọng:
- `MC1 Human AI 4.3.0 initialized (...)`
- `MC1 Living World AI Director started | ... | personas=36`
- `Connected & authenticated to RCON mc:25575`
- Nếu `personas/*.yaml` thiếu NPC: đúng một dòng `Off, because their NPCs are not in personas/*.yaml: ...` liệt kê tính năng bị tắt. Đủ NPC thì không có dòng này.
- Khi có người online, mỗi **5 phút** `ai-director` ghi một dòng số liệu `METRICS {json}` gồm `reply_ms_p50`, `reply_ms_p95`, `llm_ms_p50`, `llm_ms_p95`, `fallback_rate`, `rcon_cmds_per_min`, `rcon_ms_p95`, `players`, `npcs`, `mspt`, `bark_llm`, `bark_static`, `bark_llm_dropped` (dùng `deque(maxlen=500)` trong RAM, **không** lưu DB, **không** chứa nội dung chat hay tên người chơi). Khi không có người online, dòng này không được ghi.
- Dữ liệu hợp đồng thợ làm thuê được lưu nguyên tử tại `<world>/mc1-worker-contracts.nbt` cùng cơ chế `SaveGuard` với `mc1-builder-jobs.nbt` (tự động đi kèm backup world).

### Bước 6: Sao lưu & Khôi phục `memory.db`, World và Backup ngoài máy chủ (`rclone`)

Docker Compose thêm tiền tố tên project vào tên volume (ví dụ `minecraft-server-k9wwdh_mc-data`), vì vậy **luôn tra đúng tên volume thật** bằng `docker volume ls` thay vì truyền cứng `mc-data` hay `ai-director-data`.

#### 6A. Khôi phục Cơ sở dữ liệu AI (`memory.db`)
Mỗi **6 giờ**, `ai-director` tự tạo bản sao lưu nhất quán bằng `VACUUM INTO` tại `/mc-data/ai-director-backup/memory.db` (nằm trong volume `mc-data`, được dịch vụ `backup` đóng gói cùng world):
```bash
# 1. Tìm đúng tên volume thật (kiểm tra kết quả trước khi chạy tiếp!)
MC_DATA_VOL=$(docker volume ls --format '{{.Name}}' | grep '_mc-data$' | head -n1)
AI_DATA_VOL=$(docker volume ls --format '{{.Name}}' | grep '_ai-director-data$' | head -n1)
echo "MC_DATA_VOL=${MC_DATA_VOL} | AI_DATA_VOL=${AI_DATA_VOL}"
test -n "$MC_DATA_VOL" && test -n "$AI_DATA_VOL"

# 2. Xác nhận file backup nguồn tồn tại trước khi dừng service
docker run --rm -v "${MC_DATA_VOL}:/mc-data:ro" alpine \
  sh -c 'test -s /mc-data/ai-director-backup/memory.db && ls -lh /mc-data/ai-director-backup/memory.db'

# 3. Dừng ai-director, chép đè memory.db và xóa -wal/-shm cũ, sau đó khởi động lại
docker compose stop ai-director
docker run --rm -v "${MC_DATA_VOL}:/mc-data:ro" -v "${AI_DATA_VOL}:/ai-data" alpine \
  sh -c 'test -s /mc-data/ai-director-backup/memory.db && cp /mc-data/ai-director-backup/memory.db /ai-data/memory.db && rm -f /ai-data/memory.db-wal /ai-data/memory.db-shm'
docker compose start ai-director
```

#### 6B. Khôi phục World từ bản backup trong volume `mc-backups`
Mặc định `BACKUP_METHOD=tar` + `TAR_COMPRESS_METHOD=zstd` tạo file `mc1-world-<timestamp>.tar.zst` trong volume `mc-backups`:
```bash
# 1. Tìm tên volume thật & liệt kê các bản backup hiện có
MC_BACKUPS_VOL=$(docker volume ls --format '{{.Name}}' | grep '_mc-backups$' | head -n1)
MC_DATA_VOL=$(docker volume ls --format '{{.Name}}' | grep '_mc-data$' | head -n1)
test -n "$MC_BACKUPS_VOL" && test -n "$MC_DATA_VOL"
docker run --rm -v "${MC_BACKUPS_VOL}:/backups:ro" alpine ls -lh /backups

# 2. Chọn tên file cần khôi phục và xác nhận tồn tại
ARCHIVE="mc1-world-YYYYMMDD-HHMMSS.tar.zst"
docker run --rm -v "${MC_BACKUPS_VOL}:/backups:ro" alpine test -s "/backups/${ARCHIVE}"

# 3. Dừng mc và ai-director để tránh ghi đè chunk đang mở
docker compose stop ai-director mc

# 4. Đổi tên world cũ để giữ bản dự phòng rollback rồi giải nén archive
docker run --rm -v "${MC_BACKUPS_VOL}:/backups:ro" -v "${MC_DATA_VOL}:/data" alpine \
  sh -c "apk add --no-cache zstd tar && test -s '/backups/${ARCHIVE}' && rm -rf /data/world.pre-restore && ([ -d /data/world ] && mv /data/world /data/world.pre-restore || true) && zstd -dc '/backups/${ARCHIVE}' | tar -x -C /data"

# 5. Khởi động lại server (tùy chọn kiểm tra xong mới xóa /data/world.pre-restore)
docker compose start mc ai-director
```

#### 6C. Backup ra ngoài máy chủ bằng `rclone` (tùy chọn — mặc định vẫn là `tar`)
Container `itzg/mc-backup` đặt `XDG_CONFIG_HOME=/config`, do đó `rclone` đọc cấu hình tại `/config/rclone/rclone.conf`. Trong `docker-compose.yml`, volume được mount qua `${RCLONE_CONFIG_DIR:-rclone-config}:/config/rclone:ro`:
1. Tạo thư mục **ngoài repo Git** (ví dụ `/etc/mc1-rclone`), đặt file `rclone.conf` (chứa token/key chỉ giới hạn trong đúng thư mục backup, `chmod 600 /etc/mc1-rclone/rclone.conf`). **Không bao giờ commit `rclone.conf`**.
2. Trong `.env` / Dokploy đặt:
   - `BACKUP_METHOD=rclone`
   - `RCLONE_CONFIG_DIR=/etc/mc1-rclone`
   - `RCLONE_REMOTE=<tên-remote-trong-rclone.conf>`
   - `RCLONE_DEST_DIR=<thư-mục-đích>`
3. Khi giữ `BACKUP_METHOD=tar` và để trống `RCLONE_CONFIG_DIR`, Docker Compose tự dùng named volume rỗng `rclone-config` nên vẫn khởi động bình thường mà không cần file cấu hình `rclone`.

---

## 4. Quy trình Kiểm thử PvP Trực tiếp (Live Bot-vs-Bot Arena Test)

Sử dụng lệnh `/humanai duel <botA> <botB>` trên server trống (hoặc chunk forceload tách biệt) để kiểm chứng thực tế PvP, Thú cưỡi, Cleric, Phản xạ và MSPT:

```bash
RCON="docker exec minecraft-server-k9wwdh-mc-1 rcon-cli"

# 1. Khóa chunk phẳng (ví dụ đồng bằng 119.5, 70, -244.5)
$RCON "forceload add 112 -256 144 -224"

# 2. Triệu hồi 2 đấu sĩ
$RCON "player Vanguard spawn at 119.5 70.0 -244.5 facing -90 0 in minecraft:overworld in survival"
$RCON "player Malrec spawn at 127.5 70.0 -244.5 facing 90 0 in minecraft:overworld in survival"

# 3. Trang bị vũ khí MC 26.4.1 (Diamond Spear Lunge II vs Mace Breach III/Wind Burst + Wind Charges)
$RCON 'item replace entity Vanguard weapon.mainhand with minecraft:diamond_spear[minecraft:enchantments={"minecraft:lunge":2,"minecraft:sharpness":3}]'
$RCON 'item replace entity Vanguard weapon.offhand with minecraft:shield'
$RCON 'item replace entity Malrec hotbar.5 with minecraft:mace[minecraft:enchantments={"minecraft:breach":3,"minecraft:density":2,"minecraft:wind_burst":1}]'
$RCON 'item replace entity Malrec hotbar.8 with minecraft:wind_charge 8'

# 4. Triệu hồi chiến mã mặc giáp Kim cương (chống farm drop) và cho Vanguard cưỡi
$RCON 'execute in minecraft:overworld run summon minecraft:horse 119.5 70.0 -244.5 {Tame:1b,PersistenceRequired:1b,DeathLootTable:"minecraft:empty",drop_chances:{saddle:0.0f,body:0.0f},Variant:0,CustomName:{text:"Valoria Warhorse",color:"gold"},equipment:{saddle:{id:"minecraft:saddle",count:1},body:{id:"minecraft:diamond_horse_armor",count:1}},Tags:["mc1_mount","mc1_mount_vanguard"]}'
$RCON "humanai attach Vanguard lancer aggressive 119.5 70.0 -244.5"
$RCON "humanai attach Malrec knight aggressive 127.5 70.0 -244.5"
$RCON "humanai mount Vanguard mc1_mount_vanguard"

# 5. Khởi tranh & đo MSPT trực tiếp
$RCON "humanai duel Vanguard Malrec"
sleep 15
$RCON "tick query"
docker logs --tail 50 minecraft-server-k9wwdh-mc-1 | grep "MC1-HUMAN-AI"

# 6. BẮT BUỘC DỌN SẠCH SAU TEST
for b in Vanguard Malrec; do
  $RCON "humanai detach $b"
  $RCON "player $b kill"
done
$RCON "kill @e[tag=mc1_mount]"
$RCON "forceload remove 112 -256 144 -224"
$RCON "list"
```

### Tiêu chí đạt (Pass Criteria)
- Log có `[MC1-HUMAN-AI] PVP_SKILL ... MACE_SMASH`, `SPEAR_STRIKE`, `TRIDENT_THROW`, `FIRE_CHARGE`, `MILK_CLEANSE` và `MATCH_REPORT {...}`.
- Khi NPC cưỡi ngựa tử trận: `execute if entity @e[tag=mc1_mount_vanguard]` phải trả về `Test failed` (tự hủy hoàn toàn, không rơi yên/giáp).
- `/tick query`: `Average time per tick < 20ms` (`20.0 TPS`).

### Kiểm thử Bram `MOVE` (F-1..F-11 & `SaveGuard` — chỉ chạy trên server test tách biệt)
`SaveGuard` (`SaveGuard.java` + mixin `ChunkMapSaveGuardMixin`) chặn lưu sớm (`ChunkMap.saveChunkIfNeeded`) **chỉ đối với job `MOVE`** (gom qua `BuilderJobManager.markSaveGuardBlock`, gồm khối tháo/đặt, giàn giáo `tempScaffolding` và rương hoàn trả `refundEscrowToChest`) để không làm lệch rương vật liệu ngoài chunk khi chạy `BUILD`/`FLATTEN`. `SaveGuard` giữ chunk load bằng `TicketType` riêng `mc1_human_ai:save_guard` (không persist, miễn nhiễm `/forceload remove`), bỏ qua ghi sổ khi `save-off` (`level.noSave && !force`), gọi `ChunkMap.synchronize(true)` ở `AFTER_SAVE` trước khi ghi nguyên tử `mc1-builder-jobs.nbt`, và ghi log thời gian `SAVE_GUARD_FLUSH` / `BUILDER_AUTOSAVE_TIMING`. Khi lập kế hoạch `MOVE`, op rebuild lưu thêm `expectedPrev` là trạng thái gốc ô đích; `loadPersistedJobs` chỉ trừ `escrow` nếu ô đích thực sự bị đổi, không còn op tháo dỡ trùng vị trí, và sổ có `expectedPrev`. `tempScaffolding` được lưu vào sổ và dọn sạch khi khôi phục.

Chạy unit test Java cho `classifyMoveRebuildOp` và `shouldGuardMode`:
```bash
MC_CLASSPATH_DIR=/home/ubuntu/mc1-build-classpath bash scripts/test-human-ai-java.sh
```

Chạy script tự động `scripts/test-bram-move-f3.py` trên **máy test không phải production** (bật `BRAM_MOVE_ENABLED=true` chỉ trên máy test, secret riêng, không nối `dokploy-network`, không gọi `save-all` trước bất kỳ `SIGKILL` nào ở F-5/F-5b/F-7/F-7b/F-10/F-10b/F-11; dùng `--only` để chạy nhanh tập kịch bản cần kiểm tra):
```bash
python3 scripts/test-bram-move-f3.py \
  --host 127.0.0.1 --port 25575 --password "$TEST_RCON_PASSWORD" \
  --container <test-mc-container-name> --confirm-non-production
# Ví dụ chạy nhanh các kịch bản trọng yếu:
python3 scripts/test-bram-move-f3.py \
  --host 127.0.0.1 --port 25575 --password "$TEST_RCON_PASSWORD" \
  --container <test-mc-container-name> --tick-rate 80 \
  --only F-1,F-5b,F-10,F-10b,F-11 --confirm-non-production
```
- `F-10b`: đợi một lần autosave tự nhiên trong lúc `MOVE` (~20–35%), tiếp tục tới 50%, hủy, chờ 15s rồi `SIGKILL`; sau restart bắt buộc khôi phục `mode=MOVE` (`escrow > 0`), không dư và thiếu tối đa 5.
- `F-11`: `BLUEPRINT` (`wall_segment`) rút vật liệu từ rương ở chunk kế cận (cách 4 khối ≤ 12), `SIGKILL` sau 15–60s không `save-all`; so sánh tổng `built + chest` với jar nền trên `main`.
Script từ chối chạy nếu thiếu `--confirm-non-production` hoặc phát hiện tên container production `minecraft-server-k9wwdh`.

---

## 5. Bảo trì & Khám phá Code bằng CodeGraph

Dự án đã được cài sẵn **CodeGraph** (`~/.local/bin/codegraph`, tích hợp MCP cho Antigravity tại `~/.gemini/config/mcp_config.json`, rule tự động tại `.agents/rules/codegraph.md`, index cục bộ `.codegraph/` đã được thêm vào `.gitignore`):

```bash
# Xem bản đồ toàn bộ file & số lượng symbol
codegraph files

# Kiểm tra circular import
codegraph cycles .

# Khám phá theo chủ đề (trả nguồn code + blast radius + callers trong 1 lệnh)
codegraph explore "process_match_report combat harness nemesis"

# Xem chi tiết 1 symbol + caller/callee
codegraph node "HumanAiController.tickBot"
codegraph callers "adjust_reputation"
codegraph impact "MemoryStore.init"

# Đồng bộ lại chỉ mục sau khi sửa hoặc thêm file mới
codegraph sync
```
