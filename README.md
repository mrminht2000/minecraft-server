# mc1.nguyenngocminh.dev — Minecraft Vanilla+ QoL Server (Fabric 26.4.1 + Dokploy CI/CD)

Hệ thống Minecraft Server **Vanilla + QoL** (tối ưu cho nhóm ~4 người, đầy đủ mod quản lý **Inventory, Storage, Building Blueprint & Building**) quản lý hoàn toàn qua Git, tự động kiểm thử Modrinth, đóng gói Client Modpack (`.mrpack` + `.zip`) và triển khai lên **Dokploy** bằng **GitHub Actions CI/CD**.

---

## 1. Kiến trúc tổng thể & Chống DDoS / Chống dò server

```text
Người chơi (Client Fabric 26.4.1 dùng Modpack .mrpack / -mods.zip)
   │
   ├─► [Game TCP 25565] ──► Cloudflare DNS (CNAME, DNS-Only / Mây xám)
   │                           └─► TCPShield Edge (Chặn DDoS L4/L7 + Ẩn IP gốc VPS)
   │                                  └─► Proxy Protocol v2 ──► VPS iptables (DOCKER-USER chỉ mở cho IP TCPShield)
   │                                                              └─► Dokploy Compose: proxy (Velocity - 256MB RAM)
   │                                                                     └─► Modern Forwarding (mạng nội bộ mc-net)
   │                                                                            └─► Dokploy Compose: mc (Fabric 26.4.1 / Java 25)
   │                                                                                   ├─ FabricProxy-Lite (nhận IP thật từ Velocity)
   │                                                                                   ├─ EasyAuth (Đăng nhập bảo vệ Offline-mode)
   │                                                                                   ├─ Whitelist + Ledger (Rollback chống phá)
   │                                                                                   └─ RCON nội bộ ──► backup (itzg/mc-backup)
   │
   ├─► [BlueMap Web 3D] ──► mc1-map.nguyenngocminh.dev ──► Cloudflare Zero Trust Tunnel (cloudflared)
   │                                                          └─► http://mc:8100 (KHÔNG mở port 8100 ra public)
   │
   └─► [Simple Voice Chat UDP 24454] ──► Playit.gg UDP Tunnel / TCPShield Sentry Tunnel
                                            └─► Giữ IP gốc VPS ẩn hoàn toàn 100%
```

### Các lớp bảo mật chính cho Offline-mode (`online-mode=false`)
1. **Ẩn IP & Chống DDoS tầng mạng**:
   - Toàn bộ traffic game đi qua **TCPShield** (Free tier).
   - Script [scripts/update-tcpshield-firewall.sh](scripts/update-tcpshield-firewall.sh) khóa chặt cả **UFW** lẫn chuỗi **`DOCKER-USER`** của `iptables` (tránh lỗi mặc định Docker bỏ qua UFW), **DROP 100%** mọi kết nối trực tiếp vào port `25565` không xuất phát từ dải IP chính thức của TCPShield (`https://tcpshield.com/v4/`).
   - **Velocity Proxy** xử lý `haproxy-protocol = true` (Proxy Protocol v2) ở rìa và cô lập hoàn toàn container `mc` trong mạng Docker nội bộ `mc-net`.
2. **Chống dò server (Shodan / Copenheimer / Masscan)**:
   - Tắt `query` trên cả Velocity & Fabric, bật `sample-players-in-ping = false`, `announce-forge = false`, `HIDE_ONLINE_PLAYERS=TRUE`, `login-ratelimit = 3000`.
   - RCON (`25575`) chỉ mở trong mạng nội bộ Docker (`mc-net`), **tuyệt đối không publish ra host**.
   - Bật `ENABLE_WHITELIST=TRUE` và `ENFORCE_WHITELIST=TRUE`.
3. **Bảo vệ tài khoản không chính thức (Offline-mode)**:
   - **EasyAuth**: Bắt buộc `/register <mật_khẩu> <mật_khẩu>` và `/login <mật_khẩu>` ngay khi vào game; chống giả mạo tên OP/Admin.
   - **Velocity + FabricProxy-Lite**: Chuyển tiếp IP thật của người chơi đi qua TCPShield bằng modern forwarding (`VELOCITY_SECRET`).
   - **Skin Restorer (`skinrestorer`)**: Đổi và hiển thị skin cho tài khoản không chính thức bằng lệnh `/skin <tên_hoặc_url>`.
   - **Ledger**: Ghi log & khôi phục (rollback) block/rương tương đương CoreProtect.

