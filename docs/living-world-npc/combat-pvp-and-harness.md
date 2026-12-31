# 03. Combat PvP 26.4.1, Thú Cưỡi, Harness Tự Học & Chống Cheese

Tài liệu này đặc tả toàn bộ hệ thống chiến đấu thời gian thực 20 TPS ([HumanAiController.java](../../mods-src/mc1-human-ai/src/main/java/dev/nguyenngocminh/mc1/humanai/HumanAiController.java)), bộ tự học **Combat Harness v4.6** ([combat_harness.py](../../ai-director/src/combat_harness.py)), **Dynamic Elo**, hệ thống **Lời thoại Giao tranh HT.3** ([combat_barks.py](../../ai-director/src/combat_barks.py), `HtCombatBarkPolicy.java`) và cơ chế **Chống Cheese 3 Tầng**.

---

## 1. Kiến trúc Ưu tiên Trong Mỗi Tick Chiến đấu (20 TPS Priority Stack)

Mỗi tick (50ms), `HumanAiController.tickCombat()` xử lý theo thứ tự ưu tiên chặt chẽ để AI phản xạ tự nhiên như người chơi PvP kinh nghiệm:

```mermaid
flowchart TD
    T0["0. Global Survival Reflexes<br/>Anti-Boat/Minecart • Natural Trap Break • Water MLG<br/>Anti-Magic Milk Cleanse • End Anti-Void Guard"] --> T1
    T1["1. Consumable / Heal<br/>Golden Apple (hữu hạn theo maxGapples) • Chorus Dodge"] --> T2
    T2["2. Tactical Retreat & Disengage<br/>Yếu HP (<34%) hoặc bị cheese không đánh trúng ai"] --> T3
    T3["3. Squad Cleric Support<br/>Ném Splash Healing cứu đồng đội/chủ • Splash Debuff/Swiftness"] --> T4
    T4["4. Active Shield Block<br/>Chặn tên/đòn (tự nhường nhịp nếu Trident/Fire Charge sẵn sàng!)"] --> T5
    T5["5. MC 26.4.1 Signature Weapons<br/>Wind-Charge + Mace Smash • Kinetic Spear Charge<br/>Trident Loyalty Throw • Fire Charge • Multishot Crossbow"] --> T6
    T6["6. Mobility & Zoning Tools<br/>Predictive Ender Pearl • Wind Charge Anti-Pillar • Cobweb Snare"] --> T7
    T7["7. Core Melee / Ranged Micro<br/>W-Tap • Jump-Crit • Circle-Strafe • Axe Shield-Break<br/>Shield-Bait & Hit-Selecting • Squad Frontline Peel • Mounted Steering"]
```

---

## 2. Chi tiết Các Phong cách & Vũ khí PvP `26.4.1`

### 2.1 Cú nhảy Mace (`Talon`, `Ignis`, `Malrec`, Harness Unlock)
1. Cần trần thoáng `6` khối và tầm `1.5–10m`; ngoài Talon thì phải còn Wind Charge. Lấy đà `1s` (cúi người, tiếng gầm, hạt, action-bar `"✦ <bot> crouches for a Mace leap. Shield up!"`), rồi bật lên.
2. Trên không, NPC tính lại hướng bay mỗi tick theo chỗ người chơi đang chạy tới (`MoveShapes.leapSpeed`). `4` tick cuối thì hướng cố định: đó là lúc để bước sang bên.
3. Chạm đất tạo một hố chấn động bán kính `4` khối: trong `1.6` khối là cú smash thật, ra xa thì yếu dần và bị hất lên. Bước sang bên tránh được cú đập, giơ khiên đỡ được cả phần chấn động.
4. Sau đó NPC choáng `1.1s` nếu trúng, `1.8s` nếu hụt. Log: `PVP_SKILL <bot> SMASH_DIRECT` hoặc `SMASH_MISSED`.

### 2.2 Kinetic Spear Charge & Reach-Jab (`CombatStyle.LANCER`: `Vanguard`, `Kaelen`, `Sir Garrick`)
- Nhận diện thương 26.4.1 qua tag `ItemTags.SPEARS` (tự tương thích cả thương modded).
- Ở tầm `4.8–12.5m` (có đường ngắm thoáng), kích hoạt `useItem` giữ thương lao thẳng tốc độ cao (`spearChargeTicks = 24`, hồi chiêu `5.75s`, lấy đà `1s` trước khi lao).
- Trong giao tranh cận chiến, tận dụng tầm với vượt trội (`4.35m` so với `3.35m` của kiếm) kết hợp enchant `minecraft:lunge`.

### 2.3 Enchanted Trident & Fire Charge (`Corvus`, `Sir Garrick`, `Ignis`)
- **Trident (`Items.TRIDENT`)**: Giữ kéo đủ `11 tick`, khóa chính xác góc ngắm đón đầu (`leadAim`), buông ném (`releaseUsingItem`); với `Loyalty II` đinh ba tự bay về tay; hồi chiêu `5.25s`.
- **Fire Charge (`Items.FIRE_CHARGE`)**: Tạo thực thể `SmallFireball(level, bot, dir)` thật, bắn phá khiên/ép góc người chơi đang cố thủ, **trừ số lượng thật** (`stack.shrink(1)`), hồi chiêu `6.5s`, lấy đà `1s`. Cầu lửa của NPC không đốt khối nào (bản gốc đốt chỗ trúng, kể cả khi tắt `mob_griefing`).
- **Ưu tiên phản công**: Nếu Trident hoặc Fire Charge đang sẵn sàng ở tầm `5–19m`, NPC sẽ **phản công trước** rồi mới giơ khiên thủ tên trong lúc hồi chiêu.

