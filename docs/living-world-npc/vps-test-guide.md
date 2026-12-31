# Hướng dẫn thử trên VPS

Dành cho agent thực thi trên VPS. Việc của bạn là chạy thử trên server test tách biệt và báo kết quả thật.

**Bắt đầu từ [vps-todo.md](vps-todo.md)**: việc nào giả lập trên GitHub đã làm thì không cần làm lại ở đây. File này là bản mô tả chi tiết từng mục.

**Trạng thái:** PR #22 tới #30 đã merge. Nhánh `fix/npc-live-review` đã chạy phần lớn mục 2.5d, 2.5e, 2.8 tới 2.13 trên server thật trong CI (`scripts/live-sim/`). PR #30 đã thêm: Dorin đi hang (mục 2.11), người chơi chọn rương cho thợ (mục 2.12), tên NPC gọn (mục 2.13). Các mục 2.8 tới 2.10 đã vào `main` nhưng chưa được thử trên server thật. Bắt đầu từ mục 0. Người viết code cập nhật file này trong nhánh mỗi khi có việc mới.

**Jar do CI build:** workflow `CI - Build Java Mod` build jar, chạy test Java, rồi tự commit `build(mod): jar for …` vào nhánh, kèm `MODS_SYNC_REV` mới. **Không commit jar build tay.** Thử tại chỗ bằng `scripts/build-human-ai-mod.sh`; xong thì trả file jar về như trong Git.

## 0. Thứ tự làm việc

1. `git fetch`, fast-forward. Phải có commit `build(mod): jar for …` của `github-actions[bot]` ở cuối nhánh. Chưa có thì xem log của workflow, ghi lại lỗi và báo.
2. `bash scripts/mod-jar-rev.sh --check` thành công. Ghi SHA-256 của jar.
3. Pyflakes, toàn bộ unittest, `docker compose config`.
4. Khởi động server test với đủ mod trong `mods/server-mods.txt` và jar lấy từ nhánh: 0 lỗi mixin. Chạy `test_hp6` 2 lần, `test-phase-hp.py --mode full`: đạt hết.
5. Jar và `ai-director` phải lên cùng nhau. Thử thêm hai cách lệch: jar mới với director của `main`, và jar của `main` với director mới. Khởi động được, trò chuyện được, không có vòng lặp lỗi trong log.
6. Làm mục 2.13, 2.12, 2.11, rồi 2.8, 2.9, 2.10, rồi 2.5e, 2.5b tới 2.5d, cuối cùng mục 3. Mục 2.1 tới 2.7 đã đạt ở lượt trước thì chỉ chạy lại khi còn thời gian.
7. Báo ngay khi mục 2.11 tới 2.13 xong, rồi báo tiếp sau 2.8 tới 2.10. Không đợi mục 3.

## 1. Build

1. Chỉ làm mục này khi CI không build được, hoặc server không khởi động. Đọc `git log origin/main..HEAD -- mods-src`.
2. Kiểm tên hàm trong `server-26.4.1.jar` bằng `javap -p` **trước khi** khởi động, vì mixin sai tên làm server không lên:
   - `ChunkMap.playerIsCloseEnoughForSpawning(ServerPlayer, ChunkPos)` và field `ChunkMap.level`
   - `NaturalSpawner.isRightDistanceToPlayerAndSpawnPoint(ServerLevel, ChunkAccess, MutableBlockPos, double)`
   - `NaturalSpawner.isValidSpawnPostitionForType(ServerLevel, MobCategory, StructureManager, ChunkGenerator, SpawnerData, MutableBlockPos, double)`
   - `NaturalSpawner$SpawnState.canSpawnForCategoryGlobal(MobCategory)` và `afterSpawn(Mob, ChunkAccess)`
   - `LocalMobCapCalculator.<init>(ChunkMap)` và `canSpawn(MobCategory, ChunkPos)`. Constructor phải được gọi một lần mỗi tick cho mỗi dimension, trước khi game chọn loại quái được sinh.
   - `Mob.checkDespawn()` gọi `Level.getNearestPlayer(Entity, double)`
3. Các API khác chưa được kiểm trên 26.4.1:
   - `EntityTypes.ITEM_DISPLAY`, `BlockState.getSounds(...).hitSound()`
   - `setInvisible`, `setPermanentlyInvulnerable` gọi trên `Entity` thường
   - `ClientboundUpdateMobEffectPacket(int, MobEffectInstance, boolean)`, `ClientboundRemoveMobEffectPacket(int, Holder)`
   - `Items.MAP`, `Enchantments.EFFICIENCY`, `Enchantments.UNBREAKING`
   - `HorizontalDirectionalBlock.FACING` trên cuống dưa và bí
   - `MobCategory.getDespawnDistance()`, `ChunkPos.getMiddleBlockX()`, `getMiddleBlockZ()`
   Tên khác thì sửa theo jar.
4. Build jar bằng `scripts/build-human-ai-mod.sh`. Lỗi biên dịch: sửa nhỏ nhất có thể, giữ nguyên ý của code, commit riêng `fix(build): …`. Nếu phải đổi cách hoạt động thì dừng và báo.
5. Chạy `scripts/test-human-ai-java.sh`, pyflakes, toàn bộ unittest, `docker compose config`.
6. Khởi động server test với đủ `mods/server-mods.txt`: 0 lỗi mixin. Chú ý xung đột với `lithium`, `servercore`, `carpet`.

## 2. Phải thử trước (mọi cờ thợ, đồng đội v2, Bram v2 đều TẮT)

Đây là phần có hiệu lực ngay khi merge, nên phải đạt hết.

