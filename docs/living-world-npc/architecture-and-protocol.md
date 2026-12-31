# 01. Architecture & Java ↔ Python Protocol

Tài liệu này đặc tả chi tiết kiến trúc 2 tầng (**Body Java 20 TPS** ↔ **Brain Python Async**), toàn bộ giao thức điều khiển qua RCON, bus sự kiện qua `latest.log`, định tuyến A*, công trình tạm và kiến trúc **Zero-Disconnect CI/CD**.

---

## 1. Tại sao tách 2 tầng Body (Java) và Brain (Python)?

| Trách nhiệm | Tầng thực thi | Tần suất | Lý do kỹ thuật |
|---|---|---|---|
| **PvP Micro, Ngắm bắn, Di chuyển, A\*, Thú cưỡi, Phản xạ sống còn, Chặn farm loot, Camp tạm** | **Java 25 Fabric Mod** (`mc1-human-ai`) chạy ngay trong `Server thread` | **20 lần/giây (50 ms/tick)** | Không độ trễ mạng; truy cập trực tiếp `ServerPlayer`, `EntityPlayerActionPack`, `MaceItem.canSmashAttack`, `DamageSource`, `Level` |
| **Điều phối Thế giới, LLM Routing, Trí nhớ SQLite FTS5, Tính cách, Grudge, Kinh tế, Harness tự học** | **Python 3.12 Async Sidecar** (`ai-director`) chạy container riêng | Sự kiện real-time + vòng lặp `3.0s` | Tách biệt hoàn toàn I/O mạng/LLM/DB khỏi main tick thread Minecraft → **LLM treo 30s cũng không bao giờ làm lag TPS server** |

### Thực thể NPC trong game
- **NPC chiến đấu, Đồng minh, God & Thương nhân dùng skin người chơi**: Sử dụng **Carpet Mod Fake Player** (`EntityPlayerMPFake`), gắn skin Fantasy **bất biến** qua `SkinRestorer` (`provider: "web"` + chữ ký mật mã Mojang đóng băng trong `ai-director/personas/pinned_skins.json` và bản sao PNG 64×64 tại `ai-director/skins/<npc_id>.png`). Không bao giờ tra theo username Mojang, nên skin không đổi khi chủ tài khoản gốc đổi skin.
  - Mod mang sẵn skin và chữ ký của cả 52 NPC (`mc1-npc-skins.json`, tạo bằng `scripts/pack-npc-skins.py` từ `pinned_skins.json`). `NpcSkins` trả lời thay Mojang khi Carpet hỏi hồ sơ của NPC, nên NPC có skin ngay từ gói tin đầu tiên. Server không gọi Mojang hay MineSkin cho NPC nữa; director chỉ ghi cùng skin đó vào file của SkinRestorer để file cũ không đè lên.
  - Máy người chơi vẫn tự tải ảnh từ `textures.minecraft.net` lần đầu thấy một skin: client gốc không nhận ảnh từ nơi khác.
- **Tự cân bằng đi ngủ (`players_sleeping_percentage`)**: `WorldDirector._sync_real_player_sleep_percentage()` tự tính lại `gamerule players_sleeping_percentage` mỗi khi số người chơi thật hoặc Fake Player thay đổi để việc ngủ qua đêm **chỉ tính người chơi thật**. Chỉ chạy khi `AI_SYNC_SLEEP_PERCENTAGE=true` (compose bật sẵn).
- **Thiết lập của mod (`ModConfig`)**: mọi thiết lập đọc một lần lúc khởi động theo thứ tự biến môi trường → `config/mc1-human-ai.properties` → mặc định. `HumanAiMod` nạp file trước khi tạo `HumanAiManager`, vì nhiều lớp giữ thiết lập trong trường `static`. Danh sách: [CONFIG.md](CONFIG.md).
- **Ai là OP với director (`_is_op`)**: tên có trong `OPS_USERS`, hoặc người có trong `ops.json` của server (level ≥ 2) theo đúng UUID đang chơi (`data get entity <tên> UUID`). Không đọc được file, không có hoặc sai câu trả lời thì không phải OP. Server offline vẫn có thể bị giả tên như trước.
- **Danh sách NPC theo YAML (`roster.py`)**: thiếu NPC nào thì tính năng cần NPC đó tự bỏ qua; mục YAML sai bị loại kèm cảnh báo khi khởi động, không làm hỏng director.
- **Điều phối spawn theo cụm (Phase G2/G3)**: Khi spawn roaming hoặc thương nhân thất bại cho một cụm (vd. đang đào hầm `y < 52`), cụm đó nghỉ `5 phút` (`roaming_retry_after` / `special_retry_after`), **không** ghi vào đồng hồ đã gặp NPC và lượt đó chuyển ngay sang cụm đến hạn kế tiếp. Nếu dimension của cụm không còn thương nhân nào khả dụng (vd. `Vesper` đang có mặt ở Nether), cụm đó được bỏ qua sang cụm kế tiếp. Miễn spawn PvP `180s` đầu tính riêng theo thời điểm vào server của từng người (`player_joined_at`). Ascension Trial luôn tôn trọng trần `AI_ROAMING_HARD_CAP`: nếu thiếu chỗ sẽ cho NPC lang thang không giao tranh rời đi trước; vẫn thiếu thì từ chối bằng lời.
- **Chặn GUI phản bội (`mc1_traitor` trên `onUseEntity`)**: Khi người chơi mang tag `mc1_traitor`, thương nhân quay mặt và chọn ngẫu nhiên không lặp trong **4 câu EN / 4 câu VI** theo `sp.clientInformation().language()`, nhắc người chơi trò chuyện trên chat để chuộc lỗi. Tương thích hai chiều với Python mới ↔ jar cũ.
- **Bong bóng chat 3D**: Dùng entity Vanilla `minecraft:text_display` gắn tag `mc1_bubble_*`, được `HumanAiManager.trackBubble()` bám theo đầu NPC ở **20 TPS** và tự `discard()` khi hết thời gian.
- **Tắt lời tự nói (`!quiet`, `!im lặng`; gõ lại hoặc `!quiet off` để mở)**: tag vanilla `mc1_quiet` trên người chơi, tự giữ qua restart. Hàm gửi trong `rcon_client.py` có tham số `ambient=True` cho lời NPC tự nói (khiêu khích, chuyện phiếm, chào sáng/tối, tin sự kiện chung) và loại người mang tag. Câu trả lời, báo giá, hợp đồng, cảnh báo trước khi đánh hay thu phí, kết quả nhiệm vụ/thử thách và lời God không bao giờ bị tắt. Bong bóng trên đầu NPC vẫn hiện nếu còn người khác ở gần muốn nghe.
- **NPC hiểu tiếng Việt, luôn trả lời tiếng Anh**: từ khóa đầu vào có cả hai thứ tiếng, còn mọi lời thoại, thông báo và biển hiệu chỉ có tiếng Anh. Mô hình ngôn ngữ lỡ trả lời tiếng Việt thì dùng câu dựng sẵn thay thế.
- **Thông báo gọn (`personas/messages.yaml`, HT.1/HT.2)**: Mọi thông báo hệ thống đi qua `MessageCatalog` (tối đa 90 ký tự/dòng không tính tên người/NPC, không lộ chỉ số nội bộ `%`/`HP`/`Armor`/`Lv.`/`Rank`/`Tier`/`±Rep`/`Trust`/`Favor`). Lời chào lần đầu gửi đúng 5 dòng, các lần sau 1–2 dòng, và lệnh `!guide` xem bản đầy đủ (tối đa 8 dòng). Các lệnh `!rep`, `!bond`, `!nemesis`, `!era`, `!safe` vẫn giữ đủ số liệu khi người chơi chủ động hỏi. Thông báo ngắn hạn (Second Wind, Adaptation tăng, lệnh đồng đội, warm-up `!afk`) đưa ra Action Bar. `promote_nemesis` trả `rank_up` để chỉ báo khi thật sự lên bậc (trần 1 bậc/24h); hạ Nemesis có nhiệm vụ chờ chỉ hiện tối đa 2 dòng chat.

---

## Optional helicopter controller

`AirSupport` is a separate server-authoritative controller, not an NPC/project spawn. The direct Fabric chat event handles `!airsupport`; fixed-size `mc1:air_hello_v1`, `mc1:air_input_v1` and `mc1:air_state_v1` payloads carry capability/physical mouse state only. `AirSupportPacketMixin` scopes restrictions to the active connection; six resource-pack item displays share a banked root pose. A world-local recovery journal precedes player mutation. No Python/RCON shooter identity or client damage request is accepted. [Full contract, offline trust and client install](air-support.md).

## 2. Hợp đồng Điều khiển: Python → Java (`/humanai` RCON API)

### Global spawn suppression

`!spawntoggle [on|off|status]` is backed by world-local Java persistence and a generation-fenced RCON facade. ON removes owned NPCs/merchants and cancels their active work; OFF permits only future spawning, never restores removed actors. `humanai spawntoggle`, `spawnnames <csv>`, `npccommand <epoch> <command>` and `spawnack <epoch>` retain the existing GAMEMASTER gate. Java loads policy before spawn hooks; Python handshakes before startup adoption. ON is fenced before draining long-running Python work. Carpet creation captures native request epochs; auxiliary scoreboard epoch tags and a persisted last-removal watermark reject unloaded old entities even after OFF/restart. See [Spawn Toggle](spawn-toggle.md) for the exact status format, ownership predicates, settlement protocol and failure recovery.


Tất cả lệnh được đăng ký tại [HumanAiCommands.java](../../mods-src/mc1-human-ai/src/main/java/dev/nguyenngocminh/mc1/humanai/HumanAiCommands.java) (yêu cầu quyền OP/RCON level 2):