### 2.4 Crossbow + Tipped Arrows (`Vexia`, `Kiana`, `Duskshot`; Multishot chỉ còn ở Harness Unlock)
- Kiểm tra `CrossbowItem.isCharged(xbow)` để nạp đạn đúng thời gian (`Quick Charge II`) rồi xả loạt **3 mũi tên tẩm hiệu ứng** (`Slowness` / `Weakness`), sau đó chuyển sang cung hoặc kiếm.
- **Cung thủ PvP** (`Vexia`, `Kiana`, `Duskshot`): nỏ bắn từng mũi, cung không có Punch. Cứ `3` phát (trong Ascension Trial: `6` phát) thì quỳ gối nạp tên `3s` (action-bar `"✦ <bot> kneels to reload!"`, tiếng ống tên): lúc đó người chơi áp sát được. Ở gần hơn `4.2m` thì rút kiếm thay vì quỳ. `Vexia` và `Kiana` có khiên, chỉ giơ lên khi người chơi kéo cung.

### 2.4b Phép của boss: báo trước và né được
- Hiệu ứng của Vexia, Malakor, Ignis, Malrec và lời gọi quái của Kaelen, Ignis, Malrec đi qua `humanai warn` (dòng log `BIG_MOVE`): NPC đứng yên giơ tay `1s`, action-bar nói phải làm gì, sau đó chỉ người còn trong `5.5` khối bị trúng. Chỉ bắt đầu khi người chơi ở trong `5` khối.
- Gây `15%` máu tối đa trong lúc lấy đà thì đòn bị phá. Hai đòn mạnh cách nhau ít nhất `3s`.

### 2.4c Chiêu mạnh (`SignaturePolicy.java`, `SignatureMoves.java`, `WeaponMoves.java`)
Chiêu đầu tiên sớm nhất sau `6s` giao tranh, sau đó cách nhau khoảng `16s`, từ `55%` máu trở xuống còn khoảng `10s`. Không dùng trong đấu tập. Mỗi chiêu: NPC hô một câu, action-bar nói phải làm gì, đứng lấy đà `0.6–1.8s` (gây `25%` máu tối đa thì phá được), rồi mới ra đòn. Tắt bằng `MC1_SIGNATURE_MOVES=false`.

- Chiêu vũ khí chỉ dùng khi NPC có vũ khí đó, và mạnh yếu theo vũ khí thật đang cầm. Học được vũ khí mới thì có thêm chiêu: Mace có Trời giáng, giáo có Lao theo giáo, nỏ có Bắn liên thanh.
- Phép: NPC cầm que phép và sách phù phép, chỉ là hình ảnh, đồ thật không đổi.
- **Không theo lối mòn**: NPC không ra cùng một chiêu hai lần liền khi còn chiêu khác. Nó thử chiêu chưa dùng với bạn trước, sau đó dùng nhiều hơn chiêu từng trúng bạn, ít hơn chiêu bạn hay né được, nhưng không bỏ hẳn chiêu nào. Nhớ riêng cho từng người chơi tới khi server khởi động lại.
- **Học thêm**: thua bạn tới mức thích ứng `3`, `6`, `9` thì mỗi mức có thêm một chiêu hợp với vũ khí đang mang; ai biết phép thì có thể học thêm phép. Mỗi NPC học theo thứ tự riêng.
- Đối thủ cho người mới: Garrett và Pip không có chiêu; Riven, Rosalind và Sylas chỉ dùng từ `55%` máu.

| Chiêu | NPC | Diễn ra | Cách đối phó |
|---|---|---|---|
| **Kiếm:** Chém Excalibur | Kaelen, Ignis, Malrec | kiếm khổng lồ hiện trên đầu, hai vạch sáng trên đất, chém một đường dài `15` khối | bước khỏi hai vạch; vạch đứng yên từ khoảng nửa giây cuối |
| Kiếm khí | Kaelen, Valkyr, Vanguard, Riven, Rosalind | hai lưỡi khí bay tới, lưỡi sau ngắm lại | né sang bên, núp sau khối, hoặc giơ khiên |
| **Rìu:** Ném rìu | Malakor, Bjorn, Talon, Brute | rìu xoay bay tới rồi quay về tay | né. **Đừng đỡ**: khiên bị khóa `5s` |
| **Giáo:** Lao theo giáo | Zahir, Vanguard | cả người lao thẳng một đường | bước sang bên |
| Mưa giáo | Zahir, Vanguard | một giáo ném lên, `14` giáo rơi trong vòng nhỏ | chạy khỏi vòng |
| Kỵ binh | Kaelen, Zahir, Vanguard | gọi ngựa, giơ khiên lùi ra xa, đứng khựng, rồi phi thẳng tới | giơ khiên, hoặc bước sang bên lúc ngựa đã tới gần |
| **Cung:** Mưa tên rộng | Duskshot | tên rơi thưa trong bán kính `6.5` khối, hơn `3s` | chạy ra, hoặc giơ khiên |
| Mưa tên dày | Vexia, Kiana | tên rơi dày trong vòng nhỏ | chạy khỏi vòng |
| Mũi tên chắc trúng | Vexia, Kiana, Duskshot, Valkyr | đường ngắm đỏ, tiếng tim đập nhanh dần, `1.8s` sau bắn; kèm một hiệu ứng xấu | **giơ khiên** về phía NPC, hoặc núp sau tường. Chạy không tránh được |
| **Nỏ:** Bắn liên thanh | Vexia | đứng yên, `2s` bắn liên tục | núp, giơ khiên, hoặc chạy ngang |
| Bắn chùm | Duskshot | ba loạt tên xòe rộng | đứng giữa hai mũi tên, hoặc giơ khiên |
| Vừa chạy vừa bắn | Kiana, Thalassa | thả diều `5.5s` | chặn đường, áp sát |
| **Mace:** Trời giáng | ai cầm Mace (Ignis, Malrec, Talon) | bay lên, lượn bằng Elytra, dừng nửa giây rồi giáng xuống; vòng lửa đi theo người chơi | chạy nước rút từ sớm để tránh tâm, giơ khiên đỡ phần chấn động `4` khối; hụt thì NPC choáng `1.8s` |
| **Trident:** Gọi bão | Corvus, Thalassa | mưa và sấm trong `45s`, mở hai chiêu dưới đây | |
| Lướt Trident | như trên, khi có bão | lao thẳng tới chỗ người chơi đứng | bước sang bên |
| Sét | như trên, khi có bão; Acolyte; cũng đánh vào người vừa trúng Trident trong bão | ba vòng tia lửa, `1s` sau sét đánh | chạy khỏi vòng |
| **Phép:** Sấm truy đuổi | Bjorn | bốn tia sét, mỗi tia đánh vào chỗ người chơi vừa đứng | chạy liên tục, đừng đứng lại |
| Thiên thạch | Ignis, Malakor | bốn quả rơi lần lượt, nổ và gây cháy | chạy khỏi vòng lửa |
| Mưa lava | Ignis, Malakor | năm chỗ có lửa, `1s` sau lava rơi xuống và đọng `2s` | đứng vào khoảng trống |
| Vùi tuyết | Bjorn | tuyết bột phủ một vùng, gây lạnh và chậm | chạy khỏi vòng; đồ da chống lạnh |
| Sóng biển | Thalassa | bức tường nước rộng `7` khối cuốn người chơi đi | chạy sang bên |
| Nanh đất | Kaelen, Morrigan | một hàng nanh chạy về phía người chơi | bước khỏi hàng |
| Hố hút | Valkyr, Malrec | kéo mọi người vào giữa rồi nổ | chạy ra ngoài, lực kéo yếu hơn chạy nhanh |
| Bão cát | Zahir | cơn lốc đuổi chậm, làm mù và hất lên | tránh đường nó đi |
| Bãi độc | Sylas | bốn vùng độc trong `3s` | rời chỗ xanh |
| Ném bình | Morrigan, Sylas, Acolyte, Doc | bốn bình rơi quanh người chơi, gây một hiệu ứng xấu | chạy khỏi vòng |
| Gọi thú | Morrigan (Vex), Sylas (Cave Spider), Malrec (Endermite) | ba con, tối đa `25s`, biến mất cùng chủ | đánh lúc NPC đang gọi |
| Ban phước | Acolyte, Doc | hồi máu và tăng sức cho cả nhóm | đánh lúc NPC đang cầu |