### 2.1 Sổ nợ khi nộp nhiệm vụ
Mọi khoản thu và trả đồ dựa vào command storage. Thử bằng tay trước:
```
execute unless data storage mc1:ledger tdemo store result storage mc1:ledger tdemo int 1 run clear <người chơi> minecraft:wheat 16
data get storage mc1:ledger tdemo
```
- Lần đầu: storage lưu đúng số đã lấy. Chạy lại y hệt: không lấy thêm.
- `clear` không có đồ thì lưu `0`. `give` thành công thì lưu số khác `0`. `data get` trả dòng có `contents: N`.
- Nộp một nhiệm vụ thật: lấy đồ một lần, thưởng một lần, câu trả lời như trước.
- Cắt RCON ngay sau `clear`, nối lại: chỉ lấy một lần và vẫn được thưởng.

### 2.2 NPC PvP
1. Người chơi ở trong nhà kín, không ai gây sát thương: NPC rời đi sau khoảng 3 phút. Gõ `!afk` cạnh NPC: rời đi sau khoảng 60 giây.
2. Nhốt NPC bằng cobblestone trong trận: ra được trong 15 giây và vẫn đánh trả. Làm lại trong 24 block quanh Bell: 0 block bị phá.
3. NPC đứng sát góc nhà bằng đá hoặc sa thạch có sẵn: 0 block bị phá.
4. NPC dưới băng hoặc trần đá, trong ba trường hợp: đang rời đi, không có mục tiêu, đang đánh quái. Không chết đuối.
5. Đang rời đi mà bị đánh: quay lại đánh.
6. Mạng nhện giữ NPC khoảng 1 giây.
7. MSPT với 4 NPC hostile có mục tiêu trong nhà kín, so jar cũ và jar mới.

### 2.3 Nước, Bram, God
1. Bram với `BRAM_MOVE_ENABLED=true`, `BRAM_CONTRACT_V2=false`: chuyển nhà có hàng dưới ngập nước từ 5 block, cách bờ hơn 5 block. Phải xong, tổng block không đổi, không chạy qua lại giữa bờ và nước. Làm thêm một BLUEPRINT và một FLATTEN dưới nước.
2. Chạy F-1 tới F-11 với `BRAM_MOVE_ENABLED=true`, `BRAM_CONTRACT_V2=false`.
3. Thương nhân, đồng đội, NPC thân thiện trong hồ có thành cao 2–3 block: ra được trong khoảng 5 giây.
4. Gọi NPC thân thiện "lại đây" qua 20 block nước, rồi: đi xa quá 48 block, thoát game, hoặc bắn nó. Không còn thuyền `mc1_mount` nào sót lại.
5. God: "đi theo ta", đi 200 block vừa đi vừa nói chuyện, vào nhà, lên xuống cầu thang, qua cổng Nether. Vẫn đi theo, không chui vào khối, đứng yên xoay camera thì God không dịch chuyển.
6. Hợp đồng Bram và đồng đội kiểu cũ đang chạy khi nâng cấp: giữ nguyên chủ và thời hạn.

### 2.4 NPC đi dạo và ngồi nghỉ (`MC1_NPC_IDLE_LIFE=true`)
1. Đứng cách thương nhân 10–20 block trong 5 phút: có nhìn quanh, đi dạo rồi về chỗ, gõ vào rương hoặc chuông mà không mở và không rung, có ngồi.
2. Lại gần khi NPC đang đi: dừng ở khoảng 4 block. Bấm chuột phải mua bán được khi đang đứng, đang ngồi và vừa dừng.
3. Khi đang ngồi, thử riêng từng việc: nói chuyện, `walkto`, đánh, có zombie, `humanai unmerchant`, tắt server. NPC đứng dậy trên nền cứng, và `execute if entity @e[tag=mc1_seat]` không tìm thấy gì.
4. Đi xa hơn 24 block: NPC đứng yên.
5. Đặt `MC1_NPC_IDLE_LIFE=false`: như trước.

### 2.5 Bell và ngủ
1. Vào vùng 64 block quanh Bell: có icon Luck và một dòng ngắn. Ra khỏi vùng: icon mất. `data get entity <người chơi> active_effects` không có Luck.
2. Có Luck thật (`effect give <người chơi> luck 300`): icon và thời gian thật không bị ghi đè. Hero of the Village thật hiện riêng, cùng lúc với icon Bell.
3. Có thương nhân, Bram và NPC khác online: số người cần ngủ đúng bằng số người chơi thật ở Overworld.

### 2.5b Resource pack của Bell
1. `python3 scripts/build-resource-pack.py --check` đạt. `docker compose config` không lỗi.
2. Trên server test: `server.properties` có `resource-pack`, `resource-pack-sha1` khớp compose, `require-resource-pack=false`, `resource-pack-prompt` là JSON.
3. Sau khi merge: tải URL trong `resource-pack` bằng curl, HTTP 200, `sha1sum` khớp `RESOURCE_PACK_SHA1`. Trước khi merge URL trả 404 là đúng.
4. Đặt `MC1_RESOURCE_PACK_URL=` (để trống): `resource-pack` trống, server vẫn khởi động.
5. Cần client thật, không có thì ghi "chưa chạy":
   - Vào server lần đầu: có câu hỏi tải pack. Đồng ý rồi vào vùng Bell: thấy hình chuông, tên "Bell Sanctuary" (máy đặt tiếng Việt thì là "Vùng Bell").
   - Từ chối: vẫn vào chơi được, vùng Bell hiện Luck.
   - Khởi động lại `mc` khi đang chơi: qua phòng chờ rồi quay lại, hình chuông vẫn có, không bị kẹt ở màn hình tải.
   - Hero of the Village thật vẫn giữ hình và tên gốc.