| Lệnh `/humanai` | Tham số | Tác dụng trong `HumanAiManager` |
|---|---|---|
| `attach` | `<bot> <style> <stance> [<x> <y> <z>]` | Gắn bộ não 20 TPS cho Fake Player (`style`: `rogue`, `swordsman`, `archer`, `knight`, `lancer`, `reaver`, `voidwalker`, `cleric`, `hexblade`; `stance`: `patrol`, `warning`, `hostile`, `follow`, `guard`) |
| `detach` | `<bot>` | Gỡ AI, xóa thú cưỡi (`clearMount`), hoàn nguyên công trình tạm (`clearCamp`) |
| `stance` | `<bot> <stance> [<targetPlayer>]` | Đổi trạng thái tức thì (vd: từ `warning` → `hostile` khi người chơi từ chối nộp phí) |
| `policy` | `<bot> <gappleHp> <crit> <strafeFlip> <axeBreak> <usePearl> <antiPillar> <adaptLvl> [<squadId>]` | Đồng bộ 8 tham số cơ bản từ `CombatHarness` + ghép tổ đội (`squadId`) |
| `policyex` | `<bot> <cobweb> <waterMlg> <windCharge> <crossbow> <bait> <flank>` | Đồng bộ 6 tham số nâng cao (5 boolean + 1 float `0.0–1.0`) |
| `companion` | `<bot> <owner> <follow\|guard>` | Gắn quyền sở hữu đồng minh thuê (`Sera`, `Finn`, `Elara`, `Garrick`) |
| `mount` | `<bot> <mountTag>` | Cho NPC cưỡi entity mang tag `mountTag` (`Horse`, `Skeleton Horse`, `Camel` — `bot.startRiding(mount, true, true)`) và ràng buộc tự hủy khi chết/despawn |
| `unmount` | `<bot>` | Cho xuống ngựa và `discard()` thú cưỡi ngay lập tức (0 drop) |
| `biome` | `<player>` | Trả về chính xác ID Biome MC 26.4.1 nơi người chơi đứng (`BIOME minecraft:desert`, `BIOME minecraft:deep_ocean`...) dùng cho hệ thống Biome-Aware Spawn |
| `weakness` | `<bot> <fire\|ranged\|water\|crit\|daylight>` | Gắn điểm yếu Nemesis để Java cộng sát thương thưởng + hạt hiệu ứng khi bị khai thác |
| `duel` | `<botA> <botB>` | Bật `duelMode = true` cho 2 NPC đánh nhau trực tiếp 20 TPS (dùng cho **Faction Skirmish** & **Live PvP Arena Test**) |
| `yield` | `<bot> <0-90>` | NPC xin thua khi còn ngần ấy phần trăm máu |
| `endfight` | `<bot> <surrender\|fled>` | Người còn lại của một cặp đầu hàng hoặc bỏ chạy |
| `peaceful` | `<bot> <true\|false>` | NPC đến mời đấu: đòn đánh vào không gây sát thương mà báo `DUEL_STRUCK` |
| `race start` / `race stop` | `<bot> <player>` / `[<player>]` | Đua thuyền: `RACE_STARTED marks=5`, `ERR no_boat`, `ERR no_water`, `ERR in_combat` |
| `wreck` | `<player>` | Xác tàu gần nhất: `WRECK x z`, `ERR locate_cooldown sec=n`, `ERR not_found` |
| `mercy arm` | `<bot> <player>` | Director hứa trước: NPC này sẽ tha người chơi này. Không có lời hứa thì trận đấu diễn ra như bình thường. Trả `MERCY_ARMED` hoặc `ERR no_npc` |
| `mercy leave` / `mercy fight` | `<player>` | Kết thúc lúc NPC đang chờ tiền chuộc: NPC bỏ đi, hoặc đánh tiếp. Quá 20 giây không có lệnh thì mod tự cho NPC đi |
| `walkto` | `<bot> <targetPlayer>` | Kích hoạt lệnh đi tới người chơi bằng 3D A* Pathfinding |
| `emote` | `<bot> <nod\|bow\|salute\|taunt\|wave> <target>` | Diễn hoạt cử chỉ cơ thể nhìn về phía người chơi |
| `look` | `<bot> <target>` | Quay mặt tức thì về phía người chơi đang nói (Phase I3, duy trì `40 tick` khi không `HOSTILE`; bong bóng `"..."` chỉ hiện nếu LLM quá `1.2s`) |
| `camp` | `<bot> <bandit\|merchant\|herald>` | Dựng công trình dã chiến tạm (bỏ qua nếu có công trình người chơi trong `12m`) |
| `clearcamp` | `<bot>` | Hoàn nguyên 100% các block gốc của công trình tạm |
| `merchant` / `unmerchant` | `<bot> <villagerTag>` | Gắn/gỡ AI tự vệ, đi dạo & bắt sự kiện tấn công cho Thương nhân (chặn mở GUI với người chơi mang tag `mc1_traitor` do `ai-director` đồng bộ mỗi 60s khi `Valoria Guild rep <= -20`) |
| `merchantprice` | `<villagerTag> <player> <p1-p2-...> [<dealIndex> <dealPrice> <dealToken>]` | Giá riêng của người chơi trong cửa sổ giao dịch. Trả `PRICES set`, hoặc `PRICES deal_used` khi ưu đãi đã dùng trong cửa sổ |
| `beds` | `<x> <y> <z> <radius 1..16>` | Giường có mái quanh một điểm: `BEDS x,y,z,<0/1 có người nằm> ...`, `ERR unloaded` khi chunk chưa nạp |
| `merchantwalk` | `<bot> <target>` | Thương nhân đi lại gần người chơi gọi |
| `godhover` / `ungod` | `<bot> <summoner>` | Khóa `noGravity=true`, `abilities.flying=true`, bay lượn 20 TPS an toàn trần/tường quanh người triệu hồi |
| `godtrail` | `<player> <tx> <tz> <label>` | Vẽ dải **Guidance of Grace** vàng rực (`WAX_ON` + `FLAME` + `END_ROD` + `TOTEM_OF_UNDYING`) chạy 20 TPS liên tục `14 giây` bám theo người chơi + la bàn Action Bar |
| `recall` | `<player>` | Dịch chuyển an toàn tới chính xác Giường / Respawn Anchor / World Spawn qua `findRespawnPositionAndUseSpawnBlock` |
| `mend` | `<player> <pct>` | Phục hồi `pct` (vd: `0.35` = 35%) độ bền vật phẩm cầm trên tay chính cho nghi lễ **Mend Spark** |
| `combatcheck` | `<player> <windowSec>` | Kiểm tra chống combat-log (`15s`) trước khi cho phép `astral_recall` / `astral_tether` |
| `secondwind` | `<player> <true\|false>` | Kích hoạt phép cứu nguy **Second Wind** (trong `onAllowDeath`, chỉ cứu trước quái thường/môi trường khi `Favor >= 60`, tuyệt đối không can thiệp PvP/Boss) |
| `builder list\|save\|delete\|marker\|box\|estimate\|missing\|outline\|start\|resume\|cancel\|status\|audit` | `<args...>` | Điều khiển **Thợ Xây Hội Hoàng Gia `Bram`** (quản lý thư viện `.nbt` động `/data/mc1-blueprints/` & `/extras/blueprints/`, lưu công trình `@bram save`, xoay 4 hướng `north/east/south/west`, san phẳng, xây blueprint, di chuyển công trình, tự leo giàn giáo; `missing <bot>` trả vật liệu còn thiếu cho phần chưa xây, `outline <chủ>` hiện lại khung lần báo giá cuối; `audit <bot>` chỉ OP, trả read-only `mode`, `remaining`, `escrow`, `placed`, `done`, `paused`) |
| `activity` / `afk` / `notechat` | `<player> [on\|off]` | **Hệ thống Bảo hộ AFK / Auto-Farm & Sanctuary Bell 4 tầng**: trả về trạng thái `ACTIVE\|AFK\|AUTO_FARM\|MANUAL_AFK`, tọa độ Chuông gần nhất (`24 block`), bật/tắt `!afk` (10s warm-up ngoài giao tranh), đặt lại bộ đếm khi người chơi chat |
| `trackbubble` | `<host> <bubbleTag> <ticks>` | Bám bong bóng chat `text_display` trên đầu NPC ở 20 TPS |
| `testtarget` | `<bot> <target>` | Chỉ OP (phục vụ kiểm thử QA tự động): đặt một Carpet fake player làm mục tiêu `HOSTILE` với `duelMode=false` để kiểm chứng counter-tactics & điều kiện rời đi `60s`/`3m` giống trận thật (không dùng trên production). Kẹt được tính theo dịch chuyển ngang (`HpBlinkPolicy.isStuckStep`) kết hợp neo không tiến triển bán kính `1.5m` (`isWithinStuckAnchor`) khi không bơi/leo để cả nhảy tại chỗ lẫn đi qua đi lại trong phòng kín đều kích hoạt nav blink |
| `warn` | `<bot> <ticks 10..60> <kind>` | Báo trước một đòn mạnh (tư thế, âm thanh, hạt). Trả `WARN_OK <bot> <kind> AT <player>` hoặc lý do từ chối. Hủy khi NPC mất mục tiêu hoặc mất `>= 25%` máu tối đa (ít nhất `8`) trong lúc lấy đà; không có hai đòn mạnh liên tiếp |
| `wary` | `<bot> <STATE-STATE-...>` | NPC đã biết các mẹo này của người chơi (xem `pvp_tricks`): nhận ra sau `3s` thay vì `8s`. Jar cũ không có lệnh này, Python bỏ qua lỗi |
| `status` / `list` | `[<bot>]` | Kiểm tra trạng thái live của bot |
| `eventkey` | | Trả `EVENTKEY <32 ký tự hex>`: khóa của các dòng `PLAYER` (mục 3.1), mới sau mỗi lần server khởi động |

---

## 3. Hợp đồng Sự kiện: Java → Python (`latest.log` Structured Bus)

Thay vì mở socket phụ, `mc1-human-ai` ghi các dòng log có tiền tố cố định `[MC1-HUMAN-AI]` vào `latest.log`, và [log_watcher.py](../../ai-director/src/log_watcher.py) đọc bất đồng bộ mỗi `150ms` (tự xử lý log rotation theo inode):