- **Cân bằng**: né chiêu làm người chơi mất nhịp đánh, nên NPC nào khó lên rõ rệt thì mặc đồ nhẹ hơn theo `moves_factor` trong `roaming_npcs.yaml` (đo bằng các bài `sigon*` và `sigoff*`). Tắt chiêu thì hệ số này cũng tắt.
- **Không để lại gì**: lava, tuyết, nước, mưa, tia sét và vũ khí bay chỉ được gửi cho client ở gần, server không đặt khối nào. Nhà không cháy, server tắt giữa chừng cũng không sót. Nanh, tên (thẻ `mc1_move`), thú gọi ra (`mc1_minion`) và ngựa của chiêu Kỵ binh là thực thể thật và bị xóa khi hết chiêu; nanh và tên chỉ gây hại cho người trong trận.
- Sát thương dùng loại của game (`lava`, `freeze`, `lightning_bolt`, ...) nên Fire Resistance, giáp và totem vẫn có tác dụng.
- Log: `SIGNATURE <bot> <chiêu> at <người chơi>`, trúng thì `PVP_SKILL <bot> <chiêu> target=`.

### 2.4d Ngoại hình, màn ra mắt và hào quang (`NpcPresence.java`, `NpcTheme.java`)
- **Giáp không che skin**: áo và quần giáp vẫn bảo vệ như thường nhưng không hiện ra (bỏ `asset_id` trong `minecraft:equippable`); mũ vốn đã không hiện. **Giày luôn hiện** và có trim riêng của từng NPC: nhìn giày để biết NPC mặc chất liệu gì, ví dụ có phải Netherite hay không.
- **Ra mắt**: `1.5s` vòng hạt khép lại rồi nổ ra theo màu của NPC. Còn nửa máu thì có một đợt bùng nổ và hào quang mạnh hơn. Trong trận có hai đốm sáng bay quanh NPC.
- **Bốn boss** (Kaelen, Ignis, Valkyr, Malrec): có cánh hạt, tên hiện giữa màn hình khi vào trận, và thanh máu cho người chơi trong `48` khối.
- Chỉ là hình ảnh và âm thanh. Tắt bằng `MC1_NPC_EFFECTS=false` (đọc lúc server khởi động): không còn màn ra mắt, hào quang, tên và thanh máu boss. Giáp vẫn ẩn, hiệu ứng của chiêu vẫn còn.

### 2.5 Shield-Bait, Hit-Selecting & Squad Frontline Swap (Peel)
- **Axe Shield-Break**: Khi đối thủ giơ khiên ở `<= 4.6m` → tự đổi rìu (`ItemTags.AXES`) chém vỡ khiên (`shieldDisabledTargetTicks = 100`) rồi lập tức đổi kiếm/chùy dồn sát thương.
- **Squad Peel**: Khi đồng đội cùng `squadId` đang rút lui (`retreatTicks > 0`) hoặc `< 45% HP`, NPC tuyến đầu tự đổi hướng lao chắn giữa người chơi và đồng đội để câu thời gian cho đồng đội ăn Golden Apple hoặc được Cleric hồi máu.
- **Đội hình (`SquadPolicy.java`)**: cặp đôi thay nhau vào cận chiến. Các nhóm khác (Trial, đội đột kích, thợ săn) thì vây quanh: người nhiều máu nhất dẫn đầu, người cận chiến chia đều các phía, cung thủ và Cleric đứng phía sau khoảng `11` khối, lệch sang bên để đồng đội không chắn đường tên. Dưới `35%` máu thì lùi ra sau, nếu còn đồng đội khỏe hơn.
- **Phối hợp chiêu**: cả nhóm chỉ ra một chiêu mạnh mỗi lúc, để người chơi đọc được. Khi một chiêu khống chế trúng (tuyết, hố hút, bão cát, sóng, bãi độc, ném bình), đồng đội được ra chiêu tiếp gần như ngay lập tức.