### 2.5c NPC đợi người chơi
Một ngày trong game là 20 phút.
1. **Odette chào khách:** cho gặp một người chưa có hợp đồng, trong khi người khác đã thuê Odette mà chưa chỉ rương hàng. Odette đứng đợi 20 phút, không biến mất, không nhắc lại lời chào. Hết giờ thì nói một câu rồi đi.
2. Đang đợi thì khởi động lại riêng `ai-director`: Odette vẫn đứng đó, "yes" vẫn thuê được.
3. "no": Odette đi ngay. "yes": Odette ở lại ít nhất 20 phút dù chưa có rương hàng.
4. **Mira, Tomas, Dorin:** thuê rồi không bỏ Emerald, không giao việc: vẫn ở lại 20 phút tính từ lúc thuê, sau đó đi trong khoảng 2 phút.
5. **Kestrel:** gọi tới mà không giao chuyến nào: đợi 20 phút.
6. Đang có người dùng Odette bán hàng thì không có lời chào mới.

### 2.5d Nói chuyện với thương nhân
1. Danh vọng Guild từ -10 tới -19, nói 5 câu liên tiếp với Aldric: lùi lại nhiều nhất một lần, các câu sau đứng yên tại chỗ.
2. Hỏi Aldric "who can I hire for mining?", "thuê Dorin", "Odette là ai?": trả lời đúng người, giá và nơi gặp. Không ai bị thuê, không mất Emerald. Thử cả khi LLM bật và tắt.

### 2.5e Bram: cầu, san đất vào rương, blueprint lớn
Đo số vật phẩm trước và sau: tổng block đặt + còn trong rương + trong túi phải khớp.
1. **San đất** 10×6×10 trên đồi có cây cỏ, có rương cạnh góc 1: mọi thứ rơi ra nằm trong rương, dưới đất không còn món nào. Đất đào lên không bị nhân đôi: đất trong rương + đất đã lấp = đất đào được.
2. San đất không có rương: dừng trước khi phá khối đầu tiên, báo tọa độ. Đặt rương, `@bram resume`: làm tiếp. Làm lại với rương gần đầy: dừng khi đầy, không mất món nào.
3. **Cầu gỗ** 40 block qua nước, hai bờ bằng nhau. **Cầu đá** 60 block chạy chéo, bờ kia cao hơn 20. Đi hết cầu không phải nhảy, lan can nối liền nhau, đi bộ sát mép không rơi. Bram không rơi xuống nước, không đi qua đi lại.
4. Cầu 300 block, chủ đứng yên ở bờ xuất phát: xong, rương ở bờ vẫn được dùng. Trong lúc xây khởi động lại riêng `mc` ở khoảng 50%: Bram quay lại đúng chỗ và làm tiếp. Xong việc thì `/forceload query` không còn chunk nào của cầu.
5. Cầu gặp nhà ván gỗ của người chơi: không phá khối nào, dừng và báo tọa độ.
6. Hỏi giá rồi nói chuyện khác, sau đó "yes": không xây, không mất Emerald.
7. **Blueprint lớn** trong `blueprints/`: `@bram blueprints` liệt kê đủ 10 file dạng `old_mansion`. Báo giá `black_pearl_ship` (55.656 block) và `large_spruce_house`: không lỗi, đo MSPT lúc báo giá, bắt đầu và lúc server tự lưu. Xây `large_spruce_house` tới khoảng 2% rồi khởi động lại `mc`: việc còn nguyên.
   - Xây trọn `simple_house` với đủ vật liệu: biển treo tường, dây leo, đuốc, cửa, giường còn nguyên, không có món nào rơi dưới đất. Rương và lò trong mẫu: rương bị bỏ qua, lò rỗng.
   - Mẫu tự lưu có gạch nửa ghép đôi, 4 nến, chậu cây, cửa: Bram lấy đúng 2 gạch nửa, 4 nến, 1 chậu và 1 cây, 1 cửa.
8. Chạy lại F-1 tới F-11 (`MOVE`): như trước.

### 2.6 Script
Các script `test-phase-*.py` nay bắt buộc `--confirm-non-production`, chỉ nhận 127.0.0.1 và từ chối container production. Chạy `test-phase-hp.py --mode full`, rồi `--mode compare --before-jar <jar cũ> --after-jar <jar mới>`.

### 2.7 Quái và mob farm
Bot Carpet bị coi là NPC. Để giả lập người chơi thật, thêm vào JVM của **server test** `-Dmc1.test.realPlayers=tester1,tester2`. Không thêm vào `docker-compose.yml`.

1. **Quái quanh NPC:** Hard, ban đêm. Một bot không có trong danh sách, đứng cách `tester1` hơn 200 block, chờ 10 phút: 0 quái sinh quanh bot. Đối chứng bằng jar cũ.
2. Quái ở gần NPC nhưng cách mọi người chơi hơn 128 block phải biến mất. Để bot thức hơn 3 ngày game: không có Phantom.
3. **Mob farm:** dựng một farm tối trên cao, `tester1` đứng chỗ treo máy. Chọn nơi có hang rộng bên dưới, cách hơn 128 block. Đếm quái farm được trong 10 phút, mỗi trường hợp đo 3 lần:

| Trường hợp | `MC1_PLAYER_MOB_CAPS=true` | `=false` |
|---|---|---|
| a. Chỉ có `tester1` | số gốc | số gốc |
| b. Thêm 6 NPC gần `tester1` | xấp xỉ a | xấp xỉ a |
| c. `tester2` ở dưới hang, cách ngang 100 block | xấp xỉ a | thấp hơn a |
| d. `tester2` cách ngang 200 block | xấp xỉ a | ghi số đo |
| e. `tester2` đứng cùng chỗ với `tester1` | xấp xỉ a | xấp xỉ a |