---

## 2. Thống kê Mod (Vanilla+ QoL chuyên sâu Inventory, Storage & Building)

> Tất cả mod dưới đây đã được **xác thực trực tiếp qua Modrinth API cho Fabric `26.4.1`**. Vì bộ modpack có kèm các mod Storage/Building Vanilla+ (`toms-storage`, `easy-shulker-boxes`, `travelersbackpack`, `building-wands`, `trade-cycling`), cả 4 người chơi chỉ cần cài 1 lần file `.mrpack` hoặc `-mods.zip` do GitHub Actions xuất sẵn.

### A. Nhóm Quản lý Inventory, Storage & Crafting
| Mod (Modrinth Slug) | Chạy ở | Công dụng nổi bật |
| :--- | :---: | :--- |
| **`toms-storage`** | Server + Client | **Tom's Simple Storage**: Nối toàn bộ rương/thùng gỗ Vanilla thành **1 kho trung tâm có thanh tìm kiếm & Crafting Terminal**, giữ nguyên thẩm mỹ gỗ Vanilla. |
| **`easy-shulker-boxes`** | Server + Client | Mở Shulker Box & Ender Chest trực tiếp ngay trong inventory bằng chuột phải, bỏ/lấy đồ nhanh mà không cần đặt ra đất. |
| **`travelersbackpack`** | Server + Client | Balo đeo lưng mở rộng kho đồ di động khi đi khai thác & xây công trình lớn. |
| **`inventory-profiles-next`** | Client | Tự động sắp xếp túi đồ/rương 1 chạm, **tự refill block/công cụ đang cầm khi xây nhà**, khóa cố định ô đồ. |
| **`item-scroller`** | Client | Kéo thả, di chuyển và chế tạo hàng loạt cực nhanh (cùng tác giả với Litematica). |
| **`inventory-sorting`** | Server + Client | Sắp xếp rương & túi đồ phía server bằng chuột giữa hoặc lệnh `/sort`. |
| **`crafting-tweaks`** | Server + Client | Cân bằng đều nguyên liệu, xoay công thức, xóa nhanh bàn chế tạo chỉ bằng 1 nút bấm. |
| **`shulkerboxtooltip`** | Server + Client | Soi toàn bộ vật phẩm bên trong Shulker Box / Ender Chest ngay trên tooltip. |
| **`jei`** | Server + Client | Tra cứu công thức chế tạo nhanh & tự động nạp nguyên liệu vào bàn chế tạo. |
| **`mouse-tweaks`** | Client | Kéo chuột rải/gom vật phẩm trong rương và túi đồ mượt mà. |

### B. Nhóm Building Blueprint & Building Tools
| Mod (Modrinth Slug) | Chạy ở | Công dụng nổi bật |
| :--- | :---: | :--- |
| **`litematica`** (+ `malilib`) | Client | **#1 Building Blueprint / Schematic**: Chiếu bản vẽ 3D hologram, xây theo từng tầng (layer-by-layer), xuất danh sách vật liệu cần chuẩn bị (Material List). |
| **`tweakeroo`** | Client | Xoay hướng block chính xác (Flexible/Accurate Placement cho cầu thang, piston, observer), đặt hàng loạt, tự đổi công cụ sắp hỏng. |
| **`minihud`** | Client | Dựng khung hình cầu/trụ/mái vòm để xây công trình tròn chuẩn xác, hiện ranh giới chunk, mức ánh sáng chống spawn quái, bán kính despawn farm. |
| **`servux`** | Server | Mod đồng hành chính chủ cho Litematica & MiniHUD: đồng bộ bounding box công trình, cấu trúc và metadata từ server sang client. |
| **`carpet`** | Server | Bật quy tắc `accurateBlockPlacement` giúp Litematica/Tweakeroo xoay hướng block chuẩn 100% trên multiplayer. |
| **`building-wands`** | Server + Client | Gậy xây dựng giúp đặt nhanh cả mảng tường, sàn, cột, hàng rào trong chế độ Survival (vẫn tốn đúng số block trong túi). |
| **`bridging-mod`** | Client | Xây cầu mượt kiểu Bedrock Edition (đặt block phía trước chân mà không cần lùi sát mép vực). |
| **`continuity`** | Client | Kính và kệ sách liền mạch (Connected Textures) giúp công trình đẹp hơn hẳn Vanilla. |

