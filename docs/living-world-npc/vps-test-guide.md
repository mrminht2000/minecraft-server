# Build jar và thử nhánh `release/jar-phase-h`

Dành cho agent thực thi trên VPS. Việc của bạn là chạy thử trên server test tách biệt và báo kết quả thật.

**Trạng thái:** PR #22 đã merge khi chưa có jar mới, nên production vẫn chạy jar cũ (`6b55e9f`). Jar mới vào `main` bằng một PR mới từ nhánh này. Đang ở lượt 4, bắt đầu từ mục 0. Người viết code cập nhật file này trong nhánh mỗi khi có việc mới.

**Jar do CI build:** workflow `CI - Build Java Mod` build jar, chạy test Java, rồi tự commit `build(mod): jar for …` vào nhánh, kèm `MODS_SYNC_REV` mới. **Không commit jar build tay nữa.** Vẫn dùng `scripts/build-human-ai-mod.sh` để thử tại chỗ; xong thì trả file jar về như trong Git.

## 0. Lượt 4: thử đúng jar do CI build

Nếu lượt 3 chưa chạy xong thì hoàn tất trước: `test_hp6` 5/5, nhốt trong vùng Bell, nhốt bằng obsidian, `test-phase-hp.py --mode full` 17/17, FLATTEN dưới nước có đủ đất.

1. `git fetch`, fast-forward. Phải có commit `build(mod): jar for …` của `github-actions[bot]`. Chưa có thì xem log của workflow, ghi lại lỗi và báo, không tự đẩy jar thay.
2. `bash scripts/mod-jar-rev.sh --check` thành công. SHA-256 của jar khớp với nội dung commit.
3. Khởi động server test với đủ 31 mod và **jar lấy từ nhánh**: 0 lỗi mixin. Chạy `test_hp6` 2 lần: đạt cả 2.
4. Bell chỉ chặn NPC PvP. Người chơi thử đứng trong 64 block quanh Bell:
   - Rowan tới được, mỗi lần cách nhau ít nhất 40 phút. Garrett, Riven và các NPC PvP khác không tới.
   - Ban ngày đoàn buôn tới được. Phục kích và săn đêm không xảy ra.
   - Đang AFK hoặc mới vào dưới 3 phút: Rowan và đoàn buôn cũng không tới.
5. NPC PvP không đánh nhau: gọi Vanguard, Duskshot, Riven, Vexia, Kaelen đứng gần nhau và gần người chơi thử trong 5 phút. Log không có `DUEL_START` giữa hai NPC PvP. Rowan gặp Riven thì vẫn đánh như trước.
6. Đạt hết thì mở PR mới từ `release/jar-phase-h` vào `main`, kèm bảng kết quả. Báo ngay, rồi mới làm mục 3.

## 1. Build

1. `git fetch`, chuyển sang `release/jar-phase-h`. Đọc `git log 6b55e9f..HEAD -- mods-src`.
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

### 2.8 Thuê đồng đội và Bram kiểu cũ
Hỏi "thuê được ai?" thì không ai bị thuê và không mất Emerald. Nói "thuê Sera", hoặc "đồng ý" sau khi được chào giá, thì thuê đúng một lần. Thử cả khi LLM bật và tắt.

## 3. Thử sau, khi mục 2 đạt (bật từng cờ trên server test)

- **Đồng đội v2, Bram v2:** đồng đội chết, chủ thoát, director khởi động lại khi không ai online: số dư giữ nguyên. Bram chuyển nhà tới 50% thì khởi động lại riêng Minecraft, rồi riêng director: việc xong, tổng block không đổi.
- **Mira, Tomas, Odette, Dorin, Kestrel:** chạy `test-phase-h1.py`, `h2`, `ho`, `h3`, `h4`.

### Thuê thợ qua chat: bật `AI_WORKER_DORIN`, rồi lần lượt các thợ khác

1. Hỏi Orin "anyone I can hire?": không có hợp đồng, không có bot. Nói "yes": Dorin hiện trên đất khô, tên `Dorin_Deepdelve`. Làm lại khi đang bơi xa bờ: bị từ chối.
2. "@dorin dig north 100 blocks" rồi "yes": rương đặt cạnh hầm, không đè block nào. Có Emerald thì bắt đầu đào.
3. Khoanh kho bằng Wand, thuê Mira, chỉ một rương đôi có sẵn làm rương lương.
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
15. Đang chưa nạp chunk rương lương mà đặt hầm mới: rương cũ giữ nguyên, không có rương thứ hai. Thay rương được cấp bằng barrel rồi kết thúc hợp đồng: barrel còn nguyên.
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
5. Mục 2 đạt mà mục 3 chưa xong: vẫn bàn giao được, ghi rõ phần còn thiếu. Mọi cờ ở mục 3 đang tắt.
6. Xong thì dừng, chờ duyệt.