4. Trường hợp c và `true`: số quái thù địch không cố định trong dimension không vượt khoảng 70 mỗi người chơi trong 30 phút.
5. So MSPT giữa `true` và `false` ở trường hợp c.
6. Nếu c với `false` không thấp hơn a thì nguyên nhân không như dự đoán: ghi số đo, báo lại, không tự sửa.

### 2.7b Thuê đồng đội và Bram kiểu cũ
Hỏi "thuê được ai?" thì không ai bị thuê và không mất Emerald. Nói "thuê Sera", hoặc "đồng ý" sau khi được chào giá, thì thuê đúng một lần. Thử cả khi LLM bật và tắt.

### 2.8 60 lỗi đã sửa
Thử cả khi LLM bật và tắt. Đếm Emerald và đồ trước, sau mỗi lần trả tiền.

**Ngôn ngữ:** nói tiếng Việt có dấu, không dấu và tiếng Anh với mỗi loại NPC: luôn trả lời bằng tiếng Anh và hiểu đúng ý. "đúng" là đồng ý, "dừng" là dừng.

**Thương nhân, nhiệm vụ, God**
1. "mua yên bao nhiêu?": chỉ báo giá, không mất Emerald. "yes" ngay sau đó: mua đúng một lần, đúng giá đã báo. "không mua đâu": không mua.
2. "@god what does recall cost?": không dịch chuyển. Valen "thử thách là gì?": giải thích, không bắt đầu.
3. Đánh trúng thương nhân 1 lần: chỉ bị nhắc. Lần 2 trong 10 giây: bị phạt như trước. Thú nuôi cắn thì chủ không bị phạt.
4. Hai người cùng bấm vào một thương nhân: người sau thấy "Serving …", cửa sổ của người trước không đóng.
5. Thương nhân bị giết: có thông báo. Cứu thương nhân khỏi phục kích: ưu đãi dùng được ngay, trừ khi đang là kẻ phản bội.
6. Đang có 2 nhiệm vụ mà nhận Decree của God: không thấy chữ `GOD_MODE`.

**NPC PvP và đồng đội**
1. Thuê Finn kiểu v1, thoát khi server không còn ai, vào lại: Finn quay về, thời gian còn lại giữ nguyên.
2. Dẫn Sera qua cổng Nether: Sera sang theo. Đứng xa gõ "@sera dismiss" vẫn có tác dụng. "don't leave me" không làm Sera đi.
3. Sera gặp Garrett và hai bên đấu nhau: đấu xong Sera tự theo bạn tiếp.
4. "let me pass" với Kaelen khi chưa có danh vọng: từ chối rõ, không hứa rồi vẫn đánh.
5. Garrett đòi 3 sắt: có vài giây để trả lời. "không trả" không mất sắt.
6. Đánh Rowan 1 lần: bị nhắc. Lần 2 trong 10 giây: đánh trả. Rowan không bao giờ thành Nemesis.
7. Để Riven giết bạn rồi quay lại nhặt đồ: hắn đi khỏi, không giết tiếp.
8. Trial II, một đối thủ chết vì lava, tự hạ người còn lại: vẫn có thưởng. Bỏ chạy khỏi một đối thủ: thử thách đóng, không thưởng.
9. Elara và Finn đánh quái trong 10 phút cạnh Enderman, Zombified Piglin, lava và vách núi: không khơi mào với hai loài đó, không tự rơi. Lọ thuốc của Elara là chồng 6 và 4 lọ, ném từng lọ.
10. Gọi Kaelen: thấy skin, không thấy áo giáp; giày có trim; tên hiện giữa màn hình và có thanh máu, chết thì thanh máu mất. Kiếm khổng lồ của chiêu Excalibur chĩa mũi lên trên rồi ngả theo vạch sáng.
11. Dắt một NPC qua cửa gỗ: cửa đóng ngay sau lưng. Cho nó đứng cạnh cửa: cửa không tự mở.
12. Xương bắn Valen từ xa: Valen bắn trả. Thả vài con Zombie quanh Rowan: Rowan tự tìm tới bắn.

**Thợ thuê**
1. Dorin đang đào: "stop", "dừng", "đừng đào nữa" thì nghỉ; "continue" thì làm tiếp; "you're fired" phải hỏi lại.
2. "@dorin dig stairs down to y 40", "yes": nhắc bỏ đá cuội và đuốc. Xong rồi nói "dig down to y 20": nhận.
3. Hầm đi qua quặng và gần Bell: quặng trong lòng hầm vào rương; "@dorin status" rồi "yes" thì đào tiếp.
4. Đập rương đồ đào khi Dorin đang làm, đặt rương mới, nhìn vào nó rồi nói "this one": tự làm tiếp.
5. Mira với kho chưa dán nhãn: được nhắc một lần. 64 Emerald: không báo sắp hết lương.
6. Tomas với ruộng đã cuốc nhưng trống: báo thiếu hạt; bỏ hạt vào rương vật tư thì tự gieo.
7. Odette chào ở làng, đi xa hơn 100 block rồi "yes": được gọi quay lại. Cho bán món không ai mua: nêu đúng lý do.
8. "@kestrel tìm làng gần nhất" ở sa mạc: báo giá có tên nơi đến, tìm ra làng gần nhất thuộc mọi loại.
9. Thoát game lúc một thợ đang dừng, vào lại: nghe lý do.

