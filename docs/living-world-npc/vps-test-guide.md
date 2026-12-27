# Build jar và thử nhánh `release/jar-phase-h` (PR #22)

Dành cho agent thực thi trên VPS. Việc của bạn là build, chạy thử trên server test tách biệt và báo kết quả thật.

Jar trong `mods-custom` đang là bản cũ (commit `6b55e9f`), nên mọi thay đổi Java sau đó chưa có trên production.

**Trạng thái:** lượt 1 và lượt 2 đã đạt mục 1 và mục 2, trừ HP-6 và các phần cần client thật (mở GUI mua bán, icon Bell, Hero of the Village thật). Đang ở lượt 3, bắt đầu từ mục 0. Người viết code cập nhật file này trong PR mỗi khi có việc mới.

## 0. Lượt 3: HP-6, rồi commit jar và làm mục 3

Lượt 2 đạt HP-12, God, `!afk`, NPC đi dạo và Bram dưới nước. Không cần thử lại các mục đó.

HP-6 trượt vì blink khi kẹt sẵn sàng sau 2 giây, còn đập khối chỉ bắt đầu sau 4 giây không đánh trúng. Đã sửa trong code: NPC bị nhốt phải đập khối trước. Blink chỉ mở lại khi hết một lượt đập 8 giây mà chưa ra, hoặc khi không có khối nào được phép đập. Script test giữ nguyên.

1. Build lại jar, chạy `scripts/test-human-ai-java.sh` (18/18), khởi động đủ mod: 0 lỗi mixin.
2. Chạy riêng `test_hp6` 5 lần: đạt cả 5. `adjacent_cage_blocks_broken` phải có khối, tường có sẵn còn nguyên, `escape_ticks` không quá 320.
3. Nhốt NPC như HP-6 nhưng trong vòng 24 block quanh Bell: 0 block bị phá, NPC vẫn ra được bằng blink khi mục tiêu cách hơn 4,5 block.
4. Nhốt NPC bằng obsidian, ngoài vùng Bell: NPC vẫn ra được bằng blink khi mục tiêu cách hơn 4,5 block, không đứng kẹt mãi.
5. `test-phase-hp.py --mode full`: 17/17.
6. FLATTEN dưới nước, lần này có rương đất đủ dùng: xong 196/196. Lượt 2 tạm dừng vì thiếu đất là đúng thiết kế.
7. Mục 1 tới 5 đạt thì commit jar + SHA-256, push vào nhánh, cập nhật PR #22. Mục 6 trượt thì ghi lại nhưng vẫn commit jar, vì FLATTEN không liên quan tới bản sửa này.
8. Làm tiếp mục 3. Mọi cờ ở mục 3 đang tắt, nên lỗi ở đó không chặn jar: ghi lại rồi thử thợ kế tiếp.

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
1. Vào vùng 64 block quanh Bell: có icon Hero of the Village và một dòng ngắn. Ra khỏi vùng: icon mất. Giá mua bán với dân làng không đổi.
2. Có Hero of the Village thật: icon và thời gian thật không bị ghi đè.
3. Có thương nhân, Bram và NPC khác online: số người cần ngủ đúng bằng số người chơi thật ở Overworld.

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

1. Commit jar mới vào `release/jar-phase-h`, ghi SHA-256.
2. Cập nhật mô tả PR #22, không mở PR mới. Mô tả có bảng: mục thử, kết quả, số đo hoặc dòng log, và lỗi đã sửa kèm commit.
3. Mục nào chưa chạy thì ghi "chưa chạy" và lý do. Không ghi "đạt" cho việc chưa chạy.
4. Mục nào trượt: ghi cách tái hiện và log, không tự đổi thiết kế.
5. Mục 2 đạt mà mục 3 chưa xong: vẫn bàn giao được, ghi rõ phần còn thiếu. Mọi cờ ở mục 3 đang tắt.
6. Xong thì dừng, chờ duyệt.