| Event Log từ Java | Regex / Payload | Xử lý phía `WorldDirector` |
|---|---|---|
| `PROVOKED <bot> BY <player> FROM <oldStance>` | Bắn khi NPC ở trạng thái `WARNING`/`PATROL` bị người chơi (hoặc Sói nuôi / vụ nổ gần đó) tấn công | Chuyển sang `HOSTILE`, phát thoại phản ứng, cập nhật ký ức & Grudge |
| `MERCHANT_ASSAULT <bot> BY <player>` | Bắn mỗi khi Thương nhân bị người chơi đánh (không tính thú nuôi) | Cú đầu: chỉ cảnh cáo. Cú thứ hai trong `10s`: trừ mạnh danh vọng `valoria_guild`, gọi vệ binh. Bỏ qua khi thương nhân đó đang bị cướp phục kích |
| `KILLED <bot> BY <killer> MODE <FULL\|BASIC_ONLY\|NONE>` | Bắn trong `ServerLivingEntityEvents.ALLOW_DEATH` trước khi bot biến mất | Xác định chính xác chế độ rơi đồ, thưởng Nemesis/Trial/World Event/Bounty, ghi sử thi |
| `FIGHT_SHARES {json}` | Ngay trước `KILLED`: `total`, `own` và `ally` theo tên người chơi, `last`, `lastAlly` | Chia thưởng và tính bậc theo sát thương (`pvp_ranks.py`). Jar cũ không gửi: dùng `MODE` như trước |
| `SURRENDERED <bot> TO <player> MODE ... AT x y z DIM d` | NPC xin thua, không chết | Thưởng và bậc như khi hạ gục; sau đó NPC đi (`DISENGAGE_NEUTRAL ... REASON surrender`) |
| `DUEL_STRUCK <bot> BY <player>` | Đánh vào NPC đang mời đấu | Bắt đầu trận đấu tập |
| `SPAR_OUT <bot> VS <player>` | Đấu tập hai chọi một: một người đã thua, người kia đánh tiếp | Chỉ để theo dõi |
| `RACE_END <bot> VS <player> <WON\|LOST\|LEFT>` | Đua thuyền kết thúc | Thưởng lần thắng đầu mỗi ngày |
| `FIGHT_JOINED <bot> BY <player hoặc đồng đội>` | Người thứ 2 đến thứ 4, hoặc đồng đội được thuê, gây đủ 4 sát thương | Chỉ để theo dõi: mod đã tăng máu và sát thương cho NPC (`FightSharePolicy`) |
| `MERCY <bot> SPARES <player>` | Người chơi còn 2 tim (hoặc vừa bị chặn đòn chết) và NPC đã hứa tha | Hỏi tiền chuộc (`mercy_desk.py`) |
| `MERCY_REFUSED` / `MERCY_BETRAYED` / `MERCY_BROKEN <bot> BY <player>` | Đánh lại lúc đang hỏi / đánh lén sau khi được tha / người khác xen vào | Đánh tiếp; 3 ngày không tha; bỏ câu hỏi |
| `NPC_VICTORY <bot> OVER <victim>` | Bắn khi NPC giết được người chơi trong giao tranh thật | Thăng hạng **Nemesis** (`Rank + 1`), gán 1 trong 5 điểm yếu ngẫu nhiên, kích hoạt **15 phút Post-Death Grace** |
| `NPC_VICTORY_AFK <bot> OVER <victim>` | Bắn khi người chơi chết do NPC nhưng không phản kháng & bất động/AFK | **AFK-Death Guard**: NPC lập tức rút lui (chống spawn-camp), **không** tăng Nemesis/Grudge/Elo, khóa spawn PvP tới khi người chơi quay lại di chuyển `>10m` hoặc chat |
| `SPAR_END <bot> VS <player> <WON\|LOST\|LEFT>` | Đấu tập kết thúc (người chơi thắng, thua hoặc hòa) sau lệnh `humanai spar start <bot> <player>`; `spar check <player>` trả `SPAR_READY` hoặc `ERR <lý do>`, `spar stop [player]` kết thúc | NPC nói một câu rồi rời đi; không `KILLED`, `NPC_VICTORY` hay `MATCH_REPORT` |
| `DISENGAGE_NEUTRAL <bot> FROM <target> REASON <reason>` | HP.2: bắn khi NPC đi bộ khuất sau `60s` không còn người chơi trong `64m` hoặc `3m` hòa không sát thương sau khi thử hết cách đánh | Despawn sạch, lời nói trung tính (EN/VI), 0 thù hằn, không tính thắng thua |
| `TELEPORT <bot> move=<MOVE> combat=<true|false> cd_ticks=<ticks> dist=<d> tick=<serverTick>` | HP.3/HP.4: ghi lại mọi lần dịch chuyển (`ARCANE_BLINK`, `SHADOW_STEP`, `EMERGENCY_BLINK`, `VAULT`, `VEXIA_SHADOW_BLINK`, `ENDER_PEARL`, `CHORUS_DODGE`, `VOID_SAVE`, `AIR_EMERGENCY_BLINK`, `BUILDER_NAV_BLINK`, `DROWN_GUARD_RESCUE`) kèm tick server | Theo dõi và kiểm toán cooldown chia sẻ |
| `GOD_MODE <bot> -> HOVER|FOLLOW` | HP.5: God mặc định đứng thẳng lơ lửng tại chỗ gọi (`HOVER`), dừng trôi khi nói chuyện `10s` (`TALKING`), chỉ đi theo (`FOLLOW`, phía sau lệch 3.5m cao +2m) khi người gọi yêu cầu (`follow_player`/`stay_here`). Vận tốc ngang `<= 0.4 m/s`, đi xa tự tan thành ánh sáng 4 tick | Không còn vẽ bước chân đi bộ; gọi lại trong `24m` không dời chỗ. Đang đi theo mà được gọi hoặc nói chuyện thì vẫn đi theo; bị tường chắn `3s` thì hiện ra cạnh người chơi |
| `DISENGAGE <bot> FROM <target>` | Legacy jar cũ (giữ tương thích) | Xử lý như rời đi trung tính, 0 thù hằn |
| `GOD_SECOND_WIND <player>` | Bắn khi phép **Second Wind** của God cứu người chơi Đức Tin cao thoát chết trước quái thường/môi trường | Trừ `-25 Divine Favor`, đặt cooldown `24 giờ` và ghi sử thi thế giới |
| `WORKER_INTERRUPTED <bot> owner=<owner> reason=<reason>` | Bắn (throttle `10s`) khi thợ bị mob cắt ngang hoặc tạm dừng (`mob_attack`, `missing_materials`, `wrong_dimension`) | Lưu `last_interruption` để đưa vào ngữ cảnh trả lời của thợ trong `2 phút` tiếp theo (Phase I4; hỗ trợ fallback từ `PAUSED:` trên JAR cũ) |
| `MATCH_REPORT <json>` | JSON telemetry toàn trận đấu | Đưa vào `combat_harness.process_match_report()` (chạy offline ngay lập tức + xếp hàng `reflection_queue`) |
| `MATCH_DRAW <reason> <json>` | Trận kết thúc không ai thắng (NPC rời đi). Cùng nội dung với `MATCH_REPORT` | Lưu vào `match_draws`, ghi mẹo đã dùng; không tính thắng thua, không đổi chiến thuật |
| `SEES_THROUGH <bot> <player> <STATE>` | NPC nhận ra mình đang bị đánh từ chỗ không đánh trả được và thôi mắc bẫy | Chỉ để theo dõi |
| `CHALLENGE <bot> TO <player>` | Người chơi đang chèo thuyền, bơi, bay hoặc cưỡi: NPC chỉ thách đấu (mỗi `30s`), không đánh trước | NPC nói một câu thách đấu |
| `DISMOUNTED <bot> at <x, y, z> why=<no_sight\|stuck\|idle>` | NPC cưỡi thú mất dấu đối thủ ở gần, hoặc đứng yên một chỗ khi muốn đi, quá `3s` (ngựa không qua được góc nhà, cửa hẹp): bỏ thú cưỡi, đi bộ tiếp | Chỉ để theo dõi |
| `PVP_SKILL <bot> <skill> ...` | Audit log kỹ năng (`MACE_SMASH`, `SPEAR_STRIKE`, `TRIDENT_THROW`, `FIRE_CHARGE`, `MILK_CLEANSE`, `VOID_BLINK_SAVE`) | Theo dõi và kiểm thử đấu trường trực tiếp |
| `BIG_MOVE <bot> <kind> WARN\|LAND\|CANCEL` | Đòn mạnh: lấy đà khoảng `1s` rồi mới đánh. Đòn của mod: `mace`, `spear`, `fire_charge`. Đòn của director bắt đầu bằng `humanai warn <bot> <ticks> <kind>`: `spell_snare` (Vexia), `spell_wraith` (Kaelen), `spell_cinder` (Malakor), `spell_sentinels`, `spell_ash` (Ignis), `spell_collapse`, `spell_dark` (Malrec) | `LAND`: Python áp hiệu ứng, chỉ lên người còn trong `5.5` khối. `CANCEL` (trúng đòn nặng, mất mục tiêu): bỏ. Mod cũ không có lệnh `warn`: Python tự báo bằng hạt, tiếng và chờ `1s` |
| `COMBAT_CUE <bot> <player> <code>` | HT.3: 13 mã tình huống (`KITED`, `FLEEING`, `RETURNED`, `HIGH_GROUND`, `HIDING`, `TRAPPED`, `SHIELDED`, `PLAYER_HEALS`, `BIG_HIT`, `COMBO`, `NPC_LOW`, `ALLY_DOWN`, `LONG_FIGHT`), đã áp giới hạn nhịp `20s`/NPC, `60s`/mã, `12s`/squad, im `10s` sau chat, tắt với AFK/chết | Python chọn câu không lặp 2 lần gần nhất (ưu tiên câu LLM soạn sẵn, fallback tĩnh); jar mới + Python cũ bỏ qua dòng log lạ, jar cũ + Python mới NPC im lặng |
| `COMBAT_SNAPSHOT <json>` | HT.4: telemetry thuần của trận (không có chat text), ghi lúc bắt đầu trận và mỗi `60s` | Python dùng để gọi LLM soạn sẵn câu thoại (tối đa `4` lần/trận, cách `>=90s`, dùng chung theo squad) |

Các trường tùy chọn của `MATCH_REPORT`/`MATCH_DRAW` (jar cũ không có, Python coi như không biết): `states` (số giây NPC ở từng trạng thái), `dmgByState` (sát thương NPC nhận theo `"TRẠNG_THÁI:nguyên nhân"`, gồm cả đòn kết liễu), `pitSec`, `kill` (`type`, `state`, `dmg`). Trạng thái: `CAN_HIT`, `CHASING`, `NO_PATH`, `NO_LINE`, `HELD`, `TOO_FAR`, `BUSY_WITH_MOB`.

### 3.1 Người chơi nói, vào, ra và chết (`PLAYER`)

Mod tự ghi một dòng cho mỗi sự kiện của người chơi thật, nên director chạy được cạnh mod chat, mod rank, cầu nối Discord và Floodgate (tên có dấu chấm ở đầu):

```
[MC1-HUMAN-AI] PLAYER <khóa> {"kind":"chat","name":".Anna","text":"!guide"}
```