**Bram**
1. `@bram build cottage`: báo giá, vật liệu, thời gian; chỉ bắt đầu sau "đồng ý". Đèn lồng treo dưới trần. Trong 20 phút, đi lấy vật liệu rồi mới "yes" vẫn được.
2. "cảm ơn nha", "khong", "khoan đã", "nice house!": không khởi công.
3. "dừng lại", rồi "xong rồi, làm tiếp đi": nghỉ rồi làm tiếp, không mất phí.
4. "hủy", rồi "yes": nhận lại phần phí chưa xây đúng một lần. Đặt lại đúng chỗ: chỉ tính phần còn thiếu, không đòi thêm vật liệu cho khối đã có.
5. `@bram san phẳng 40x40` gần ao: mặt đất không cao thêm; nước còn nguyên và báo giá có nói rõ.
6. Cầu qua đồi cát và đầm có hoa súng: lối đi không bị cát chặn, không thủng lỗ.
7. Để thiếu vật liệu rồi thoát, vào lại: Bram báo lý do và chỗ đặt rương.
8. Kiểu v1, Bram nghỉ quá 30 phút, rồi khởi động lại cả hai container: công trình và hợp đồng còn nguyên.

### 2.9 Tính năng mới
Phần này cần cả jar mới và director mới. Mục nào chỉ client thật mới thấy được (khung sáng, cửa sổ mua bán, màn hình chết) mà không có client thì ghi "chưa chạy".

**NPC PvP mình thuê** (thử với `AI_COMPANION_V2=true`, rồi làm lại bước 3, 5, 7 với `false`)
1. Thuê Sera, gõ `@sera status`: có sức khỏe bằng lời, số táo, thời gian, số dư, cấp 1. Đi thật xa hoặc sang Nether, gõ `@sera còn bao lâu`: vẫn trả lời.
2. `@sera how much to extend 1 hour?`: không mất tiền.
3. `@sera extend 10 hours`: trừ đúng tiền, không còn giới hạn 24 lượt.
4. Cùng Sera giết khoảng 60 quái tự nhiên: báo lên cấp 2, thêm táo. Quái từ spawner không tính.
5. Để Sera gục: báo nghỉ 10 phút, rồi tự quay lại với hợp đồng còn nguyên. Khởi động lại cả hai container khi đang nghỉ: cấp, số dư, giờ nghỉ còn nguyên.
6. Để gục lần nữa rồi `@sera dismiss` hai lần: số dư chỉ hoàn một lần.
7. Hết giờ mà không trả thêm: Sera đi. `@sera extend 1 hour` ở xa Thorne: Sera quay lại.

**Đấu tập**
1. `!spar`, rồi `!spar garrett 1`, để thua: không có màn hình chết, đồ và XP còn nguyên, máu và độ no trở lại. Cầm Totem mà thua: Totem còn.
2. Trong trận nhảy xuống lava, rơi vực, chìm nước: trận kết thúc, về chỗ bắt đầu, không cháy tiếp, không chết.
3. Thắng `!spar riven 5`: không đồ, không XP, không đổi danh vọng. Gọi lại ngay: phải chờ khoảng 60 giây.
4. Trong trận cho người khác, sói, đồng đội và quái đánh vào: không ai gây được sát thương, theo cả hai chiều.
5. Thoát game, đổi dimension, hoặc khởi động lại server giữa trận: vào lại có máu và hiệu ứng như lúc đầu trận. Khởi động lại riêng director giữa trận: trận dừng, NPC rời đi.
6. Jar cũ với director mới: `!spar` bị từ chối, không có NPC nào xuất hiện.
7. Nói với Valen "đấu tập với Riven mức 2": bắt đầu. "đấu tập là gì?": chỉ giải thích.
8. Đứng trong hang sâu dưới mặt đất gọi `!spar garrett 1`: bị từ chối, không có lúc nào được miễn sát thương. Đang đấu mà chạy xa hơn 40 block: trận hòa ngay, quái đánh được bạn trở lại.
9. Còn nửa tim, `!spar` rồi `!spar stop`: máu không tăng.
10. Nói chuyện với Valen rồi gõ "enough" không kèm tag: trận dừng. "I will never surrender!": trận tiếp tục.

**Các NPC PvP khác**
1. Hạ cùng một NPC hai lần trong 20 phút: có một dòng nói vì sao ít đồ.
2. `!trial 2`, hạ một tên: action bar báo số đã hạ và thời gian còn lại. "còn bao lâu nữa": trả lời.
3. NPC đòi phí mà không ai trả lời, không ai đánh: đi sau khoảng 2 phút. Đang đánh nhau thì không đi.
4. Phục kích thương nhân: bọn cướp đánh thương nhân thật, anh ta không chết. Đánh một tên thì nó quay sang bạn. Không ai tới: dừng sau 10 phút.

**Thương nhân**
1. `mời Cedric tới` rồi `no`: không mất gì. Làm lại, `yes`: mất 3 Emerald, 2 tới 5 phút sau Cedric tới. Khởi động lại director khi thư đang đi: Cedric vẫn tới.
2. Gửi thư rồi vào Nether hơn 5 phút: hoàn 3 Emerald đúng một lần. Bật `!quiet` rồi mời: người gửi vẫn được báo khi thương nhân tới.
3. Danh vọng Guild từ 15, nói `ở lại đây luôn đi`: đòi giường có mái trong 10 block. Đặt giường, nói lại, `yes`: ở lại hẳn.
4. Đi xa hơn 96 block rồi quay lại, và khởi động lại cả hai container: thương nhân hiện lại gần nhà, chỉ có một người. Thương nhân khác vẫn ghé thăm bình thường.
5. Phá giường: báo ngay. Đặt lại: ở lại. "dọn đi" rồi `yes`: rời đi.
6. Gom đủ đồ cho nhiệm vụ của một thương nhân đang vắng: vài phút sau anh ta tự tới, không tới lặp lại.
7. Thương nhân đang giận: giá trong cửa sổ, giá trong chat và số Emerald bị trừ phải bằng nhau. Hai người có danh vọng khác nhau mở lần lượt: mỗi người thấy giá của mình.
8. Ưu đãi trong ngày, shift-click trong cửa sổ: chỉ một lượt được giá ưu đãi, cửa sổ mở lại với giá thường. Đếm đồ và Emerald trước, sau: không mất, không nhân đôi.