### 2.6 Hệ thống Thú cưỡi 20 TPS (`mc1_mount`)
- Triệu hồi qua `WorldDirector._spawn_npc_mount()` với NBT MC 26.4.1:
  ```snbt
  {
    Tame:1b,
    PersistenceRequired:1b,
    DeathLootTable:"minecraft:empty",
    drop_chances:{saddle:0.0f,body:0.0f},
    Variant:0,
    CustomName:{text:"Valoria Warhorse",color:"gold"},
    equipment:{
      saddle:{id:"minecraft:saddle",count:1},
      body:{id:"minecraft:diamond_horse_armor",count:1}
    },
    Tags:["mc1_mount","mc1_mount_vanguard"]
  }
  ```
- Gắn qua `/humanai mount <bot> <tag>` (`bot.startRiding(mount, true, true)`).
- Đang cưỡi thì NPC **không cúi người** (`crouch()`): Minecraft coi cúi là xuống ngựa. Đường đi tính theo chân ngựa (`NpcNavigator.walker()`), và NPC không blink khi đang cưỡi. Chỉ xuống ngựa khi ngựa không đi tiếp được `3s` hoặc đối thủ ở gần mà khuất sau vật cản.
- `steerMountToward()` điều khiển hướng quay, vận tốc và nhảy vượt bậc `1 block` mượt mà ở 20 TPS.
- **Chống farm tuyệt đối**: Khi NPC chết, detach hoặc despawn → `HumanAiManager.clearMount()` gọi `mount.discard()` làm ngựa biến mất hoàn toàn (`0` đồ rơi); kể cả người chơi giết trực tiếp con ngựa cũng không rơi yên hay giáp nhờ `DeathLootTable:"minecraft:empty"` và `drop_chances:0`.

---

## 3. Tự Học Chiến Thuật (Combat Harness v4.6) & Dynamic Elo

### 3.1 Lực chiến và nhóm độ khó (`MC1_PVP_POWER=true`, mặc định)
Đối thủ PvP được trang bị theo **lực chiến** của người chơi ([combat_power.py](../../ai-director/src/combat_power.py)), không theo `gear_tier`. **Chỉ tính trang bị**: giáp, khiên, vũ khí, phù phép, cung có tên. Táo vàng, totem, thuốc không tính, đó là lợi thế riêng của người chơi. Bộ sắt trơn, kiếm sắt và khiên là 100 điểm; Diamond Protection III, Sharpness IV, có khiên là 322. Đồ càng tốt thì điểm tăng nhanh hơn một chút (`GEAR_GROWTH`), vì người có đồ tốt thường mang nhiều táo hơn.

- `player_power()` lấy bộ đồ mạnh nhất trong 10 phút gần đây (mỗi người được xem 1 lần mỗi phút), nên cởi giáp trước trận không có tác dụng.
- Mục tiêu người chơi thắng theo nhóm (`difficulty` trong `roaming_npcs.yaml`): `easy` 70%, `medium` 58%, `hard` 45%, `boss` 35%. Độ khó của thế giới không đổi các mục tiêu này.
- `build_loadout()` ([combat_kits.py](../../ai-director/src/combat_kits.py)) chọn trong các bộ soạn sẵn (9 mức giáp, 9 mức vũ khí, lệch nhau tối đa 1 mức), giữ đúng loại vũ khí của NPC, rồi chỉnh máu, sát thương và tốc độ đánh tối đa 10%. Chỉ người chơi yếu hơn bộ yếu nhất mới gặp đối thủ bị giảm nhiều hơn (tới 40%).
- **Giáp cùng chất liệu với người chơi (`armor_grade`, `_LOOKS`)**: từ ba mảnh Iron, Diamond hoặc Netherite trở lên thì NPC mặc đủ bộ cùng chất liệu. Độ khó không đổi: mức Protection, vũ khí và máu được chọn để đúng lực chiến cần có. Chỉ khi mức yếu nhất của chất liệu đó vẫn quá mạnh thì NPC mặc thấp hơn một bậc. Đang đeo Elytra thì áo ngực trong túi đồ được tính, vì người chơi sẽ mặc vào khi đánh.
- Số riêng của từng NPC trong `roaming_npcs.yaml`, lấy từ các trận đo trên server thật: `power_factor` (kỹ năng, tầm đánh, mánh), `pvp_health` (máu gốc, mặc định 24), `pvp_damage` (sát thương gốc khi cầm vũ khí tốt nhất, chỉ cho NPC có vũ khí quá nhẹ như giáo), `growth` (theo người chơi nhanh hay chậm). Đổi đòn đánh của một NPC thì phải đo lại các số này.
- Đồ rơi là đồ NPC đang mặc.
- **Phong độ** −8% tới +8% mỗi lần gặp: từ 3% trở lên có câu nói (`form_line`), động tác và hạt; phần thưởng tăng giảm theo.
- **Trả thù**: hạ được người chơi rồi, NPC đứng lại chỗ đó **2 phút** (`VICTORY_WAIT_TICKS`), không đánh người chơi nào trước (chỉ tự vệ trước quái). Người vừa thua hoặc đồng đội đánh thì trận đấu tiếp tục, NPC không được hồi máu giữa chừng. Hết giờ NPC mới đi. Đánh một thành viên của nhóm thì cả nhóm đánh lại. Trial và người chơi AFK không áp dụng.
- **Giúp người đang thua**: thua NPC từ trận thứ 3 liên tiếp thì NPC dễ và trung bình yếu đi 10%, mỗi trận thua thêm 10%, tối đa 30%; thắng một trận thì bớt một bậc (`beginner_help`, tính từ lịch sử nên khởi động lại không mất). Đồ rơi, kinh nghiệm và điểm hạng giảm cùng tỷ lệ. Khó, boss và Trial không đổi. Thua mà giơ khiên dưới 5% thời gian thì NPC nhắc một câu, nhiều nhất 30 phút một lần.
- **Chỉnh dần**: ngoài khoảng thắng 45–65% trong 10 trận gần nhất thì 2% mỗi trận, tối đa 8%; trong khoảng đó thì trở dần về 0.
- NPC học bằng mánh và vật dụng, không cộng máu theo cấp thích nghi hay bậc Nemesis. Riêng Kaelen, Ignis, Valkyr, Malrec mạnh thêm tới 10% khi đã bị hạ nhiều lần.
- Đấu tập, đồng đội được thuê và NPC thân thiện vẫn dùng cách tính cũ bên dưới. `MC1_PVP_POWER=false` đưa mọi NPC về cách cũ.