### C. Nhóm Tối ưu hiệu năng, Bảo mật & Vanilla+ QoL khác
- **Tối ưu server (100% chuẩn Vanilla/Redstone)**: `lithium`, `ferrite-core`, `krypton`, `scalablelux`, `alternate-current`, `clumps`, `servercore`, `chunky`, `spark`.
- **Tối ưu client (FPS & Shader)**: `sodium`, `iris`, `lithium`, `ferrite-core`, `entityculling`, `immediatelyfast`.
- **Survival QoL & Tiện ích**: `trade-cycling` (đổi trade dân làng 1 click), `universal-graves` (chết tạo bia mộ giữ đồ), `essential-commands` (`/home`, `/tpa`, `/back`, `/spawn`), `rightclickharvest` (thu hoạch & tự trồng lại), `quickleafdecay` (lá rụng nhanh), `jade` (xem thông tin block/mob), `appleskin` (độ no), `xaeros-minimap` + `xaeros-world-map` (bản đồ mini/thế giới), `zoomify`, `modmenu`.
- **Mở rộng**: `simple-voice-chat`, `bluemap`.

---

## 3. Hướng dẫn triển khai CI/CD với Dokploy (Step-by-Step)

### Bước 1: Tạo Compose Service trên Dokploy
1. Trên **Dokploy Dashboard** → vào Project của bạn → **Create Service → Compose**.
2. Chọn nguồn **GitHub** → kết nối repository chứa code này:
   - **Branch**: `main`
   - **Compose Path**: `./docker-compose.yml`
   - *(Khuyên dùng)* **Tắt** mục `Auto Deploy` trên Dokploy nếu bạn muốn deploy đi qua cổng kiểm thử Modrinth của GitHub Actions trước (xem Bước 2). Nếu bạn thích deploy thẳng mỗi khi push thì giữ `Auto Deploy` bật.
3. Mở tab **Environment** của Compose service trên Dokploy, copy toàn bộ nội dung file [.env.example](.env.example) dán vào và điền các giá trị thật:
   - `RCON_PASSWORD` và `VELOCITY_SECRET`: tạo bằng `openssl rand -hex 24`.
   - `WHITELIST_USERS` và `OPS_USERS`: điền tên tài khoản 4 người chơi.
   - `VOICE_HOST`: địa chỉ UDP tunnel từ Playit.gg (hoặc TCPShield Sentry Tunnel).
   - Nếu bật BlueMap qua Cloudflare Tunnel: đặt `COMPOSE_PROFILES=tunnel` và điền `CLOUDFLARE_TUNNEL_TOKEN`.
4. Nhấn **Deploy** lần đầu trên Dokploy.
   - Tất cả dữ liệu thế giới được lưu trong Docker Named Volumes (`mc-data`, `proxy-data`, `mc-backups`) nên **an toàn tuyệt đối** mỗi khi Dokploy redeploy. Bạn cũng có thể cấu hình thêm **Volume Backups** trực tiếp trên giao diện Dokploy để đẩy `mc-data` lên S3 / Cloudflare R2.

### Bước 2: Kết nối GitHub Actions CI/CD → Dokploy
Vào GitHub Repo → **Settings → Secrets and variables → Actions** và thêm 3 secrets sau để GitHub Actions chỉ gọi Dokploy redeploy **sau khi kiểm thử Modrinth API & YAML/TOML thành công**:

| Secret Name | Bắt buộc | Cách lấy trên Dokploy |
| :--- | :---: | :--- |
| `DOKPLOY_URL` | Có | URL bảng điều khiển Dokploy, ví dụ `https://dokploy.nguyenngocminh.dev` (không có `/` cuối) |
| `DOKPLOY_API_KEY` | Có | Dokploy → **Settings → Profile → API/CLI Keys → Generate** |
| `DOKPLOY_COMPOSE_ID` | Có | ID của Compose Service (lấy trực tiếp trên thanh URL khi mở service trong Dokploy) |

*(Hoặc thay bằng 1 secret duy nhất `DOKPLOY_WEBHOOK_URL` nếu bạn dùng Webhook URL của Dokploy).*

### Bước 3: Khóa Firewall TCPShield trên VPS chạy Dokploy (chạy 1 lần)
Vì Dokploy chạy Docker trên VPS, bạn cần khóa chuỗi `DOCKER-USER` để chặn toàn bộ scanner/DDoS đánh trực tiếp vào IP VPS (chỉ cho IP TCPShield vào port `25565/tcp`):
```bash
sudo ./scripts/update-tcpshield-firewall.sh
# Cài cron tự cập nhật dải IP TCPShield lúc 04:00 mỗi ngày
sudo tee /etc/cron.d/mc1-tcpshield-firewall <<'EOF'
0 4 * * * root /path/to/scripts/update-tcpshield-firewall.sh >/var/log/tcpshield-fw.log 2>&1
EOF
```