**Thợ thuê**
1. "status" và "tới đâu rồi" với từng thợ khi đang làm, nghỉ, dừng, hết lương, chờ lượt: đủ ba ý là ở đâu, xong bao nhiêu, tiếp theo là gì.
2. Đứng trong ruộng thứ hai, "@tomas bỏ ruộng này": Tomas thôi làm ruộng đó, ruộng còn lại vẫn làm. Bỏ ruộng cuối: hỏi lại.
3. "@tomas list my chests", "@tomas remove 1": hỏi lại và nói hậu quả. Đồ trong rương còn nguyên.
4. "@mira remove the label": chữ trên biển mất ngay. Mira đang cầm đồ mà "@mira forget the work area", `yes`: đồ về rương, không mất món nào.
5. Odette bán hết hàng: báo đúng một lần số hàng và Emerald. Chủ offline lúc bán hết, khởi động lại server rồi vào: nghe báo cáo đúng một lần.
6. Vứt gậy, "mất gậy rồi": nhận một cây. Xin tiếp khi còn gậy, hoặc trong 5 phút: không có thêm.

**Bram, Aldric, `!quiet`**
1. `@bram build cottage` khi rương trống: chỉ nêu món còn thiếu, khung sáng khoảng 25 giây, người đứng cạnh không thấy. Bỏ đủ đồ, hỏi `@bram còn thiếu gì`: báo đủ, vẫn chờ "yes".
2. Báo giá `black_pearl_ship`: tối đa 12 loại và "And N more kinds". Đo MSPT lúc báo giá.
3. San đất, cầu chéo, chuyển nhà: khung đúng chỗ, nhà chuyển hiện ở đích.
4. `!next` và "@aldric giờ nên làm gì" với người mới và người đã mạnh: 2 tới 3 gợi ý hợp lý, thử đúng câu được gợi ý.
5. Chỉ khi `BRAM_CONTRACT_V2=true`: việc của A đang nghỉ, A thoát; B thuê, cho nghỉ rồi thoát; A vào lại: `@bram resume` làm tiếp được việc của A, không mất khối nào của cả hai.
6. Kiểu v1: xác nhận hủy việc rồi tắt director ngay, bật lại: phí được hoàn đúng một lần.
7. `!quiet` rồi đánh một NPC cướp: hết câu khiêu khích, vẫn thấy cảnh báo, giá và phần thưởng. Chết rồi vào lại: vẫn giữ. `!im lặng`: mở lại.

### 2.10 `!spawntoggle` cùng các tính năng mới
Đọc `docs/living-world-npc/spawn-toggle.md` trước. Người gõ lệnh phải có trong `OPS_USERS` của server test. Mỗi bước: `on`, chờ `!spawntoggle status` báo hết pending, kiểm tra, rồi `off`.
1. Khởi động: 0 lỗi mixin (`NpcFakeSpawnMixin`, `NpcAuxiliarySpawnMixin`). Khi đang `off`: thương nhân, NPC PvP, đồng đội, Bram, God và từng loại thợ đều xuất hiện được, và có tag `mc1_owned` (`tag <tên> list`). Log không có `ERR NPC_`.
2. Đang `!spar garrett 1` thì `on`: Garrett biến mất, máu trở lại như đầu trận. Sau khoảng 5 giây, quái và rơi từ cao gây sát thương bình thường.
3. Thư mời đang đi thì `on`: hoàn 3 Emerald đúng một lần, thương nhân không tới sau khi `off`.
4. Bram xây được khoảng nửa cottage thì `on`: phần đã xây còn nguyên, phí của việc đó được hoàn đúng một lần, giàn giáo được dọn.
5. Có thương nhân ở lại làng thì `on` rồi `off`: anh ta không tự quay lại, mời lại được.
6. Đồng đội còn số dư, và đồng đội đang nghỉ 10 phút: `on` thì số dư được hoàn đúng một lần. Thuê lại sau `off`: cấp vẫn còn.
7. Đang mở cửa sổ mua bán hoặc đang trả tiền thì `on`: không mất Emerald, không mất đồ, không nhân đôi.
8. `on`, tắt director, bật lại, rồi `off`: như trên, không hoàn hai lần.