### 3.1b Cách tính cũ: Độ khó theo Thế giới + Dynamic Elo
| Độ khó thế giới | Tỉ lệ thắng mục tiêu của Player | Biên độ Dynamic Elo | Cơ chế chống "vô đối" ở Hard/Hardcore |
|---|---:|---:|---|
| `Easy` | **70%** | `±16%` | Scale chỉ số NPC dịu xuống khi người chơi mới chết nhiều |
| `Normal` | **58%** | `±16%` | Cân bằng chuẩn Vanilla+ |
| `Hard` | **45%** | `±16%` | Nếu người chơi thắng `>= 85%` qua `>= 5` trận → cử **Syndicate Hunter Pair** (2 NPC phối hợp) |
| `Hardcore` | **35%** | `±16%` | Tương tự Hard nhưng sàn sức mạnh cao hơn + tốc độ thích nghi nhanh hơn |

### 3.2 Vòng lặp Keep-or-Mutate (Chạy 100% Offline + Nâng cao Online)
Sau mỗi trận (`MATCH_REPORT`), `combat_harness.process_match_report()` chạy ngay lập tức (không cần LLM):
1. **Tính Fitness trận đấu** dựa trên sát thương gây ra, thời gian trụ, lượng máu cấu được từ người chơi.
2. **Keep-or-Mutate**: Nếu bộ `policy` mới tệ hơn bộ trước → rollback về `prev_policy_json`; nếu tốt hơn → giữ và tăng `adaptation_level`.
3. **Mở khóa vũ khí & đồ khắc chế tự động từ `dmgByType` và hành vi người chơi**:
   - Player xây cột cao (`heightDiff >= 1.8m`) → mở `anti_pillar_bow`, `use_ender_pearl`, `use_wind_charge`.
   - Player thả diều tầm xa (`avgDist >= 8.0m`) → mở `use_spear_charge` (`Diamond/Iron Spear Lunge`) & `use_cobweb_trap`.
   - Player mặc giáp dày đánh cận chiến bền → mở `use_mace_smash` (`Breach II / Density I`) + `Wind Charge`.
   - Player dùng lửa (`usedFire`) → trang bị `minecraft:water_bucket` dập lửa & Water MLG.
   - Player ném thuốc độc/Wither (`magic_dmg >= 6.0`) → trang bị `minecraft:milk_bucket` (`use_milk_cleanse`).
   - Player thả đàn sói (`wolf_dmg >= 6.0`) → nâng kiếm thêm `Sweeping Edge II` (`anti_swarm_kit`) + `Cobweb`.
   - Player đánh bằng nổ Bed/Crystal/TNT (`explosion_dmg >= 8.0`) → mở `use_crossbow_burst` + `bait_and_retreat`.
4. **Chia sẻ tình báo toàn phe (`faction_intel`)**: Bài học thành công được lưu theo `(faction, player)` để các NPC cùng phe ở lần gặp sau thừa hưởng ngay một phần kinh nghiệm.
5. **Suy luận nền bất đồng bộ**: Trận đấu được đẩy vào `reflection_queue`; khi GPU/9Router rảnh (mỗi `30s`), `reasoning_combo` phân tích sâu tạo `custom_taunt` sắc sảo và tinh chỉnh chiến thuật.

---

## 4. Hệ Thống Phòng Thủ Chống Cheese 3 Tầng