- **`kind`**: `chat`, `join`, `leave`, `death`. Fake player của Carpet không bao giờ có các loại này; khi nó chết thì là `npc_death` (để biết thương nhân đã chết). `name` là tên trong profile, không có rank hay biệt danh.
- **`text`**: chat đúng như người chơi gõ, tối đa `256` ký tự; mọi ký tự ngoài ASCII in được đều viết dạng `\uXXXX` nên không thể xuống dòng hay thoát khỏi JSON. Với `death` là câu của game (`Anna was slain by Zombie`), dùng loại quái thay cho tên riêng và không có tên vũ khí.
- **Không ghi**: `/me`, `/say`, `/msg`, lệnh, và tin mà mod khác đã chặn (bị cấm chat, kênh riêng). Mod chat nào chặn tin gốc rồi tự phát lại thì NPC không nghe được.
- **Khóa**: director hỏi `humanai eventkey` qua RCON, hỏi lại sau mỗi kết nối mới và khi gặp khóa lạ. Dòng sai khóa bị bỏ, kể cả khi ai đó đưa được ký tự xuống dòng vào log (tin Discord nhiều dòng, vật phẩm từ creative). Khóa nằm trong `latest.log`: đừng cho người chơi đọc log của server đang chạy.
- **Không xử lý hai lần**: mod có khóa thì director bỏ qua dòng gốc của game (`<Anna> hi`, `joined the game`, ...). Mod cũ không có lệnh này thì director đọc dòng gốc như trước.
- **Tên**: 1 đến 16 ký tự trong `A-Z a-z 0-9 _ . + -`, có ít nhất một chữ, số hoặc `_` (`PLAYER_NAME` trong `rcon_client.py`): đó là những tên đứng được trong lệnh như một từ. Người có tên khác (`@a`, `*Anna`) vẫn chơi bình thường nhưng NPC không nghe; director ghi một cảnh báo khi họ vào.

### Ví dụ payload `MATCH_REPORT` thực tế từ server
```json
{
  "bot": "Vanguard",
  "player": "Malrec",
  "won": false,
  "duration": 20.6,
  "dmgDealt": 39.7,
  "hits": 7,
  "meleeDmg": 0.0,
  "rangedDmg": 0.0,
  "otherDmg": 87.5,
  "blocks": 1,
  "avgDist": 8.0,
  "heightDiff": 1.24,
  "unusedGapples": 0,
  "usedFire": false,
  "sprintedAway": false,
  "burstDps": 4.25,
  "adapt": 0,
  "dmgByType": {
    "mace_smash": 30.0,
    "player": 57.5
  },
  "vehicleTraps": 0,
  "trapBreaks": 0,
  "retreats": 2,
  "noLosHits": 0,
  "disengaged": false,
  "maceSmashes": 0,
  "spearHits": 7,
  "shieldBreaks": 0
}
```

---

## 4. 3D Grid A\* Pathfinding, Unstuck & Công trình Tạm

### 4.1 Định tuyến & Thoát kẹt ([HumanPathfinder.java](../../mods-src/mc1-human-ai/src/main/java/dev/nguyenngocminh/mc1/humanai/HumanPathfinder.java))
- **Bounded 3D A\***: Giới hạn mở rộng tối đa theo ngân sách CPU mỗi bot, tự tránh lửa, lava, xương rồng, vực sâu; tự mở cửa gỗ (`DoorBlock`) và cổng rào (`FenceGateBlock`) khi đi qua làng/căn cứ.
- **Đóng cửa sau lưng**: cửa, cổng rào, cửa sập do NPC mở được đóng lại ngay khi không còn ai đứng trong đó (`DoorCloseTracker`, sớm nhất `0.7s` sau khi mở; server tắt thì đóng hết). NPC đứng yên nhìn cửa thì không mở. Cửa người chơi để mở thì NPC không động vào.
- **Mọi NPC đánh trả quái**: thương nhân (gồm Valen, Orin) tự vệ trước quái nhắm vào mình trong `24` khối có đường ngắm, và mọi quái trong `6` khối; quái ở xa thì bắn tia sáng. NPC lang thang đánh lại con quái đã đánh mình, cả Slime, Phantom, Ghast và Shulker. Rowan chủ động săn trong `28` khối. Enderman và Zombified Piglin chỉ bị đánh khi đã nhắm vào ai đó. Thợ thuê không bị quái nhắm nên không đánh.
- **Unstuck theo năng lực nhân vật** (chỉ kích hoạt khi bị kẹt lâu, có hồi chiêu + thông báo):
  - `ARCANE_BLINK` (Pháp sư/Voidwalker/Endgame): Dịch chuyển ngắn kèm hạt `PORTAL`.
  - `SHADOW_STEP` (Sát thủ/Rogue): Lướt bóng tối vòng sau chướng ngại.
  - `CLIMB_PILLAR` (Chiến binh/Thường): Đặt block tạm tự hoàn nguyên để leo vượt tường/hố.

### 4.2 Công trình Dã chiến Tạm ([NpcCampManager.java](../../mods-src/mc1-human-ai/src/main/java/dev/nguyenngocminh/mc1/humanai/NpcCampManager.java))
- Trước khi dựng, quét bán kính **`12 block`**: nếu phát hiện bất kỳ block công trình của người chơi (giường, rương, lò, bàn chế tạo, cửa, kính, gạch nhân tạo...) → **hủy dựng trại** để bảo vệ tuyệt đối công trình người chơi.
- Lưu toàn bộ `(BlockPos, originalBlockState)` vào bộ nhớ; khi NPC chết, despawn hoặc server shutdown → **hoàn nguyên 100%** từng block về trạng thái nguyên bản.