### 2.11 Đi hang cùng Dorin
Bật `AI_WORKER_DORIN=true`, cần cả jar mới và director mới. Thuê Dorin qua Orin trước. Đếm Emerald và đồ trước, sau mỗi bước. Khung sáng chỉ client thật mới thấy.
1. `@dorin đi hang với tôi 1 tiếng`, rồi `no`: báo 18 Emerald, không mất gì. `@dorin how does caving work?`: không mất gì.
2. `@dorin come caving with me`, `yes`, với rương lương có tiền, rồi với rương trống: lần sau trừ đúng 6 Emerald trong túi. Dorin tới cạnh bạn trong khoảng 20 giây, kể cả khi đang đào hầm ở xa.
3. Vào hang tối: đuốc cắm thưa đều, không cắm hai lần một chỗ, không cắm trong nhà. Than, sắt, đồng lộ ra được đào cả mạch. Quặng trong vòng 24 block quanh Bell và quặng dưới chân bạn còn nguyên.
4. Gặp kim cương: báo tọa độ một lần, khung sáng xuyên đá, Dorin không tự đào. `đào giúp ta`: đào hết mạch, khung biến mất. Trong Nether ở Y 15: nghe được ancient debris trong đá, đào được cạnh lava mà không có lava chảy ra.
5. Chạy xa hơn 32 block, rơi xuống tầng dưới, chết rồi hồi sinh: Dorin theo kịp. Qua cổng Nether rồi quay lại: Dorin có mặt sau khoảng 20 giây, giờ không chạy lúc vắng mặt.
6. Dưới sâu, có lối đi bộ: `đưa ta lên mặt đất` thì dẫn đi và chờ. Trong hốc kín: đào bậc thang, đi lên không phải nhảy khi có đá cuội. Đứng chắn ngay trước Dorin: anh ta chờ và nhắc. Bên dưới hồ: rẽ hướng khác hoặc dừng và nói lý do, nước không tràn. Trong Nether: dẫn về chỗ đã vào.
7. `stop`, `wait here`, `follow me`, `how long left?`: đúng nghĩa. `@sera follow me` vẫn là của Sera.
8. Túi đầy rồi `give me the ore`: không món nào rơi hay mất, phần còn lại vẫn ở chỗ Dorin. Vứt đuốc cho Dorin khi hết đuốc: anh ta dùng.
9. Còn khoảng 15 phút, `that's enough`: trả quặng, 4 Emerald vào số dư, một lần. Việc đào hầm dở đi tiếp đúng chỗ. Làm lại nhưng thoát game 6 phút: vào lại được báo, hoàn một lần.
10. Khởi động lại director, rồi cả server, giữa chuyến: vào lại trong 5 phút thì giờ, đuốc, quặng còn nguyên. Khung sáng cũ không còn.
11. Hai người chung một Dorin: khi A đi hang, `@dorin status` của B báo chỗ trong hàng. B xin đi hang: được gọi khi tới lượt.
12. Đang đi hang thì `!spawntoggle on`: Dorin và khung sáng biến mất, quặng và tiền chưa dùng về rương hoặc túi đúng một lần.
13. Đi hang hoặc đào hầm tới đủ 60 điểm (`humanai dorin cave status dorin-<tên>`, trường `bond`): báo cuốc mới một lần, quặng rơi nhiều hơn.
14. Đo MSPT khi hai người đi hang lớn cùng Dorin và Brokk, và lúc tìm đường lên.

### 2.12 Rương do người chơi chọn
Cần cả jar mới và director mới, bật Mira, Tomas, Dorin, Odette và `BRAM_CONTRACT_V2=true`. Đếm Emerald và đồ trước, sau mỗi bước.
1. Thuê từng thợ giữa nơi hoang vắng: không có rương hay biển nào tự mọc ra. Câu đầu tiên hỏi rương lương. Không nhìn rương mà nói "this one": được nhắc nhìn vào rương. "rương này được không?", "no": không chọn gì.
2. Khởi động lại director, rồi cả server, khi chưa trả lời: `@dorin status` hỏi lại. Nhìn vào rương, nói "rương này": xác nhận kèm tọa độ, rồi hỏi rương tiếp theo.
3. Trả lời khi đang nhìn: biển trên rương, barrel, nửa bên kia của rương đôi: nhận đúng rương. Rương loot chưa mở, rương lương của người khác: từ chối và nói lý do.
4. "đặt rương ở đây" khi nhìn đất trống, cỏ, sát tường, dưới trần thấp, mặt nước, ruộng, trên một rương khác: chỉ đặt chỗ trống có nền cứng, rương và biển quay về phía bạn, không đè block nào. Rương thứ tư trong ngày: từ chối.
5. Thuê thợ thứ hai gần đó: câu hỏi nêu tên và tọa độ rương của thợ thứ nhất. "dùng chung với Mira", "chung rương": nhận đúng rương đó.
6. Ba thợ chung một rương có 5 Emerald và 1 Emerald Block, cùng làm: tổng lương đã trả + số dư + còn trong rương không đổi. Hết tiền: mỗi thợ báo một lần. Nạp lại: tự làm tiếp.
7. "this is the pay chest for everyone" / "rương này trả lương cho tất cả": mọi thợ và Bram đổi rương, hợp đồng của người khác giữ nguyên.
8. Lấy rương lương làm rương chung của Mira, và ngược lại: bị từ chối. Dán nhãn Mira rồi chọn rương đó làm rương lương cho Dorin: Mira không cất vào và không lấy Emerald ra.
9. Hai thợ chung một rương do thợ đặt: cho một người nghỉ, rương còn. Cho người kia nghỉ khi rương rỗng: rương và biển biến mất. Còn đồ thì rương ở lại.
10. "dọn rương đi" khi nhìn rương đó: còn đồ hoặc còn người dùng chung thì từ chối; rỗng thì dọn. Nhìn rương của bạn: từ chối.
11. Đập rương lương và rương đồ đào khi thợ đang làm, sau khi thuê hơn 20 phút: hỏi đúng rương bị mất, đợi thêm 20 phút. Chỉ rương mới: tự làm tiếp.
12. Thế giới có hợp đồng và rương từ bản trước: vẫn chạy, vẫn "dọn rương đi" được, vẫn tự dọn khi hết hợp đồng.
13. Jar cũ với director mới: "đặt rương ở đây" không đặt gì, chỉ dùng rương đang nhìn. Jar mới với director cũ: thuê Mira, Tomas, Odette khi đang nhìn một rương thì được, không nhìn thì bị từ chối bằng lời.

14. Thuê Dorin ở Orin và Bram ở Cedric, nhìn vào rương rồi chỉ nói "this one" hoặc "rương này", không kèm `@tên`, có người khác đứng cạnh: đúng thợ đó nhận rương, thương nhân không trả lời thay.
15. Đập rương chung của Mira và rương hàng của Odette sau khi thuê hơn 20 phút: hỏi đúng rương đó, đợi 20 phút rồi mới về.