| Kịch bản Cheese của Người chơi | Tầng xử lý | Phản ứng thực tế trong code |
|---|---|---|
| Đặt Thuyền / Minecart nhốt Boss | **Tầng 1 (20 TPS)** | `bot.isPassenger()` (bỏ qua thú cưỡi `mc1_mount`) → lập tức `stopRiding()`, nhảy thoát và phá phương tiện bẫy nếu bị nhốt lại |
| Nhốt hộp Cobble / Tuyết bột / Kẹt trần gây ngạt (`inWall` / `freeze`) | **Tầng 1 (20 TPS)** | Chỉ đào block **tự nhiên** nằm ngay trong ô chân/ô đầu của NPC, đào theo thời gian như người chơi, không phá tức thì. Whitelist (`dirt`, `stone`, `deepslate`, `ice`, `packed_ice`, `blue_ice`, `frosted_ice`, `clay`, `andesite`, `diorite`, `granite`, `tuff`, `calcite`, `dripstone`, `sandstone`, `mud`, `sand`, `gravel`, `powder_snow`, `cobweb`, lá cây... — KHÔNG phá `cobblestone` cũ hay công trình người chơi, KHÔNG phá trong vùng Chuông D6). Khối do người chơi đặt trong trận được xử lý riêng ở HP.2 |
| Chết đuối / kẹt dưới băng hoặc trần đá (HP.1) | **Tầng 1 (20 TPS)** | Dùng `NpcWaterHelper.setSwimUp` với Carpet `Action.continuous()` (giữ phím nhảy nổi lên thật trong nước). Hơi `<= 40%` ưu tiên ngoi lên tới `80%`; `<= 40%` bị chặn trần tự BFS 400 ô (bán kính 16) tìm túi khí và đào khối tự nhiên theo tốc độ vanilla dưới nước (trừ vùng Chuông D6); `<= 10%` blink khẩn cấp lên ô thở được, không có chỗ thì đào tiếp. NPC có `water_breathing` (Thalassa) bỏ qua giới hạn hơi. A* (ngân sách `1200` node, trọng số `1.05`, phạt bơi mặt nước `4.5`/ô) phạt nặng ô nước ngập đầu theo độ sâu (giới hạn `<= 8s` ngập) và bỏ qua mục tiêu lặn sâu nếu không thở nước được. `tickUniversalWaterGuard` và cứu đuối `onAllowDeath` bao gồm cả `Bram` khi đang đứng chờ |
| Đánh lén bằng Sói nuôi / Iron Golem / Giường Nether / Crystal / TNT | **Tầng 1 (20 TPS)** | Quy trách nhiệm `TamableAnimal.getOwner()` (Sói) về chủ nhân; vụ nổ không rõ nguồn có 1 player trong `10m` → quy cho player đó; quét và đánh trả chủ động cả `Wolf` & `IronGolem` |
| Hất NPC rơi xuống Void ở The End (Cần câu / Wind Charge) | **Tầng 1 (20 TPS)** | `VOID_BLINK_SAVE`: khi ở The End với `Y < 48` & `vy < -0.40` → dùng Ender Pearl / Void-Blink quay về mặt đất an toàn (`12s` cooldown) |
| Ném thuốc độc / Wither / Slowness dài | **Tầng 1 + 2** | `MILK_CLEANSE`: tự uống `Milk Bucket` xóa sạch hiệu ứng bất lợi (`20s` cooldown) |
| Bẫy khe tường 1 block không có đường ngắm (`noLosHits`) | **Tầng 3 (HP.2 Counter-Tactics)** | Bỏ hẳn logout do không đánh trúng. Sau `4s` không trúng đòn, NPC phân loại 5 tình huống (thả diều, bị bắn xa, đứng trên cao, khe hẹp, bị nhốt) và xoay vòng cách đánh mỗi `6–10s`. Khối do người chơi đặt **trong trận** (ngoài vùng Chuông D6) bị phá khi **kề NPC** và chắn hướng tới mục tiêu; khối tự nhiên có sẵn chỉ bị đào khi NPC bị vây từ 3 phía. Bị nhốt thì **đào trước, blink sau**: blink khi kẹt chỉ mở lại khi hết một lượt đào `8s` mà chưa ra được, hoặc khi không có khối nào được phép đào (obsidian, vùng Chuông). Mục tiêu trong tầm tay thì NPC vừa đào vừa đánh. Rút lui hồi máu tối đa `1` lần/trận (`2` lần cho boss/mini-boss), tối đa `5s` khi `HP < 34%` và còn đồ hồi máu — và tự kết thúc rút lui để quay lại giao tranh ngay khi `HP >= 70%` hoặc đã dùng hết đồ hồi máu. Chỉ rời đi trung tính (`DISENGAGE_NEUTRAL`) khi 60s không còn ai trong `64m` (không tính người đang AFK được bảo vệ) hoặc 3 phút cả hai bên không gây sát thương và không còn cách đánh nào để thử (gồm cả lúc mất mục tiêu). Bị đánh trong lúc rời đi thì quay lại giao tranh. Thả diều và bắn tầm xa tính `fair_duel` |
| Dụ mob/lava/rơi giết NPC lấy đồ | **Loot Guard (`onAllowDeath`)** | Chế độ `BASIC_ONLY` (chặn toàn bộ trang bị & đồ hiếm) hoặc `NONE` (0 đồ rơi) |

---

### 4.1 Đánh một chiều: nhận ra, trả lời, ghi nhớ
- **Sổ trạng thái**: mỗi `5 tick` NPC tự xếp mình vào một trạng thái (`FightStatePolicy`): đánh được, đang đuổi, không có đường, không có tầm nhìn, bị giữ, quá xa, đang bận với mob. Mọi sát thương nhận vào được ghi theo trạng thái lúc đó.
- **Hết kiên nhẫn**: bị thương mà không đánh trả được suốt `8s` (cột cao `16s`) thì NPC thôi mắc bẫy: lùi ra chỗ khuất tầm nhìn (trước cung thủ: ngoài `64 block`) và chờ. Người chơi bước ra thì đánh tiếp; `60s` không ai trúng đòn thì hòa, bị bắn tiếp ở chỗ chờ thì `8s` yên là rời đi. Mỗi đòn trúng làm NPC nhận ra sớm hơn `2s`. Vật cản mà không ai gây hại từ đó thì NPC thử `30s`.
- **Trả lời khác**: bắn tỉa ngoài `28 block` thì NPC áp sát (đuổi tới `84 block` khi vừa bị bắn); chạy tới hoặc lùi trước cung thì chạy zigzag; không có đường tới mà có cung thì bắn trả; đứng trong lava, mạng nhện, hoặc bị đánh khi đang ở dưới nước thì rời chỗ đó trước (hố thì trèo hoặc đào ra như cũ); bờ hào cao hơn mặt nước thì đặt ván tạm để leo lên (ván tự biến mất, nước trở lại).
- **Ghi nhớ** (`pvp_tricks.py`): NPC từng bị mẹo đó nhận ra sau `3s`, với cung thủ thì ngay lập tức, kể cả từ `42 block`. Cùng phe biết sau một ngày trong game, NPC khác chỉ biết khi mẹo đã dùng khoảng `3` lần. Mỗi tuần trí nhớ giảm một nửa.
- **Phán quyết**: một trận là đánh một chiều khi hơn `60%` sát thương đến từ các trạng thái không đánh trả được **và** NPC chỉ đánh được dưới `25%` thời gian. Vừa chạy vừa bắn, khiên, totem, bổ nhào bằng mace không bị tính.
- **Thưởng cho trận đánh một chiều**: lần đầu đủ, lần hai trong tuần một nửa trang bị, từ lần ba chỉ còn đồ vụn. **Đang tắt**; bật bằng `MC1_PVP_TRICK_PAYOUT=true` sau khi đã xem số liệu thật (log ghi `Trick victory over ...` cả khi tắt).