### 4.3 Vùng được bảo vệ (`EditGuard` + `EditGuardPolicy`, `MC1_NPC_CLAIM_GUARD=true`)
- **Một câu hỏi trước khi NPC đổi block, mở rương hay mở cửa:** người mà NPC làm thay có được tự làm việc đó ở đây không? `mayEdit(level, pos, tên)` cho block, `mayUse(level, pos, tên)` cho rương (cả hai nửa rương đôi) và cửa. Tên `null` nghĩa là không ai ra lệnh: đánh nhau, dựng trại, cửa của NPC không ai thuê.
- **Hỏi theo thứ tự:**
  1. `ServerLevel.mayInteract`: spawn protection và world border như vanilla, OP được miễn.
  2. [Common Protection API](https://github.com/Patbox/common-protection-api), chỉ khi mod `common-protection-api` có mặt (thường nằm sẵn trong jar của mod khác). Gọi bằng reflection nên mod không phụ thuộc vào nó. Block nằm trong claim thì câu trả lời ở đây là cuối cùng.
  3. `PlayerBlockBreakEvents.BEFORE` của Fabric API, cho mod claim không dùng API trên. Người hỏi là một `FakePlayer` mang UUID của chủ, tay không, chế độ sáng tạo, để mod đào cả vỉa không coi câu hỏi là một cú đào thật. `UseBlockCallback` và `AttackBlockCallback` không được gọi, vì nhiều mod làm việc thật ngay trong đó.
- **Không ai ra lệnh:** không đổi gì trong bất kỳ claim nào; cửa chỉ mở khi khách lạ cũng mở được. Cửa trên đường của NPC đang được thuê thì tính theo quyền của chủ thuê.
- **Lỗi khi hỏi là từ chối**, ghi log `CLAIM_CHECK_FAILED` nhiều nhất mỗi phút một lần. Câu trả lời được nhớ `20` tick theo từng block, người và loại việc, không theo chunk vì ranh giới claim có thể cắt ngang chunk.
- **Khi bị từ chối:** Bram không báo giá và không nhận tiền (`ERR no_permit x y z`), đang làm thì dừng với `no_permit@x,y,z`. Dorin dừng như gặp vật cản (`obstacle:no_permit`), hoặc đi vòng khi chủ offline. Tomas và Mira bỏ qua phần đó và nói một lần (`no_permit`). Rương của hợp đồng mà chủ không còn được mở thì hợp đồng dừng (`chest_no_permit`), đợi chủ nói `continue`.
- **Không hỏi khi NPC dọn đồ của chính mình:** hoàn nguyên trại và block tạm, đóng cửa đã mở, tháo giàn giáo, dọn rương mod đã đặt.
- **Chưa bao gồm thực thể:** cho thú ăn, dời Villager và đánh nhau không hỏi mod claim.

---

## 5. Kiến trúc Zero-Disconnect CI/CD & Soft-Reload Adoption

Để triển khai bản cập nhật `mc-1` hoặc `ai-director` mà **người chơi không bị văng ra màn hình chính**:

```mermaid
sequenceDiagram
    actor Player
    participant Proxy as Velocity + Mc1ReconnectPlugin
    participant Limbo as PicoLimbo (0% CPU)
    participant MC as Fabric mc-1
    participant AI as ai-director

    Note over MC: Dokploy restart mc-1 (~60s) để cập nhật mod Java
    MC-->>Proxy: Kicked / Server restarting
    Proxy->>Proxy: Kiểm tra Whitelist/Ban (chỉ giữ người hợp lệ)
    Proxy->>Limbo: Chuyển êm sang phòng chờ Limbo ("Server updating...")
    loop Mỗi 2 giây
        Proxy->>MC: Ping cổng nội bộ mc:25565
    end
    MC-->>Proxy: Ready (Done!)
    Proxy->>MC: Tự động đưa Player trở lại đúng vị trí cũ
    Note over AI: Khi chỉ restart ai-director (~5s)
    AI->>MC: startup_cleanup() phát hiện NPC đang sống -> Soft-Reload Adoption (không despawn!)
```

---

## 6. Nhịp Spawn theo Nhóm Người chơi & Phanh theo Tải (`cluster_players` / `mspt` — Phase G1–G4)
- Hàm thuần `cluster_players(positions, radius=96.0)` gom các người chơi cùng dimension và cách nhau `< radius` (tính bắc cầu) thành các nhóm độc lập. Nhờ đó, nhịp spawn mở rộng theo số nhóm thay vì một biến chung toàn server.
- `humanai snapshot` bổ sung `mspt=<số>` trên dòng header (tương thích ngược với parser Python cũ). Phía `ai-director`, khi `mspt > 40` tạm dừng spawn mới; khi `mspt > 45` liên tục `30s` sẽ cho rời đi NPC roaming không giao tranh ở xa người chơi nhất. Khi thiếu `mspt` (chạy trên JAR cũ), phanh được bỏ qua.
- **Gộp tin nhắn (Phase I2)**: Khi NPC đang trả lời tin đầu của người chơi, các tin kế tiếp được gộp thành **một** lượt tiếp theo (không thêm độ trễ cho tin đầu). Lệnh bắt đầu bằng `!`, `accept` của Astral Tether và phản đối bình minh/trời quang (`không`/`phản đối`/`no`) luôn chạy ngay qua luồng bypass, không bị gộp hay bỏ. Tin gửi trong lúc chờ cooldown được trả lời khi hết cooldown. Câu hỏi hoặc lời từ chối không bao giờ mua hàng, trả phí cho God hay mở Trial: NPC báo giá, người chơi đáp `yes` hoặc ra lệnh rõ ràng thì mới thực hiện.

---

## 7. `NpcNavigator` Dùng Chung & Chống Kẹt 5 Bậc (Phase H0.2)
- **`H0NavigatorPolicy` + `NpcNavigator`**: chia đường dài thành từng chặng `32–48` khối, chạy A* **chỉ trên chunk đã load** (`level.isLoaded`, không bao giờ ép load chunk đồng bộ), có ngân sách nút A* toàn cục mỗi tick (`2400` nút/tick).
- **Một bộ tìm đường cho mọi NPC** (`NpcNavigator.findPathLoadedOnly` + `takeStep`; `HumanPathfinder` chỉ còn luật ô đứng được và thoát kẹt). Bậc cao hơn `1.2` khối (hàng rào, tường đá, cổng đóng) không tính là bậc bước lên; rơi tối đa `5` khối (hơn `3` thì tốn điểm), hố rộng `1–3` khối thì chạy nhảy qua (trên dung nham chỉ `1` khối); thang, dây leo, giàn giáo và cửa sập đi được cả lên lẫn xuống; magma và mạng nhện đi được nhưng tốn điểm; không đi sát dung nham khi còn đường khác, không chạy nhanh cạnh chỗ nguy hiểm hoặc trước mép rơi.
- **Giữ chân khi đánh** (`HumanAiController.keepFooting`, `isDirectWaySafe`): NPC chỉ lao thẳng khi mặt đất tới đối thủ an toàn, nếu không thì đi theo đường A*; đi vòng, lùi hoặc né không bước xuống dung nham hay hố sâu hơn `2` khối. Chỉ tìm chỗ nấp khi bị người chơi đánh trúng trong `10s` gần nhất; người chỉ chạy hoặc đứng sau nhà thì bị đuổi theo.
- **Đồng đội bị bỏ xa hơn `8` khối** thì vừa chạy vừa nhảy trên đoạn đường thẳng, giống người chơi.
- **Địa hình & Đóng cửa tự động**: hỗ trợ thang, dây leo, scaffolding, cửa sập, slab, cầu thang, nước (tái dùng `NpcWaterHelper`/`HpSwimPolicy`), và tự đóng lại cửa gỗ/cổng rào/cửa sập sau `20` tick để gia súc không thoát.
- **Phương tiện tạm (`mc1_mount`)**: ngoài giao tranh hỗ trợ bơi (`<16m`), thuyền (`>=16m` mặt nước thoáng), ngựa (`>=48m` đất bằng khi mở khóa), Elytra (`>=96m` cho Kestrel khi mở khóa); tự hủy khi xuống/kẹt/vào giao tranh/khởi động lại/tắt server.
- **Thoát kẹt 5 bậc (`<= 200` tick / `10s`)**: (1) tính lại đường tránh ô kẹt → (2) nhảy/lách/mở cửa → (3) đặt khối tạm tự gỡ → (4) blink tới điểm kế tiếp trên đường đã tính → (5) blink về điểm neo và ghi log `[MC1-HUMAN-AI] NAV_RESCUE`. Bậc 4–5 tôn trọng cooldown `HpBlinkPolicy` và chặn blink vào vùng Bell người khác khi `MC1_BUILD_OWNERSHIP=true`.
- **Tự thoát hang (`NpcNavigator.wayOut`, số liệu ở `H0NavigatorPolicy`)**: khi đường tìm được không tới đích và NPC `5s` không lại gần đích hơn (đích tự di chuyển thì không tính; đứng kẹt thì chỉ `3s`), NPC đứng lại và tìm một lối ra thật với tối đa `60000` ô, rải đều `500` ô/tick mỗi NPC và `1000` ô/tick cho tất cả. Có lối đi bộ thì đi hết lối đó, kể cả lúc đầu phải đi xa đích; không có mà phía trên là trời trống (tối đa `40` khối) thì leo lên: Bram bằng giàn giáo rồi tự dỡ, NPC khác bằng khối gỗ tạm tự biến mất. Bế tắc `20s` thì dịch chuyển tới cạnh đích (`NAV_RESCUE`). Không đào khối nào. Khi đang đánh nhau thì không tìm lối ra; NPC thù địch chỉ tìm khi không thấy người chơi và không bị đánh trong `10s`, và khi dịch chuyển thì đáp cách người chơi ít nhất `5` khối. Log: `NAV_WAY <tên> steps= cells= ticks=` (`steps=0` là không có lối).
- Đã nối vào thương nhân (`tickMerchantWalk`) và NPC lang thang thân thiện ngoài giao tranh (`HumanAiController`). Đồng đội và Bram sẽ chuyển sang ở `H5` / `H6`.

### NPC sinh động khi rảnh (`NpcIdleLife` + `NpcIdlePolicy`, `MC1_NPC_IDLE_LIFE=true`)
- **Áp dụng**: thương nhân ghé thăm và NPC thân thiện (`PATROL`) ngoài giao tranh. Không áp dụng cho God, NPC PvP, đồng đội, thợ và Bram khi đang có việc.
- **Chỉ khi có người chơi thật trong `24` khối** cùng dimension. Không có ai thì NPC đứng yên và chỉ kiểm tra lại mỗi `20` tick.
- **Hành động**: nhìn quanh, nhìn người chơi, vung tay, nhún chào, gõ nhẹ vào rương/bàn chế tạo/chuông/hoa... gần đó (không mở, không rung chuông, không đổi khối), ngồi nghỉ `20–60s` trên cầu thang/slab/mặt đất. Thương nhân đi dạo `3–6` khối trong bán kính `8` khối quanh chỗ đứng rồi quay về. Không đi qua cửa, lối hẹp 1 khối, nước, ruộng, tấm áp lực.
- **Ngắt ngay** khi được bắt chuyện, bị đánh, có quái, có yêu cầu đi tới người chơi (`walkto`), hoặc khi đang đi mà người chơi vào trong `4` khối (để giao dịch).
- **Ghế ngồi** là `item_display` rỗng mang tag `mc1_seat` + `mc1_mount`, bị xóa khi NPC đứng dậy/rời đi/chết/tắt server và được quét lại khi khởi động. Nếu không ngồi được thì NPC khom người nghỉ.
- **Giới hạn CPU**: tối đa 1 quyết định/giây, 1 lượt quét `9x3x9`/`5s` mỗi NPC, tìm đường dùng chung ngân sách nút của `NpcNavigator`. Đặt `MC1_NPC_IDLE_LIFE=false` để tắt.

### Mob farm khi nhiều người online (`PlayerMobCaps` + `PlayerMobCapPolicy`, `MC1_PLAYER_MOB_CAPS`)
- **Vấn đề**: game dùng chung một trần quái cho mọi chunk quanh người chơi và đếm quái theo khoảng cách ngang, bỏ qua độ cao. Quái trong hang quanh người này vì vậy chiếm chỗ của mob farm người khác.
- **Cách xử lý**: khi có từ `2` người chơi thật trong cùng dimension, mỗi người có trần quái thù địch riêng (`70`, theo `getMaxInstancesPerChunk`). Quái chỉ tính cho người chơi ở trong `128` khối, có tính độ cao. Tổng số quái không vượt `70 x số người chơi`. Một người chơi, hoặc nhiều người đứng cùng chỗ, thì số lượng như game gốc.
- NPC không được tính là người chơi (`NpcSpawnNeutrality`). `/mobcaps` của ServerCore vẫn hiện số theo cách đếm của game gốc. Mặc định tắt; `docker-compose.yml` bật sẵn.

---

## 8. Nền Hợp Đồng Thợ Làm Thuê, `ItemEscrow` & Hợp Nhất `SaveGuard` (Phase H0.3 / H0.4)
- **`WorkerContractManager` (`mc1-worker-contracts.nbt`) + `ItemEscrow`**: lưu hợp đồng và `ItemStack` đủ component (`ItemStack.CODEC` + `NbtOps`) bằng ghi nguyên tử temp-file + `ATOMIC_MOVE`. Trừ lương **từng 1 Emerald** ngay trong cùng 1 tick (hết Emerald lẻ lấy 1 Block → `+9` tín dụng, `-1` → còn `8`), đánh dấu chunk rương qua `SaveGuard.markBlock`.
- **Hợp nhất `SaveGuard` tại `HumanAiManager.onAfterWorldSave`**: `flushSavedLevels` → `builderManager.persistAfterSave` → `workerManager.persistAfterSave` → chỉ `releaseLevels` khi **cả hai** ghi xong và không có level nào bị bỏ qua.
- **Luật chung `H0.4` & Mixin (`mc1-human-ai.mixins.json`)**:
  - `setPermanentlyInvulnerable(true)` + `abilities.invulnerable = true` + `MobSetTargetMixin` chặn mọi mob (gồm Creeper) khóa mục tiêu thợ.
  - `PlayerListBroadcastMixin` ẩn thông báo vào/ra chat của thợ đã đăng ký.
  - Reset `Stats.TIME_SINCE_REST` mỗi `200` tick (`T3`) và hạ `requestedViewDistance = 2` qua `updateOptions(ClientInformation)` (`T4`, tự xóa cờ khi offline/unregister để áp lại lúc respawn).
  - Chặn rương loot table (`RandomizableContainerBlockEntity`), khối `isProtectedBlock`, vùng ngoài Overworld (trừ `kestrel`), vùng Bell người khác khi `MC1_BUILD_OWNERSHIP=true`, và tạm dừng hợp đồng (giữ nguyên số dư) khi chủ mang tag `mc1_traitor`.
  - Định dạng ID hợp đồng dùng dấu gạch ngang (`H0WorkerPolicy.contractId`, ví dụ `mira-alice`) để gõ không cần ngoặc kép qua Brigadier `StringArgumentType.word()`; tham số `<dim>` của `setzone`/`setpaychest` cần đặt trong ngoặc kép (ví dụ `"minecraft:overworld"`).
  - Lệnh RCON quản trị: `/humanai worker config|syncprices|acceptprices|register|unregister|create|list|sel|usechest|setchest|stop|pause|resume|setzone|setpaychest|placechest|takechest|paytick|status|queue|escrow`.
  - **Rương do người chơi chọn:** mod không tự đặt rương. `usechest <id> <role> <player>` dùng rương (hoặc biển trên rương) đang nhìn; `placechest <id> <role> <player>` đặt một rương kèm biển lên khối đang nhìn, tối đa 3 rương mỗi chủ mỗi ngày; `takechest <id> <player>` dọn rương mod đã đặt khi nó rỗng và không ai khác dùng. Vị trí các rương mod đã đặt nằm trong `kitChests` của `mc1-worker-contracts.nbt`. Rương lương không bao giờ là rương chung của Mira (`same_as_pay`, `same_as_drop`), và Mira không đụng vào rương lương của bất kỳ ai. `has=` chỉ nêu rương còn tồn tại. `placekit`, `placedrop`, `placechests` chỉ còn trả `ERR no_space` cho director cũ.

---

## 9. Thợ Thủ Kho `Mira` / `Isolde` (Phase H1)
- **`H1MiraPlanner.java` (pure Java)**: vùng `<= 128×64×128`, phân tích biển EN/VI (`đồ chung`/`drop`, `linh tinh`/`misc`, danh mục đa ngôn ngữ), ưu tiên đích `ItemFrame/Bundle chính xác → biển danh mục → linh tinh`, không bao giờ rút từ rương chưa đánh dấu. Biển chỉ là nhãn khi cả dòng, hoặc cả mục trong danh sách `gỗ, đá`, đúng là một nhãn (giữ dấu tiếng Việt), nên biển thường như `Phòng chung` không bị hiểu thành phân loại. Chỗ trống tính theo số lượng món; đồ chỉ được cất vào rương đã lập kế hoạch (`TripLedger`), stack phải trả về thì không tính phí. `TripPlanner` chia việc lập kế hoạch qua nhiều tick (`2,5 ms`/tick). Gom cụm điểm đứng `4.5` block, xếp tối đa `36` stack ít điểm đứng nhất mỗi chuyến + Nearest-Neighbor + 2-Opt (`54.6%` giảm quãng đường trung bình trên 50 kho ngẫu nhiên).
- **`MiraStorageManager.java`**: chỉ thao tác `Chest`, `Trapped Chest`, `Barrel` (bỏ qua Ender Chest, Shulker đã đặt, Hopper, lò và rương loot table). Quét chia lát `<= 24` rương/tick qua `LevelChunk.getBlockEntities()`. Đánh dấu `SaveGuard.markBlock` cho **cả hai nửa** rương đôi, chỉ gộp/xếp khi `getEntitiesWithContainerOpen().isEmpty()`. Trừ lương `1` Emerald mỗi `scaledUnitsPerEmerald(54, mult)` stack **thật sự di chuyển** (kho sạch không trừ tiền).
- Lệnh RCON: `/humanai mira flag|synccats|start|rescan|status|adddrop|label|labelpos|propose|audit`.

---

## 10. Thợ Nông Trại `Tomas` / `Alder` (Phase H2)
- **`H2TomasPolicy.java` (pure Java)**: tối đa `8` ruộng, cạnh `64/96/128/192/256` và tổng `64/96/128/192/320` chunk distinct theo mức thân (`humanai worker bond tomas` trả thêm `field=`), thức dậy khi `>= 64` cây chín hoặc `>= 30%` (dưới ngưỡng thì `hasWork=false`, không gọi dậy), giữ server không pause khi `0` người chơi online & còn cây đang lớn, trần chuồng `1..24`/loài, dự trữ hạt bằng số cây đang trồng.
- **`FarmlandTrampleMixin`**: chặn dẫm hỏng đất ruộng cho mọi thợ đã đăng ký (`0` đất hỏng / `500+` cây).
- **`TomasFarmManager.java`**: xử lý đủ 16 loại cây bằng `Block.getDrops` (giữ dây dưa/bí, cắt mía/tre/xương rồng/tảo bẹ từ đốt thứ 2 từ trên xuống), rương nông sản đầy không vứt đồ (`WORKER_PRODUCE_FULL`), bone meal tùy chọn, cho thú ăn opt-in, đứng cách cây tối đa `5` block mới gặt, chỉ lấy dưa/bí còn dính cuống và torchflower trên farmland, đối chiếu `forcedChunkKeys` ở tick đầu sau khi nạp hợp đồng, không nhận chunk do admin hoặc Bram ép, và nhả sạch khi `stop`/`releaseall`.
- Lệnh RCON: `/humanai tomas addfield|clearfields|setproduce|setsupply|setpen|feeding|bonemeal|start|status|forcedcount|releaseall`.

---

## 11. Người Môi Giới `Odette` / `Lucan` (Phase HO)
- **`HoOdettePolicy.java` (pure Java)**: 5 bậc thân mật (`0/500/2000/8000/25000`), phí nguyên tích lũy (`30%/30%/20%/20%/15%`, nợ phần lẻ `feeDebtCents` đủ `100` trừ `1` Emerald, bảo toàn tuyệt đối trên 10.000 giao dịch ngẫu nhiên), trần ngày game `24.000` tick (`32/64/128/256/không trần`), thưởng nhiệm vụ bậc 5 miễn phí `64` Emerald kế tiếp, lọc giao dịch chỉ bán 1 đầu ra lấy Emerald và trần giá `150%`. Gồm hàm thuần `clampModifiedCostCount` (khớp `MerchantOffer.getModifiedCostCount` theo `maxStackSize`) và `shouldLogoutOnStop(reason, realPlayersOnline)` (HO.4: `daily_cap`/`no_stock`/`no_stock_chest`/`paybox_full` luôn logout; `villagers_out_of_stock` chỉ logout khi còn người chơi thật online, ngược lại ngồi chờ để server không pause và dân làng kịp bổ hàng).
- **3 Mixin mới:**
  - `VillagerTradeMixin`: tắt sinh XP orb khi `BROKER_TRADE_ACTIVE` (`rewardTradeXp` -> `shouldRewardExp()`) nhưng vẫn giữ nguyên XP nghề và tăng cấp của Villager.
  - `AbstractVillagerTradeMixin`: ghi nhận giao dịch thật của người chơi với Villager không phải merchant của mod (`everTradedRealVillager` và tiến độ nhiệm vụ `villager_trade`).
  - `MobSpawnReasonMixin`: gắn tag `mc1_from_spawner` cho mob từ spawner để loại trừ khỏi nhiệm vụ `market_guard`.
- **`OdetteBrokerManager.java`**: lưu trữ nguyên tử `data/mc1_odette_profiles.dat` (`everTraded`, `affinity`, `feeDebtCents`, `feeFreeRemaining`, `dailyDayBucket`, `dailyGrossEarned`, `cooldownUntilTick`, `completedQuestIds` chống cộng trùng khi restart). Tự gặp (`ODETTE_ENCOUNTER`) dựa trên gossip `TRADING` thật (`>= 5` giường đã chiếm trong `48m` qua `h.is(PoiTypes.HOME)` hoặc `>= 3` dân làng có nghề trong `16m`). Áp đúng giảm giá danh tiếng / chữa Zombie Villager + Hero of the Village của chủ hợp đồng trong 1 tick rồi khôi phục `specialPriceDiff` trong `finally`. Khóa 1 lời mời chào cùng lúc trên Python (`_handle_odette_encounter` dọn mục hết hạn trước khi kiểm); từ chối hoặc hết hạn 3 phút sẽ despawn Odette nếu chưa có hợp đồng. Nhiệm vụ ngày: `deliver_item` chọn món đúng nghề trong vùng và nộp qua `take_item` (không hoàn/không bán lại, `0` Emerald), `slay_bandit` chỉ mở khi `gear_tier >= 2`.
- Lệnh RCON: `/humanai odette flag|synccfg|checkencounter|cooldown|addstock|allow|maxprice|start|status|profile|villagers|setquest|completequest|queststatus|setaffinity`.

## 12. Thợ Đào Hầm `Dorin` / `Brokk` (Phase H3)
- **`H3DorinPolicy.java` (pure Java)**: chiều dài đoạn tối đa `1.024` khối, biên dạng `1x2`/`2x3`/`3x3`, nối tiếp `horizontal`/`stairs_down`/`stairs_up`; phí đào mặc định `1` Emerald / `128` khối; phí quặng nguyên (chỉ khi opt-in): `16` than/đồng/redstone/lapis = `1E`, `8` sắt/vàng = `1E`, `1` kim cương/Emerald = `1E`; đuốc mỗi `8` bước; mạch quặng chạm thành hầm tối đa `32` khối và cách hầm `<= 6` khối; trả cuốc khi độ bền còn `< 5%`.
- **`DorinMinerManager.java`**: kiểm `6` mặt trước khi phá, bịt nước/lava bằng cobblestone trước rồi mới đào (`no_cobble` nếu hết đá); đỡ trần cát/sỏi; bắc cầu hang + lan can `cobblestone_wall`; đặt bậc thang cobblestone đi bộ mượt không phải nhảy; Fire Resistance khi làm việc; quặng mặc định để lộ (`mineOres=false`), opt-in lấp cobblestone sau khi đào; chỉ đào hoặc thay **khối tự nhiên trong danh sách cho phép** (`H3DorinPolicy.isNaturalBlock`), mọi khối khác, khối bảo vệ và vùng Bell chưa duyệt đều dừng lại hỏi trước khi đổi khối đầu tiên của bước đó. Mọi khối phá/đặt và rương thay đổi đều qua `SaveGuard.markBlock`, đồ đào lưu `ItemEscrow`.
- **Chủ offline:** gặp vật cản thì đi vòng nếu có lối trong `8` khối (`DORIN_DETOUR`), không thì chờ.
- **Tốc độ và cuốc:** thời gian đào mỗi khối theo công thức vanilla với bậc cuốc và Efficiency; Unbreaking có tác dụng. Chỉ lấy cuốc tốt hơn cuốc sắt của Dorin (kim cương, netherite, hoặc sắt có enchant). Tốc độ là của cuốc nhanh hơn giữa cuốc mượn và cuốc riêng theo độ thân; đồ rơi theo cuốc mượn.
- **Rương:** chunk của rương lương, rương hàng, rương vật tư được giữ khi đang làm, chỉ nhả chunk do Dorin ép. Rương chưa nạp báo `chest_unloaded`, không báo `unpaid`. Mất rương hàng báo `output_missing`. Chỉ xong việc khi đồ đã vào rương hết.
- Quặng lộ ở vách mà không đào thì báo một lần cho mỗi mạch (`DORIN_ORE_EXPOSED`).
- Lệnh RCON (chuẩn MC `26.4.1` `BooleanArgument`/`IntegerArgument`/`StringArgument`): `/humanai dorin flag|synccfg|setstart|setoutput|setsupply|addsegment|clearsegments|mineores|discardcobble|approvebell|start|status`.
- **Đi hang (`DorinCaveManager.java`, luật ở `CavePolicy.java`, lời thoại và tiền ở `cave_desk.py`):** thời gian, đuốc, phí và điểm vào hang nằm trong hợp đồng (`caveTicksLeft`, `caveTorches`, `caveFee`...), quặng trong `ItemEscrow`, điểm Fortune trong `bonds` (`fortune:<chủ>`); tất cả lưu cùng `mc1-worker-contracts.nbt`. Mỗi nửa giây quét 3 lát của vùng quanh Dorin; tìm đường lên là A* tối đa 120 ô mỗi tick trong ngân sách của `NpcNavigator`. Đổi dimension thì Dorin thoát rồi được gọi lại qua `WORKER_WAKE`.
  - `/humanai dorin cave start <id> <minutes> <fee> <paid>` trừ phí và bắt đầu trong một tick (`paid=true`: director đã lấy tiền từ túi, khoản đó nằm trong `cave_claims` tới khi biết kết quả), `cave do <id> up|stay|halt|follow|dig|give|giveall|end|wait`, `cave status <id>`. Bản ghi hợp đồng có thêm `cave=<số phút còn lại>`; jar cũ không có trường này nên director không mời và không thu tiền.
  - Sự kiện: `DORIN_CAVE <thợ> <chủ> <việc> <tham số>`. Khung đánh dấu là `block_display` mang tag `mc1_npc`, `mc1_probe`, `mc1_cave_mark`; khung mồ côi sau khi khởi động lại bị xóa lúc chunk nạp.

## 13. Trinh Sát & Vẽ Bản Đồ `Kestrel` / `Wren` (Phase H4)
- **`H4KestrelPolicy.java` (pure Java)**: `5` dịch vụ (`scout_hint=4E`, `explorer_map=10E+bản đồ`, `treasure_map=12E+bản đồ`, `map_fill=8E+bản đồ`, `guide=1E/500m`), mở khóa bằng thành tựu HOẶC độ thân (`30/40/60/80`), ánh xạ dimension (Overworld/Nether/The End gồm `minecraft:end_city`), tốc độ `5/9/30 m/s` giới hạn chuyến `[180s, 1200s]`, sai số SHA-256 cố định `±150m` làm tròn `100m`, hoàn tiền `paid - 1` khi không tìm thấy, giới hạn `locate` toàn server `60s`, vẽ bản đồ `256×256` tối đa `2 chunk/s` và tạm nghỉ khi `MSPT > 40`.
- **`KestrelScoutManager.java`**: lưu chuyến bền vững qua restart tại `data/mc1_kestrel_trips.dat` (`AFTER_SAVE`, gồm cả trạng thái `wakeEmitted`/`returnWakeEmitted`), dùng `ServerLevel.findNearestMapStructure` cho công trình và `ServerLevel.findClosestBiome3d` cho `biome:*` đúng dimension + cache `1` giờ, sinh bản đồ vanilla thật (`MapItem.create`, `renderBiomePreviewMap`, `MapItemSavedData.addTargetDecoration` với `RED_X`/`OCEAN_MONUMENT`/`WOODLAND_MANSION`/`TARGET_POINT`), vẽ bản đồ `256×256` khớp `centerX/centerZ` (tải đúng `1` chunk/lượt, `<= 2 chunk/s`, ngừng khi `MSPT > 40`, giữ `delivered=false` và nhắc nếu túi đầy), phát `WORKER_WAKE kestrel <owner> kestrel` khi hoàn tất sau lúc logout, và dẫn đường thật từng tick theo hàng đợi FIFO **tối đa 1 chuyến `GUIDE` hoạt động đồng thời** qua `NpcNavigator` theo chặng bề mặt `28m` (chờ và ngắt vận tốc khi người chơi tụt `> 24m`, tháo/xóa thú cưỡi tạm khi tới nơi hoặc hủy, tự blink tiến tới tối đa `14m` nếu quá `120` tick/`6s` không giảm ít nhất `2m` khoảng cách tới đích qua `H4KestrelPolicy.GUIDE_NO_PROGRESS_BLINK_TICKS`). `NpcNavigator` chủ động lái thuyền thẳng qua mặt nước tới chặng đích (`goal`, không bám bờ theo A* tránh nước) và lái ngựa tạm (`mc1_mount`) kèm tự xuống xe/bật nhẹ lên bờ khi chạm bờ/tán cây thấp + hồi chiêu `40` tick, và blink ngoài giao tranh bắt buộc tiến gần đích (tự cho phép đáp mặt nước khi băng sông/biển). Thú cưỡi `mc1_kestrel_mount` / `mc1_mount` bị chặn tương tác (`onUseEntity` -> `FAIL`) và hủy sạch không rơi đồ (`onAllowDeath` -> `discard`). Khi `AI_WORKER_KESTREL=true`, God chỉ định vị biome và làng.
- **Trả đồ và hoàn tiền:** mỗi chuyến lưu phần còn nợ (`refundOwed`, `mapOwed`) và bản đồ đã vẽ (`pendingMap`), kể cả qua restart. Túi đầy hoặc chủ offline thì giao tiếp sau, không giao hai lần. Không tìm thấy thì hoàn `paid - 1` và bản đồ trống. `cancel` tự hoàn phần chưa làm, phía Python **không** hoàn thêm.
- **Dẫn đường:** chỉ nhận khi chủ đang ở dimension của đích (`ERR wrong_dimension`), bỏ qua chủ offline, có hạn (3 lần thời gian đi bộ + 5 phút) rồi hoàn theo quãng đường còn lại. `price=` trong `KESTREL_DISPATCH` là giá đúng theo quãng đường.
- **Dò tìm:** tọa độ gốc quy đổi `1:8` giữa Overworld và Nether. Bản đồ kho báu bỏ qua công trình đã được chỉ trước đó. Dò lâu quá `5` giây trả `ERR locate_slow`, không tạo chuyến, lần sau lấy từ cache.
- **Tự thoát:** `WORKER_IDLE_LOGOUT` sau `2` phút không có việc, hoặc `20` giây khi các chuyến còn lại chỉ tính giờ. Chuyến đã giao được xóa sau `1` giờ.
- Lệnh RCON (chuẩn MC `26.4.1` `BooleanArgument`/`IntegerArgument`/`StringArgument`): `/humanai kestrel flag|setaffinity|affinity|dispatch|dispatchguide|spawnmount|cancel|status|complete|list`.

## 14. Đồng Đội Chiến Đấu v2 (`H5`, `AI_COMPANION_V2=false`)
- **`H5CompanionPolicy.java` (pure Java)**: `3` hạng (`RECRUIT=8E`, `VETERAN=16E`, `ELITE=32E` mỗi `20` phút, giảm `25%` khi `wild_rangers >= 15` → `6/12/24E`), scale trang bị từ `inspect_player_gear` (`RECRUIT` `-1` bậc min `1`, `VETERAN` bằng bậc, `ELITE` bằng bậc `+1` cấp enchant, trần cứng bậc `5`), tối đa `4` đồng đội đồng thời (`1/player`), quỹ trả trước không giới hạn bằng Emerald/Block (`1 block = 9E`, không bao giờ tự rút tiền túi, hoàn đủ số dư khi nghỉ), bộ chấm điểm vị trí mỗi `10` tick trong `12m` (Garrick chắn giữa chủ & mối nguy; Finn `10–16m` chỗ cao có LOS; Elara sau lưng chủ xa quái; Sera bọc sườn; tránh vực/lava/creeper sắp nổ và lùi hồi máu khi `< 30%` HP), kiểm `isLineOfFireBlockedByAlly` (`radius=1.35`), và mô phỏng `200` trận/hạng khi chủ đứng yên (`recruit=0.0% < veteran=26.0% < elite=56.5% <= 60.0%`).
- **Tích hợp Java (`HumanAiManager` / `HumanAiController` / `HumanAiState`)**: ưu tiên mục tiêu chủ đang đánh (`ownerAttackTargetUuid`) rồi kẻ đang đánh chủ (`ownerAttackerUuid`), chặn bắn cung ngay trước lúc kéo & lúc thả khi vướng chủ/đồng đội (`0` friendly fire), aura `END_ROD` cho `ELITE`, hồi máu Elara theo hạng (`320/220/140` tick), sát thương của đồng đội lên NPC cộng vào `playerOtherDmg` (không tăng tỷ lệ loot), chết xóa sạch túi (`0` rơi đồ).
- Lệnh RCON: `/humanai companionv2 flag|config|gear|level|status`. `level <bot> <1-5>` đặt cấp, trang phục đổi ở lần `config`/`gear` kế tiếp. `status` có thêm `level=` và `deeds=` (kinh nghiệm chiến đấu cộng dồn từ lúc NPC vào sân). `config` và `gear` nhận bậc trang bị **của chủ**; mod tự trừ `1` bậc cho `RECRUIT`.
- **Rương lương và chiến thuật**: `companionv2 paychest <chủ> <người nhìn rương>`, `funds <chủ>`, `charge <chủ> <số> <khóa>` trả `PAID fee= back=` (`back` là phần thừa của Emerald Block vỡ, cộng vào số dư). Cùng một khóa chỉ trừ một lần, kể cả sau khi khởi động lại; số đếm tạo khóa nằm trong `companion_bonds.charges` và được lưu cùng số dư. Vị trí rương ở `fighterPay` trong `mc1-worker-contracts.nbt`. `companionv2 tactic <bot> <evade|defend|aggressive|counter>`; lệnh cho người chơi `/ally [lính] [chiến thuật]` ghi `ALLY_TACTIC` để director nhớ (`companion_tactics`).
- **Trang người cho thuê**: `/catalog people` ghi `CATALOG_PEOPLE <người chơi>`; director gửi từng trang bằng `people add <người chơi> <true|false> <tên>|<nút>|<lệnh>|<chữ>` rồi `people open <người chơi>`.
- **Áp dụng cho cả v1 và v2**: hợp đồng giữ nguyên thời gian còn lại khi chủ thoát hoặc server trống; đồng đội đang đi theo được gọi lại ở dimension mới khi chủ qua cổng; `@sera follow` và `@sera dismiss` có tác dụng ở mọi khoảng cách; hồi `0.5` tim mỗi `5s` sau `10s` không có mối nguy; không tự đánh Enderman và Zombified Piglin.
- **Hợp đồng (`world_director.py`)**: mọi đường rời đi (chết, chủ thoát, server trống, mất vị trí, director khởi động lại) đều qua `_bank_companion`: thời gian còn lại và số dư nằm trong `paused_companions`. Đồng đội được gọi lại mỗi `15` giây khi chủ online. Chủ vắng thì đồng hồ dừng và không giữ chỗ. Nói `@sera dismiss` để hủy cả khi đồng đội chưa quay lại; số dư chưa dùng được hoàn đúng một lần. Tắt cờ thì số dư vẫn giữ và v1 gia hạn từ đó.
- **Gục ngã không hết hợp đồng**: đồng đội nghỉ `10` phút (`rest_until`), đồng hồ hợp đồng dừng, rồi tự quay lại với chủ.
- **Hết tiền trả trước**: hợp đồng ngủ, không tính phí. `@sera extend 1 hour` ở bất kỳ đâu gọi đồng đội về; thuê người mới qua Thorne thì hợp đồng ngủ tự đóng.
- **Lên cấp (`companion_bonds`, theo cặp chủ và NPC, giữ vĩnh viễn)**: `1` điểm mỗi phút tại ngũ, `5` điểm mỗi quái (không tính quái từ spawner), `50` điểm mỗi NPC PvP bị hạ khi cả chủ và đồng đội ở trong `24` khối. Tối đa `500` điểm mỗi ngày (UTC). Cấp `2/3/4/5` ở `300/800/1500/2500` điểm. Cấp cao: ăn táo sớm hơn, bắn nhanh hơn, canh đòn chí mạng, Elara ném thuốc nhanh hơn, hồi máu lúc nghỉ nhanh hơn, thêm táo và thuốc (cấp `2`, `4`), thêm cấp phù phép (cấp `3`, `5`), `RECRUIT` mặc đồ ngang bậc chủ từ cấp `3`. Phù phép cộng thêm tối đa `+2`, bậc trang bị không vượt bậc của chủ. v1 được mặc đồ cao hơn một bậc từ cấp `3`, ở lần xuất hiện kế tiếp. Jar cũ không trả `deeds=` thì không lên cấp.
- **Hỏi tình hình**: `@sera status`, "how long left?", "máu còn nhiều không", "còn táo vàng không" trả lời ngay, không gọi LLM: sức khỏe bằng lời, táo và thuốc còn lại, thời gian đã trả, số dư, cấp.
- Chủ đánh trúng dân làng, thú nuôi, golem hay gia súc thì đồng đội không đánh theo, trừ khi con đó quay sang tấn công chủ.

## 15. Thợ Xây `Bram` v2 (`H6`, `BRAM_CONTRACT_V2=false`)
- **`H6BramPolicy.java` (pure Java)**: trừ báo giá trọn gói theo thứ tự `creditBalance → Emerald lẻ → Emerald Block` (`1 block = 9E`, ghi chính xác tiền thừa về `creditBalance`, không đổi trạng thái nếu thiếu tiền), hoàn phí qua `refundFlatFee`, tự logout khi không còn job và chủ offline quá `40` tick (`OFFLINE_IDLE_LOGOUT_TICKS`), và hạ độ cao điểm tiếp cận `computeApproachGroundY` cho các khối mái cao để `climbWithScaffolding` tiếp quản.
- **Tích hợp Java (`WorkerContractManager` / `BuilderJobManager`)**: thêm `chargeFlatFee` (đọc & trừ trực tiếp rương trả lương trong cùng một tick kèm `SaveGuard.markBlock`) và `refundFlatFee`; giữ `SaveGuard` chỉ áp dụng cho chế độ `MOVE`; chuyển di chuyển sang `NpcNavigator` (giữ nguyên leo giàn giáo & `BUILDER_NAV_BLINK` khi kẹt); bỏ qua `WORKER_WAKE` của Bram khi không có job đang chạy; tiếp tục hoàn tất job (gồm cả `MOVE`) khi chủ offline rồi tự phát `WORKER_IDLE_LOGOUT` và đăng xuất khi rảnh.
- **Dùng chung và khởi động lại**: nhiều người có thể cùng có hợp đồng; Bram làm cho từng người theo job. Job đang chạy tự chạy tiếp sau khi server hoặc director khởi động lại, kể cả khi chủ offline; Bram được đưa về công trường nếu xuất hiện cách xa hơn `48` khối. Job tạm dừng mà chủ offline thì Bram logout. Nếu người khác cần Bram, job đó được cất (`bram#<chủ>` trong `mc1-builder-jobs.nbt`) và trở lại khi chủ online. Chỉ chủ của job được hủy hoặc làm tiếp (`builder audit` trả `owner=`).
- Lệnh RCON (chuẩn MC `26.4.1`): `/humanai builder flag <bool>`, `/humanai worker charge <id> <fee>`, `/humanai worker refund <id> <fee>`.
- **Catalog (`BlueprintCatalog.java`, luật ở `CatalogPolicy.java`, vẽ ở `BlueprintPainter.java`)**: đọc và vẽ bản vẽ trên một luồng riêng, quét lại mỗi 20 giây. `builder catalog <người chơi> <% giảm của Cedric> [lọc]` trả `CATALOG given|held|none n= shown=`. Lệnh cho mọi người chơi: `/catalog open|pictures|price <bản vẽ>`, chỉ hiện thông tin cho người bấm. Tranh là gói tin khung tranh và bản đồ gửi riêng cho một client, không có thực thể hay `map_*.dat` nào được tạo. Bấm giá ghi `CATALOG_PRICE <người chơi> <bản vẽ>`; director xử lý như câu `@bram build <bản vẽ> here`.
- **Chuyển Villager (`VillagerMoveManager.java`, giá ở `VillagerMovePolicy.java`, lời thoại ở `villager_desk.py`)**: `odette move begin|quote|cancel <id> <người chơi>`, `odette move start <id> <người chơi> <giá> <đã trả>`; `start` chỉ nhận khi giá khớp với lựa chọn hiện tại. Danh sách `villagerMoves` nằm trong `mc1-worker-contracts.nbt`. Xong ghi `ODETTE_MOVE <thợ> <chủ> moved= failed= refund=`. Phát sáng, số và khung chỉ gửi cho người chọn.
- **Rương của thợ**: rương đầu của mỗi vai nằm ở trường cũ, các rương thêm ở `moreChests` (vai → danh sách) trong `mc1-worker-contracts.nbt`; rương vật liệu của Bram là danh sách `supply` trong `mc1-builder-jobs.nbt`. `worker usechest|setchest|placechest <id> <vai>+` thêm rương, không có `+` thì thay rương đầu; vai `seeds` (chỉ Tomas) luôn thêm. `builder supply <chủ> [also]`. Bỏ rương đầu thì rương kế lên thay. `worker glow <người chơi> [id]` bật khung sáng (`ChestGlow.java`). `builder clearcamps <người chơi>` trả `CAMPS <số>`. Báo giá có thêm `sods=` (khối cỏ, director không tính tiền) và `camps=`.
- **Khoảng cách rương**: `chestProblem` trả `ERR too_far` khi rương hàng cách khu làm việc hơn `CHEST_REACH_BLOCKS` (`128`); vai `pay` và mọi rương của Mira bỏ qua kiểm tra này. Rương ngoài kho của Mira nằm ở `moreChests["far"]` (`places` in `far@x,y,z`). Rương lương ngoài vùng nạp được đọc bằng `openFarChest` (nạp chunk ngay trong tick), số Emerald thấy lần cuối giữ ở `seenFunds` để `status` khỏi nạp chunk. `holdChestChunks` giữ chunk rương của Mira và Odette khi họ đang ở trong thế giới, nhả khi họ nghỉ.
- **Bảng rương (`ChestDesk`, `ChestPanelPolicy`)**: lệnh `/chests [npc] [page|find|up|change|remove|sure|add]` không cần quyền; mỗi lần bấm đều tìm lại hợp đồng theo người bấm (`PlayTogether.keepsApart`) và rương theo tọa độ, nên bảng cũ trong chat không đụng nhầm rương. Chọn rương đi qua `setChest` với đủ kiểm tra cũ. `/humanai worker chests <player> <npc> <panel|report|vai|số>` trả `CHESTS look=N feet=x,y,z c1=pay@x,y,z ...`; số thứ tự trùng với `places` (`chestRoles`). Python nhận câu hỏi bằng `chest_question()` trước mọi ý định khác: câu chỉ gồm từ trong danh sách mới được tính.
- **Viền sáng**: `/humanai worker glow <player> <id>` vẽ rương và khu làm việc, trả `GLOW chests=N areas=M`; `places` in thêm `tunnel@...` cho Dorin.
- **Độ thân (`BondPolicy.java`)**: `bonds` trong `mc1-worker-contracts.nbt`, khóa `<loại>:<chủ>`. File cũ được đọc một lần: Dorin từ `dorinBonds`, các hợp đồng còn lại từ `wagesPaid`. `/humanai worker bond <loại> <chủ>` trả `BOND ... points= level= off= fast= next= mult=`; lên mức ghi `WORKER_BOND <thợ> <chủ> <loại> <mức>`. `/humanai builder start ... <rotation> <fee> <fromPack>` cho mod biết phí của job: `fromPack=true` thì cộng điểm tại đây (rương lương đã tự cộng), và `builder cancel` trừ phần được hoàn. Việc miễn phí của OP: `... <rotation> free <giá>`, giá chỉ để tính điểm. Jar cũ không có `worker bond` thì director báo giá gốc và dùng lệnh `start` cũ.

## 16. Sổ nợ vật phẩm (`owed_items`)
- Nộp nhiệm vụ, hoàn số dư đồng đội và phí của Bram v2 đều ghi vào SQLite **trước** khi đụng tới đồ. Mỗi lệnh chạy qua `execute unless data storage mc1:ledger <mã> store result storage mc1:ledger <mã> int 1 run <lệnh>`, nên mất phản hồi vẫn hỏi lại được kết quả và gửi lại không bao giờ trả hai lần. Khoản chưa xong được thử lại mỗi vòng lặp, kể cả sau khi director khởi động lại; người chơi offline nhận khi vào lại.

## 17. NPC không ảnh hưởng việc sinh quái (`NpcSpawnNeutrality`)
- Bot Carpet là người chơi với game, nên vanilla sinh quái quanh NPC, cấm quái sinh trong 24 block quanh NPC và giữ quái gần NPC không biến mất. Cả ba đều làm sai mob farm.
- `ChunkMapNpcSpawnMixin`: chunk chỉ có NPC ở gần không phải chunk sinh quái, và NPC không có phần giới hạn quái riêng (giống khán giả).
- `NaturalSpawnerNpcMixin`: khoảng cách 24 và 128 block đo tới người chơi thật gần nhất. Sửa ở tham số của hai hàm kiểm tra vì Carpet đã `@Redirect` lệnh tính khoảng cách.
- `MobDespawnNpcMixin`: quái biến mất theo khoảng cách tới người chơi thật.
- Mỗi 200 tick đặt lại `TIME_SINCE_REST` cho mọi bot, nên Phantom không sinh vì NPC. Essential Commands không coi NPC đứng yên là AFK (`AfkNpcMixin`).
- NPC không nhận thành tựu, nên không hiện thông báo thành tựu của NPC (`AdvancementNpcMixin`).
- Sự kiện chọn ngẫu nhiên một người chơi thì không bao giờ chọn NPC: đội tuần tra (`PatrolNpcMixin`), Wandering Trader và mèo hoang (`RandomPlayerNpcMixin`). NPC trong làng không gây zombie vây làng (`VillageSiegeNpcMixin`), giẫm Sculk Shrieker không gọi Warden (`SculkShriekerNpcMixin`), đứng cạnh trial spawner không kích hoạt và không làm tăng quái (`TrialSpawnerNpcMixin`).
- NPC không nhặt đồ và kinh nghiệm dưới đất (`PickupNpcMixin`, `ExperienceOrbNpcMixin`), trừ thợ được thuê vẫn nhặt đồ (Dorin nhận đuốc bạn ném cho).
- Lồng sinh quái (spawner block) vẫn hoạt động khi có NPC trong 16 block, như vanilla.