### 2.13 Tên và khởi động
Cập nhật cả hai container cùng lúc.
1. Khởi động cả hai container. Log `ai-director` không có `Could not register project NPC names`, không có `The server refused the NPC name`. Trong 1 phút, `@god hello` có God.
2. Gọi Odette và thuê Dorin: bảng Tab và tên trên đầu là `Odette`, `Dorin`, chữ đầu viết hoa, không có `_`. Đây là hai tên có tài khoản Mojang viết thường, nên phải thử khi server ra được Internet.
3. Lần lượt cho mọi thương nhân, NPC PvP, đồng đội, thợ và God xuất hiện: tên trong `/list` viết đúng như trong `ai-director/personas`, skin đúng ngay khi hiện ra.
4. Khởi động lại server, làm lại bước 2. `usercache.json` có NPC với UUID offline. Người chơi thật vào lại vẫn giữ đồ, vị trí, quyền op và whitelist.
5. Thế giới từng có `Odette_Broker`, `Dorin_Deepdelve` đang làm việc: sau khi nâng cấp chỉ còn một Odette, một Dorin, hợp đồng và rương còn nguyên.

## 3. Thử sau, khi mục 2 đạt (bật từng cờ trên server test)

- **Đồng đội v2, Bram v2:** đồng đội chết, chủ thoát, director khởi động lại khi không ai online: số dư giữ nguyên. Bram chuyển nhà tới 50% thì khởi động lại riêng Minecraft, rồi riêng director: việc xong, tổng block không đổi.
- **Mira, Tomas, Odette, Dorin, Kestrel:** chạy `test-phase-h1.py`, `h2`, `ho`, `h3`, `h4`.

### Thuê thợ qua chat: bật `AI_WORKER_DORIN`, rồi lần lượt các thợ khác

1. Hỏi Orin "anyone I can hire?": không có hợp đồng, không có bot. Nói "yes": Dorin hiện trên đất khô, tên `Dorin`. Làm lại khi đang bơi xa bờ: bị từ chối.
2. Chỉ rương lương và rương đồ đào (mục 2.12), "@dorin dig north 100 blocks" rồi "yes": không có rương nào tự xuất hiện. Có Emerald thì bắt đầu đào.
3. Khoanh kho bằng Wand, thuê Mira, nhìn vào một rương đôi có sẵn, nói "this one".
4. Dừng Dorin khi đang giữ cuốc của bạn, các rương và túi đều đầy: cuốc còn nguyên qua khởi động lại, có chỗ thì trả.
5. Lấy hết Emerald: thợ rời đi sau khoảng 2 phút, nạp lại thì quay về.
6. Khởi động lại riêng Minecraft: cờ và giá được gửi lại. Tắt cờ: đồ được trả, bot rời server.
7. Mọi câu trả lời trong chat không có `id=`, `ERR`, `STOPPED`, `phase=`.
8. Đặt một file `mc1-worker-contracts.nbt` hỏng: được đổi tên thành `.corrupt-*`, không bị ghi đè.
9. **Dorin:** đào hầm ngay dưới đường ray có đuốc redstone: dừng, không món nào rơi ra, báo tọa độ. Đào cạnh vách ván gỗ và cạnh rương của chính Dorin: vẫn đào.
10. **Tomas:** chuồng 22–23 con bò, nhiều lúa mì: không bao giờ quá 24 con. Đập rương nông sản giữa lúc thu hoạch: báo một lần, tạm dừng; đặt lại rương thì làm tiếp và giao đủ.
11. **Kestrel:** tới hạn trả bản đồ hoặc Emerald đúng lúc chủ đang ở màn hình chết: hồi sinh rồi mới nhận, đúng một lần. Ba bản đồ cùng lúc: tổng cộng 2 chunk mỗi giây.
12. **Odette:** hết hàng rồi đi xa cho chunk đóng, có người chơi khác online: quay lại sau khoảng 10 phút, không sớm hơn, không lặp câu chat. Kim la bàn đã gắn Lodestone không bị bán.
13. **Mira:** rương có biển người chơi tự ghi: từ chối dán nhãn, chữ giữ nguyên.
14. Rương lương ở xa, hợp đồng chưa trả lương: sau mỗi lần Java nạp chunk để xem rương, và sau khi tắt server giữa lúc đó, `/forceload query` không còn chunk ấy.
15. Đang chưa nạp chunk rương lương mà đặt hầm mới: rương cũ giữ nguyên. Đập rương thợ đã đặt, thay bằng barrel hoặc rương của mình đúng chỗ đó, chọn lại rồi kết thúc hợp đồng: barrel và rương còn nguyên.
16. Bản build thử ném lỗi trong một hợp đồng Tomas (không commit): server không sập, chủ nhận một câu báo, hợp đồng của người khác vẫn chạy.

## 4. Luật an toàn

- Không push hoặc merge vào `main`, không rebase nhánh đã đẩy, không force push.
- Không đụng container, volume, RCON, `.env` của production. Server test tách biệt, chỉ mở 127.0.0.1, tối đa 1.5 CPU và 3 GB RAM.
- Không commit secret, SPEC, REVIEW, email công ty. Dùng email noreply của GitHub.
- Cờ thợ mới vẫn mặc định tắt trong repo.

## 5. Bàn giao

1. Jar do CI commit. Báo cáo ghi SHA-256 của jar đã thử.
2. Ghi kết quả vào mô tả PR. Không có `gh` thì gửi link compare và bảng để chủ repo dán. Bảng gồm: mục thử, kết quả, số đo hoặc dòng log, và lỗi đã sửa kèm commit.
3. Mục nào chưa chạy thì ghi "chưa chạy" và lý do. Không ghi "đạt" cho việc chưa chạy.
4. Mục nào trượt: ghi cách tái hiện và log, không tự đổi thiết kế.
5. Mục 2 đạt mà mục 3 chưa xong: vẫn bàn giao được, ghi rõ phần còn thiếu.
6. Xong thì dừng, chờ duyệt.