### 4.2 Người đang đi đường
- Người chơi trên thuyền, đang bơi, bay hoặc cưỡi thú chỉ bị **thách đấu**, không bị đánh trước. Trận bắt đầu khi cả hai đứng được trên đất. Không đáp lại trong `2 phút` thì NPC bỏ đi (`unanswered`); phép của đạo diễn cũng không nhắm vào họ (`warn` trả `ERR traveller`).
- Đinh ba và tên NPC bắn ra không ai nhặt được; đinh ba đang bay biến mất cùng NPC khi nó chết hoặc rời đi.
- NPC không ném đinh ba vào người ở dưới nước hoặc trên thuyền; trên cạn thì báo trước khoảng `1s`.
- Người chơi đi xa quá `32 block` thì NPC bỏ cuộc, và `20 phút` sau đó không có ai chặn đường nữa.
- Khi trận đã bắt đầu, trong `30s` sau đòn gần nhất nhảy lên thuyền không còn được miễn.

---

## 5. Bảo Vệ Người Chơi AFK, Auto-Farm & Vùng An Toàn Sanctuary Bell (v4.2)

Ngăn chặn hoàn toàn tình trạng người chơi treo máy / chạy farm tự động bị NPC PvP giết liên tục, đồng thời chặn tuyệt đối việc giả AFK giữa trận để lách combat:

| Tầng bảo vệ | Điều kiện kích hoạt | Hiệu ứng thực tế | Khóa chống Abuse |
|---|---|---|---|
| **Tầng 1 — Auto-AFK & Auto-Farm Detector** | Đứng im & không xoay góc nhìn `>= 3 phút` (`AFK`), hoặc đứng quanh quẩn bán kính `<= 4 block` (AFK pool / auto-clicker) `>= 4 phút` (`AUTO_FARM`) | Loại khỏi mục tiêu spawn NPC PvP & World Events thù địch; NPC thù địch bỏ qua | Chỉ có hiệu lực khi ngoài giao tranh (`>= 20s`); đang combat đứng im không được bảo vệ |
| **Tầng 2 — AFK-Death Guard & Post-Death Grace** | Chết do NPC mà không phản kháng (`dmg < 0.5`) & không xoay góc nhìn/chat (`NPC_VICTORY_AFK`); hoặc mọi cái chết PvP bình thường | `NPC_VICTORY_AFK`: NPC lập tức rút lui chống spawn-camp, **không tăng Nemesis/Grudge/Elo**, đóng băng spawn PvP tới khi quay lại di chuyển `> 10m` hoặc chat. Mọi cái chết PvP đều có **15 phút Post-Death Grace** | Không thể lợi dụng để thắng NPC — người chơi vẫn chết bình thường nếu cố tình đứng im |
| **Tầng 3 — Lệnh chủ động `!afk` / `!afk off`** | Người chơi gõ `!afk` (hoặc `@god afk`) trước khi rời máy/chạy farm | Đếm ngược `10s` warm-up → bật `[AFK PROTECTED]` (vẫn dùng được auto-clicker tại chỗ trong bán kính `5 block`) | Cấm bật nếu đang combat (`20s`) hoặc có NPC Hostile trong `48 block`; tự hủy ngay khi đi quá `5 block` (60s cooldown) hoặc đánh NPC |
| **Tầng 4 — Sanctuary Bell (`minecraft:bell`)** | Đặt bất kỳ chiếc **Chuông** nào trong căn cứ hoặc khu AFK Farm (có bán tại **Master Cedric — 10 Emeralds**, và được God / Cedric / Bram / Aldric chủ động khuyên dùng); kiểm tra qua `!safe` | Chặn spawn NPC PvP mới trong **`64 block`** (`BELL_SPAWN_RADIUS`, hỏi server bằng `locate poi minecraft:meeting`, kiểm cả chỗ người chơi đứng lẫn chỗ NPC sẽ xuất hiện; nếu điểm chọn ngẫu nhiên rơi vào `<= 64 block` quanh Chuông, hệ thống thử lại tối đa **4 lần** lệch về hướng xa Chuông trước khi bỏ lượt và nghỉ `5 phút`; Ascension Trial và lệnh spawn của OP không bị chặn). NPC không PvP vẫn tới: thương nhân, đồng đội được thuê, Rowan (dùng đồng hồ riêng `40 phút` không ăn vào chu kỳ `20 phút` của NPC PvP), đoàn buôn. Cấm NPC phá block trong `24 block`. Người chơi trong vùng thấy icon Luck (chỉ gửi cho client, không có hiệu ứng thật) và một dòng action bar khi vào, khi rời | Không ngăn NPC đang truy đuổi sẵn từ ngoài vào nếu người chơi cố tình kéo boss chạy vào nhà giữa trận |

---

## 6. Bảng Đe dọa (`ThreatTable` — Phase I5)
- Mỗi NPC PvP duy trì bảng đe dọa theo người chơi: cộng theo sát thương nhận, giảm **`-2%/s`** khi còn tầm nhìn (hoặc mất `<= 5s`), và giảm **`-10%/s`** khi mất tầm nhìn quá **`5s`**.
- Chỉ đổi mục tiêu khi người khác vượt **`110%`** điểm đe dọa của mục tiêu hiện tại hoặc mục tiêu hiện tại không còn hợp lệ.
- `alertSquadmates` đưa đồng đội vào `HOSTILE` và khởi tạo điểm đe dọa, **không** ép đổi mục tiêu nếu đồng đội đang đánh người chơi khác. Giữ nguyên **D5** (Bell không hủy truy đuổi).
- Đồng đội thuê không gây sát thương cho chủ (đòn quét, tên lạc), và cho người chơi khác khi `MC1_COMPANION_PVP=false`.