### Bước 4: DNS Cloudflare, TCPShield & Tinh chỉnh lần đầu
1. **TCPShield**: Tạo Network → Backend `<VPS_IP>:25565` → **bật Proxy Protocol v2** → thêm domain `mc1.nguyenngocminh.dev`.
2. **Cloudflare DNS**: Tạo `CNAME` cho `mc1` trỏ về `<network>.tcpshield.com`, chọn **DNS Only (Mây xám)**.
3. **Cloudflare Tunnel (cho BlueMap)**: Tạo tunnel trỏ `mc1-map.nguyenngocminh.dev` → `http://mc:8100`.
4. **Sau khi server chạy ổn định lần đầu**:
   - Bật đặt block chuẩn hướng cho Litematica/Tweakeroo bằng lệnh (qua console Dokploy hoặc trong game với quyền OP):
     ```text
     /carpet setDefault accurateBlockPlacement true
     ```
   - Chạy pre-gen map để triệt tiêu lag khám phá:
     ```bash
     ./scripts/pregen-world.sh 3000 1000
     ```

### Bước 5: Xuất gói Client Modpack cho 4 người chơi
```bash
git tag v1.1.0 && git push origin v1.1.0
```
GitHub Actions ([ci-modpack.yml](.github/workflows/ci-modpack.yml)) sẽ tự động phát hành lên **GitHub Releases**:
1. **`mc1-vanilla-qol-26.4.1.mrpack`** → Import 1 chạm trên **Prism Launcher / Modrinth App**.
2. **`mc1-vanilla-qol-26.4.1-mods.zip`** → Giải nén vào `.minecraft/mods/` cho **SKlauncher / TLauncher** (profile Fabric `26.4.1`).

---

## 4. Hệ thống AI NPC "Valoria Living World" (`qwen4-35B-A3B`)

Service `ai-director` (chạy song song trong Docker Compose, ~150 MB RAM, không ảnh hưởng TPS) kết nối trực tiếp vào `http://mllm-gateway:8090/v1` qua `dokploy-network` để điều khiển **10 nhân vật High Fantasy phương Tây**:

- **NPC God (`Seraph Aetherion` — Creative có Guardrails cứng)**: Gọi bằng `@god <câu hỏi>` hoặc `thần ơi ...`. Tự bay đến cạnh người chơi, giải đáp kiến thức game/mod, đổi sáng/tạnh mưa có cooldown, hồi máu/buff nhẹ, chỉ hướng biome, ban vật phẩm sinh tồn cơ bản (cấm tuyệt đối đồ hiếm) và tự biến mất sau 2 phút.
- **5 Roaming NPC (Tier 1 → Tier 4 Mini-Boss)**: `Garrett the Cutpurse`, `Riven Nightstalker`, `Vexia Duskbow`, `Sir Kaelen the Fallen`, `Rowan the Ranger` — tự spawn cách 45–80 block, cảnh báo/đòi lộ phí trước khi rút vũ khí đánh, rơi trang bị phù phép + Emerald và tính thưởng săn cướp!
- **4 Special Role NPC (Thương nhân / Thợ rèn / Giả kim / Sử gia)**: `Barnaby the Peddler` (mặc cả mở khóa hàng VIP), `Orin Ironforge` (trả thưởng săn cướp `!bounty`), `Lyra Starweaver` (giả kim), `Aldric the Chronicler` (kể biên niên sử thật của server từ SQLite).

### Lệnh nhanh trong game
- `!npc help` — Xem danh sách lệnh AI NPC
- `!npc spawn_traders` — Triệu hồi 4 NPC Hội Valoria tại vị trí căn cứ
- `!npc spawn_roaming [garrett|riven|vexia|kaelen|rowan]` — Gọi thử 1 Roaming NPC gần đây
- `@god ...` / `@barnaby ...` / `@orin ...` / `@lyra ...` / `@aldric ...` — Trò chuyện trực tiếp
- `!trades barnaby` / `!trade barnaby saddle` / `!pay garrett` / `!bounty` / `!rep`

> Chỉ cần điền `MLLM_API_KEY` và `MLLM_MODEL` (theo cấu hình từ `mllm-gateway`) vào tab **Environment** trên Dokploy là toàn bộ AI NPC hoạt động ngay!