## 7. Cân bằng Blink & Dịch chuyển trong giao tranh (HP.3)
- Mọi dạng dịch chuyển khi đang giao tranh dùng chung một cooldown (`lastTeleportTick` + `lastTeleportMove`), tính theo chiêu vừa thực hiện và nhân với `MC1_PVP_BLINK_COOLDOWN_PERCENT` (mặc định `100`, giới hạn `50..300`):
  - `ARCANE_BLINK`: `20s`, `SHADOW_STEP`: `16s`, `EMERGENCY_BLINK`: `45s`, `VAULT`: `6s` (tối đa `3` khối), `VEXIA_SHADOW_BLINK`: `20s`, `ENDER_PEARL`: `20s`, `CHORUS_DODGE`: `18s`, `VOID_SAVE`: `60s`.
- Blink vì kẹt trong giao tranh cần cố đi không tiến được `>= 2s`, cách mục tiêu `> 4.5` khối, tầm tối đa `8` khối, đáp cách mục tiêu `>= 5` khối. Đứng yên có chủ đích (kéo cung, nạp nỏ, giơ khiên, ăn) không cộng `stuckTicks`.
- Báo trước `0.5s` (`10` tick) hạt + âm thanh ở chỗ đi, khóa ra đòn `0.75s` (`15` tick) sau khi đáp.
- Vexia dùng `/humanai shadowblink` (cùng tầng `|dy| <= 2`, `6–10` khối, thay thế hoàn toàn `spreadplayers`).
- Ngoài giao tranh dùng `MC1_NAV_BLINK_COOLDOWN_SECONDS` (mặc định `5`, giới hạn `2..30`), tối đa `12` khối, không cần báo trước hay khóa đòn. Vào trận sẽ xét lại thời điểm blink gần nhất theo bảng giao tranh.
- **Chống đuối nước toàn cục (HP.4)**: chốt `tickUniversalWaterGuard` chạy mỗi tick TRƯỚC mọi vòng xử lý riêng (kể cả thương nhân đứng yên vốn chạy mỗi `10` tick, đồng đội, Bram). NPC đang rảnh rơi xuống nước sẽ nổi lên ngay và bơi vào bờ gần nhất (đồng đội lên bờ phía chủ); `1.5` giây không tiến được, ví dụ hồ có thành cao, thì blink lên bờ (nghỉ `5` giây). NPC đang đi theo, được gọi hoặc đang đánh quái thì cứ bơi tiếp khi còn trên `40%` hơi. Thợ được thuê cũng theo luật này: đang đi hoặc đang làm thì làm tiếp, đứng không trong nước thì tự lên bờ. Bram đang có việc không bị kéo vào bờ và làm được cả dưới nước; thương nhân, đồng đội và thợ xây không bao giờ chết đuối (tự blink thoát nếu gặp `IS_DROWNING`). Không chọn điểm spawn chìm trong nước (trừ NPC biển như Thalassa).

---

## 8. Thang bậc, tha mạng và chia thưởng

- **Bậc** (`pvp_ranks`): Recruit (nhóm Dễ), Warrior (+ Vừa), Veteran (+ Khó, lực chiến từ 170), Legend (+ Boss, từ 280). Lên bậc cần 2, 3, 3 trận thắng nhóm tương ứng; thắng cùng người khác tính theo phần sát thương tự gây. Không tụt bậc. Lần đầu chạy, bậc lấy từ `match_history`. Trial và đấu tập không tính.
- **Ai xuất hiện**: rút nhóm theo tỉ lệ thắng 10 trận gần nhất, rồi mới áp dụng vùng, giờ, thời gian chờ và Nemesis bên trong nhóm. Thua 2 trận liền: 1 giờ chỉ có NPC thân thiện tới, lần sau nhóm dễ hơn một nấc. Boss chỉ gọi thách đấu từ xa (`accept` trong 1 phút). Crimson Hunt, tổ đội và phục kích dùng cùng luật, không có boss.
- **Gặp được nhau (`src/arrival_desk.py`)**: NPC PvP xuất hiện cách `45–80` khối rồi **tự đi tới** người chơi (`humanai quarry`). Người đang đi bộ thì NPC xuất hiện ở phía trước. Người đang lướt Elytra hoặc phi ngựa nhanh hơn `9` khối/giây thì chưa ai tới, và không mất lượt. Hai bên lạc nhau (cách `110` khối trong `15s`, hoặc `2` phút chưa gặp) thì NPC về và `1` phút sau có người khác, tối đa `4` lần liền. Boss gọi thách đấu mà không ai trả lời thì chỉ mất `5` phút. `!npc pvp` cho biết còn bao lâu và điều gì đang ngăn họ tới.
- **Mười bước**: NPC chào xong thì đứng lại. Ở trong vòng `10` khối quá hai lần độ kiên nhẫn của NPC (khoảng `10–45s`), hoặc tới sát hơn, thì NPC đánh. Bước ra xa hơn thì NPC không đuổi, và bỏ đi sau `2` phút. Người đang được bảo vệ (AFK, vừa chết, được yên một giờ, gần Bell) không bị đánh trước.
- **Tha mạng**: xem bảng `mercy` trong tài liệu giao thức. Món đồ chuộc nằm trong `kv_state` (`pvp_ransom:<người chơi>`); thẻ `mc1_ransom_<mã>` trên người chơi được lưu cùng túi đồ, nên sau khi server bị kill vẫn biết món đồ đang ở đâu.
- **Phần thưởng**: sát thương của mình + một nửa của đồng minh thuê: từ 35% đủ, 10–35% một nửa, dưới 10% một ít. Đồng minh ra đòn cuối cũng tính.
