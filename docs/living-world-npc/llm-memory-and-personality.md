# 02. LLM Routing, Memory, Personality & Hidden Grudge

Tài liệu này mô tả đầy đủ kiến trúc trí tuệ của NPC: **9Router Dual-Combo LLM Router**, **Prefix Caching**, **Offline Fallback Brain**, **SQLite WAL + FTS5 Memory (15 bảng)**, **Personality Engine** và **Chỉ số Hận thù Ẩn (`grudge_score`)**.

---

## 1. Kiến trúc LLM Dual-Combo & Failover ([llm_brain.py](../../ai-director/src/llm_brain.py))

Hệ thống chia tách 2 tuyến (Combo) độc lập để hội thoại real-time luôn dưới `6s` trong khi phân tích chiến thuật sâu dùng model suy luận mạnh nhất ở nền:

| Combo | Mục đích | Chuỗi ưu tiên (Failover) | Ngân sách độ trễ |
|---|---|---|---|
| **`chat_combo`** | Hội thoại in-game thời gian thực | `1. qwen4-35b-npc` (mllm-gateway local GPU, no-think) → `2. 9router combo-chat` (Claude / GPT / Gemini free & paid pools) → `3. Offline Fallback Engine` | **Cứng `<= 6s`** (trên thực tế warm cache `1.1–1.6s`) |
| **`reasoning_combo`** | Phân tích sau trận (`CombatHarness`) & Nén ký ức (`Memory Consolidation`) | `1. 9router combo-reasoning` → `2. qwen4-35B-A3B` (thinking) → `3. qwen4-35b-npc` → `4. Offline Optimizer` | Chạy nền bất đồng bộ qua `reflection_queue` (không ảnh hưởng chat) |

### Cơ chế tối ưu độ trễ & độ ổn định
1. **Shared Prefix Cache (`mllm-gateway` / PolyStrata)**:
   - Model alias `qwen4-35b-npc` mặc định tắt thinking (`enable_thinking: false`, lọc phòng vệ `<think>...</think>`), bật `strata_prefix: {"messages": 1}`.
   - `messages[0]` (System Prompt của từng NPC) được giữ cố định tuyệt đối → lượt 2+ đạt **cache hit > 99%** (`TTFT 30–250ms`, tổng `~1.1–1.6s`).
   - API key riêng `mc1-npc-director` gắn `priority = low` (`max 1` request GPU đồng thời, `60 RPM`) nên **không bao giờ tranh tài nguyên GPU với phiên chat cá nhân** trên gateway.
2. **Multi-Key Round-Robin**: Mọi biến `*_API_KEY` hỗ trợ nhiều key cách nhau bằng dấu phẩy (`key1,key2,key3`), xoay vòng tự động và đặt cooldown theo header `Retry-After` khi gặp `HTTP 429`.
3. **Independent Circuit Breaker**: Mỗi provider có bộ đếm lỗi độc lập; khi lỗi liên tiếp vượt ngưỡng → mở mạch (bỏ qua tạm thời trong `open_sec`) và tự thử hồi phục half-open sau khi hết cooldown.
4. **Hỗ trợ song song 2 chuẩn API**: OpenAI-compatible (`/v1/chat/completions`) và Anthropic native (`/v1/messages`).
5. **Soạn sẵn Lời thoại Giao tranh Cô lập (`draft_combat_barks`, HT.4)**: Khi nhận `COMBAT_SNAPSHOT` (lúc bắt đầu trận và mỗi `60s`), `ai-director` gọi riêng tuyến chat để soạn sẵn tối đa `16` câu (tối đa `4` lần/trận, cách nhau `>=90s`, dùng chung theo squad). Toàn server chỉ chạy `1` lần soạn cùng lúc, tự hủy nhường model ngay khi có chat người chơi thật, timeout `8s`, `max_tokens=400`, **không retry và không ghi vào circuit breaker** (chỉ giữ cooldown key khi HTTP `429`). Dữ liệu đầu vào **chỉ** lấy telemetry server (`CombatTelemetry`, `player_dossiers`, `npc_tactics.lesson_note`, điểm yếu Nemesis) — **cấm** đưa nguyên văn chat hoặc ký ức rút từ chat. Từng câu qua bộ lọc `validate_bark_batch` (`<=80` ký tự, 1 dòng, không chữ số/chỉ số/`%`/tên người chơi khác/từ cấm trong `messages.yaml`); dùng 1 lần rồi bỏ, hết trận xóa sạch. `METRICS` ghi thêm `bark_llm`, `bark_static`, `bark_llm_dropped`.

---

## 2. Hợp đồng JSON Structured Output & Guardrails

Mọi lượt gọi LLM cho NPC đều ép trả về JSON theo `NPC_RESPONSE_JSON_SCHEMA`:

```json
{
  "speech": "Well met, traveler! Bring me 16 wheat and I shall reward you well.",
  "emotion": "friendly",
  "action": {
    "tool": "offer_quest",
    "args": {}
  },
  "reputation_delta": 1,
  "memory_note": "Player greeted politely and asked for farm work.",
  "memory_tags": ["greeting", "quest"],
  "pin_memory": false
}
```

### Danh sách `action.tool` được Server Whitelist ([guardrails.py](../../ai-director/src/guardrails.py))
LLM **không bao giờ** có quyền gõ lệnh Minecraft trực tiếp. Mọi hành động đều qua kiểm duyệt cứng ở `world_director.py`:

| Tool | Ai được gọi | Kiểm duyệt server-side |
|---|---|---|
| `none` | Mọi NPC | Chỉ nói chuyện & diễn hoạt `emote` |
| `trade` | 11 Thương nhân/Sứ giả | Xác thực `trade_id` có trong YAML, kiểm tra đủ `min_rep`, trừ vật phẩm mua bằng `/clear` trước khi `/give` |
| `pay_toll` | Bandit (`is_bandit: true`) | Kiểm tra & trừ thật Emerald/Gold từ túi người chơi trước khi cho `stand_down` |
| `escalate_combat` | Roaming PvP | Chuyển sang `HOSTILE` và phát động giao tranh |
| `stand_down` | Bandit | **Cấm LLM tự đầu hàng do Prompt Injection!** Chỉ chấp nhận khi có `pay_toll` thật hoặc điều kiện code `intimidation/grudge/trust` hợp lệ |
| `hire_companion` | `Captain Thorne` | Kiểm tra giới hạn `1/player`, `2/server`, trừ thật `8–12 Emeralds`, triệu hồi `sera`/`finn`/`elara`/`garrick` |
| `offer_quest` / `claim_bounty` | `Cedric`, `Freya`, `Orin` | Xác thực tiến độ thật trong SQLite trước khi phát thưởng |
| `cleanse_curse` | `Eldrin` | Trừ thật `8 Emeralds`, kiểm tra vật phẩm đang cầm có `binding_curse`/`vanishing_curse` |
| `start_ascension_trial` | `Archon Valen`, `Orin` (God: nhận bằng lời, không qua LLM) | Kiểm tra bậc, Trial đang chạy và **địa điểm**; người được hỏi tự nói lý do từ chối |
| `guide_trail` / `locate_hint` | `Seraph Aetherion` (God) | Sửa chuẩn regex `[x, y, z]` MC 26.4.1; phóng dải **Guidance of Grace** vàng rực 20 TPS kéo dài `14s` bám theo player + la bàn Action Bar (`locate_hint` CD `5m`) |
| `astral_recall` | `Seraph Aetherion` (God) | Teleport về Giường/Respawn Anchor/Spawn sau `3s` channeling (CD `45m`, tối đa `2/ngày`, phí `4E` hoặc `8G`, cấm dùng khi đang combat `15s`, phạt **Astral Exhaustion**: Hunger II `25s`, Weakness `20s`, Nausea `6s`) |
| `astral_tether` | `Seraph Aetherion` (God) | Teleport tới người chơi thật khác (cần người kia gõ `accept` trong `30s`, cấm combat `15s` cả 2 bên, chặn nhảy xuyên End, CD `60m`, tối đa `2/ngày`, phí `2 Pearl + 8E/12G`, phạt Slowness/Weakness/Hunger + `3 tim` sát thương phép không gây chết) |
| `divine_offering` | `Seraph Aetherion` (God) | Cống nạp thật (D9, bộ đếm giảm dần dùng chung mỗi ngày UTC): `tribute` 4G/4E → `+8/+4/+2/+1` Favor + Luck 5m; `haste` 8G/16 Lapis → `Haste II 4m` & `+4/+2/+1/+1` Favor; `explore` → `Night Vision + Water Breathing 5m` & `+4/+2/+1/+1` Favor; `mend` 6 Amethyst/8G → `+35%` độ bền đồ đang cầm & `+4/+2/+1/+1` Favor; `absolution` 12E+1 Gapple → `+20 Rep`, nâng Favor tối đa tới `15` (đã `>= 15` thì `+0`), `-25` toàn bộ Grudge |
| `celestial_decree` | `Seraph Aetherion` (God) | Giao Sắc lệnh Thiên Giới tự nguyện (`+15 Divine Favor`, `2x Golden Apple`, `8 Emeralds`, XP) |
| `heal_and_feed` / `buff_minor` / `grant_blessing` / `clear_hostile_nearby` / `set_weather_clear` / `set_time_day` | `Seraph Aetherion` (God) | Kiểm tra `Divine Favor >= -20` (Forsaken bị từ chối tới khi chuộc tội); `Favor >= 40` giảm `25%` cooldown; whitelist & cooldown cứng (`20m–60m`). Riêng `set_weather_clear` / `set_time_day` (D8): `1 lượt/người/ngày` dùng chung, trần server `4 lượt/ngày/loại`, CD `30m`, hỏi ý `20s` người chơi `ACTIVE` khác ở Overworld (hủy khi `>= ceil(N/3)` phản đối) |
| `come_here` / `follow` / `guard` | Companion & NPC thân thiện | Gọi `/humanai walkto` hoặc chuyển stance companion |
| `list_blueprints` / `give_wand` / `set_marker` / `estimate_cost` / `start_flatten` / `start_blueprint` / `start_move` / `save_blueprint` / `delete_blueprint` / `start_bridge` / `pause_job` / `resume_job` / `cancel_job` / `check_status` / `dismiss_builder` | `Bram` (Guild Master Builder) | Hỗ trợ giao tiếp tự nhiên Anh/Việt qua LLM + Offline Fallback (nhìn thẳng vào Bram hoặc tag `@bram`); server kiểm tra vật liệu thật trong túi/rương, tính phí Emerald có chiết khấu Cedric (`-10%`→`-30%`), chống xóa mẫu built-in, kiểm tra giới hạn khối & vùng đặt |

### Chống Farm Thân mật qua Chat
- Trong `world_director.py`, `trust_delta` cộng thêm từ hội thoại thuần bị khóa trần **tối đa `+3` mỗi `10 phút` cho mỗi cặp `(npc_id, player)`**.
- Muốn đạt mốc thân mật cao hoặc mở hàng `Mythic` (`Rep >= 40`), người chơi bắt buộc tương tác thật qua **giao dịch, hoàn thành quest, giải cứu thương nhân hoặc chiến đấu sòng phẳng**.

---

## 3. Offline Fallback Brain (100% Chơi tốt khi mất LLM)

Cài đặt tại [fallback_engine.py](../../ai-director/src/fallback_engine.py) (phủ **100% cả 36 NPC**):
- Phân tích ý định song ngữ **Tiếng Anh + Tiếng Việt** (chào hỏi, mua bán, hỏi giá, thuê đồng minh, trả phí mãi lộ, gọi đi theo, hỏi giờ/tọa độ người chơi khác, khiêu khích, mở Trial, và hỏi đáp/tư vấn blueprint, báo giá vật liệu, hướng dẫn dùng gậy đo đạc, xây/xoay/lưu/di chuyển công trình cùng Thợ xây `Bram`).
- **Hiểu biết chung ([lore.yaml](../../ai-director/personas/lore.yaml), [lore.py](../../ai-director/src/lore.py))**: mỗi NPC có công việc, quá khứ, giọng nói và điều xảy ra khi bị đánh bại; phần `realm` là luật chung (Bell, chết, đồ rơi, tiền thưởng, danh vọng, thuê, đấu tập, `!spawntoggle`...). Có LLM thì toàn bộ khối này nằm ở **đầu system prompt** (phần chung đứng trước để server mô hình dùng lại cache), không LLM thì chính các câu đó được nói ra. Số liệu lấy từ cấu hình thật, không viết lại trong file. Lệnh, báo giá và từ chối luôn được ưu tiên hơn câu trả lời từ lore.
  - `topics`: điều một thương nhân hoặc Thần giải thích về nghề của mình (từ khóa Anh/Việt -> câu trả lời); `wares`: mỗi món hàng dùng để làm gì (khóa = trade id); `of` ở `realm`: chỉ loại NPC này trả lời; `subjects`: từ khóa cho chủ đề mà nhiều NPC cùng trả lời, mỗi người theo cách riêng (khóa cùng tên trong `npcs`); `voices.*`: `heard` đáp một câu kể chuyện, `unclear` khi không hiểu câu hỏi, `knows`/`rumor` mở đầu khi kể về phe mình hoặc phe kia, `moves` trước khi nói cách sống sót. Thêm chủ đề mới chỉ cần sửa file này.
- **Chỉ lệnh rõ ràng mới tốn tiền, kể cả khi LLM chọn sai tool** (`orders_ware`, `orders_cleansing`, `unless_ordered`, `_unasked_errand`, `_as_he_meant`): câu hỏi, mong muốn, số lượng lạ hoặc lời kể chỉ nhận báo giá, sau đó một câu "yes" mới mua. Nhiệm vụ và Trial cũng vậy. Lời chê không nhắm vào NPC (`my house is ugly`) không làm mất danh vọng.
- **Bộ câu thoại QA** ([qa_guild_corpus.txt](../../ai-director/tests/qa_guild_corpus.txt), `tests/test_qa_guild_talk.py`): hơn 1.600 câu Anh/Việt chạy qua đường chat thật; mỗi dòng ghi kết quả phải có. Thêm câu mới bằng một dòng `câu = nhãn`.
- **Giới thiệu mình và người khác**: trong lore.yaml, `job` là câu trả lời ngắn, `how` là cách dùng chi tiết, `moves` (outlaw) là cách sống sót trước chiêu mạnh; chính NPC đó nói ra hoặc NPC khác kể lại theo giọng của mình (`knows`/`rumor`). Nhờ nhầm người ("đào hầm" nói với Mira) thì NPC chỉ tới đúng thợ (`wished_trade`).
- **Nhắc và nhớ hộ ([reminders.py](../../ai-director/src/reminders.py), không cần LLM)**: "remember that ...", "nhớ giúp tôi ...", "remind me to ... in 10 minutes", "nhắc tôi ... khi tôi quay lại", "what did I ask you to remember?", "forget it", "forget note 1", "forget everything" với bất kỳ NPC nào đang nghe. Lưu theo từng người chơi trong `kv_state` (`reminders:<player>`), tối đa 5 mỗi NPC và 20 mỗi người, 80 ký tự, hẹn giờ tối đa một ngày, giữ qua khởi động lại. Câu này được xét trước mọi lệnh nên không bao giờ thành lệnh; model chỉ thấy nó như dữ liệu, câu giống chỉ thị thì không đưa vào prompt. Chỉ người nhờ nghe được.
- **Tiền, đánh nhau và nghỉ việc cần lời rõ ràng**: phí đường chỉ trả khi cả câu là lời trả (`offers_toll`; với model là `may_pay_toll`), thách đấu tương tự (`accepts_duel`); câu hỏi không bao giờ bắt đầu trận đấu dù model gọi tool nào. Bram hỏi lại trước khi nghỉ hẳn, trừ khi nghe đúng chữ như "dismiss". Khi giá vừa được báo, "how much then?" nhắc lại giá và "no, east" sửa đơn.
- **Lời tự nói (`_tick_idle_words`, không LLM)**: khi chủ quay lại sau ít nhất 5 phút, một thợ gần đó nói một câu: đang thiếu gì hoặc vì sao dừng, nếu không thì đã làm được bao nhiêu từ lần trước, nếu không có gì mới thì chào. Đồng đội nói một câu sau khi hạ cướp hoặc lúc chạng vạng (`remarks` trong lore.yaml). Mỗi NPC cách nhau ít nhất 5 phút, trong 16 block, im lặng khi chủ đang đánh, AFK, đang trò chuyện hoặc bật `!quiet`. Vị trí lấy từ snapshot có sẵn, chỉ hỏi server khi sắp nói.
- Chữ viết tắt (`ko`, `dc`, `bn`, `nhiu`...) được viết đủ trước khi phân tích (`spell_out`). Câu nói với người chơi khác (`Steve ơi ...`) không còn bị NPC đang ở trước mặt trả lời.
- Dùng đúng văn phong Fantasy theo từng `npc_id` và `PersonalityProfile`, kết hợp dữ liệu thời gian thực (giờ trong game, danh vọng, danh sách hàng bán hôm nay, nhiệm vụ đang mở).
- Khi `chat_combo` vượt `6s` hoặc mọi provider đều down, chuyển mượt sang Offline Brain — người chơi **không bao giờ bị kẹt hội thoại hoặc mất chức năng**.
- **AI chậm không phải AI chết**: slot đầu có `3.4s`. Chậm 3 lần liền thì nghỉ `20s`; chỉ lỗi thật (từ chối kết nối, 5xx) mới nghỉ `MLLM_CIRCUIT_OPEN_SEC`. AI trả lời tiếng Việt thì được hỏi lại một lần bằng tiếng Anh, vẫn sai mới dùng câu soạn sẵn. `!llm` cho biết bao nhiêu % câu trả lời là của AI và thời gian trả lời.
- **Trí nhớ hội thoại**: mọi câu NPC nói với chủ đều được ghi (rương, vật liệu, báo giá, danh sách hiện bên dưới, báo cáo thợ tự nói), trừ lời tự nói. Câu NPC lặp lại chỉ đưa cho AI một lần; lượt cũ hơn 15 phút được ghi rõ là bao lâu trước.
- **Không AI vẫn theo được câu chuyện**: "why?", "how much?", "ở đâu?" được hiểu theo câu hỏi trước. Câu giới thiệu hàng chỉ nói khi người chơi hỏi hàng; không hiểu thì NPC nói thẳng là không hiểu, không câu nào lặp lại trong cùng cuộc nói chuyện.
- **Phiên trò chuyện (Phase I1)**: Sau khi gọi `@tên` hoặc nhìn vào NPC một lần, trong **`45s`** và bán kính **`8 block`** (thương nhân hoặc NPC thân thiện được gọi `@tên` từ xa: tới **`48 block`** trong lúc họ đang đi tới) người chơi nói tiếp không cần tag hay nhìn lại. Gọi `@tên` thương nhân hoặc NPC thân thiện trong `48 block` thì họ trả lời và đi tới; cư dân, người đang bị cướp vây và người đang giao dịch trả lời tại chỗ. Khách tới theo thư tự đi tới người gửi. Phiên kết thúc khi đi xa, hết giờ, nói lời chào tạm biệt, hoặc gọi NPC khác. Nếu có người chơi thật khác trong **`12 block`**, hệ thống tạm quay về luật cũ (`@tên` hoặc nhìn trực tiếp) để không chen ngang.
- **God phục vụ đa người chơi (Phase I6)**: God hiện thân vật lý bên cạnh người gọi đầu tiên. Nếu người chơi khác gọi `@god` trong vòng **`60s`** kể từ lần cuối hiện thân phục vụ người trước, họ nhận lời đáp riêng dạng âm vang (đủ mọi quyền năng, giá và cooldown tương đương) mà **không kéo hay giải tán thân hình God** đang ở cạnh người đầu.
- **Đa dạng câu thoại cố định & Tán gẫu ngữ cảnh (Phase I7)**: `encounter_line`, `death_line` (24 NPC `roaming_npcs.yaml`), `arrival_line`, `departure_line` (11 vai trò `special_roles.yaml`) nhận cả chuỗi đơn lẫn danh sách `>= 3` biến thể, chọn qua `_pick_variant` để không lặp lại câu liền trước (không gọi LLM). `_maybe_ambient_npc_banter` đọc 12 mẫu từ [ambient_banter.yaml](../../ai-director/personas/ambient_banter.yaml) (`any`/`day`/`night`/`event`, đã bỏ mẫu trời mưa không có truy vấn thời tiết thật); mẫu `event` chỉ được dùng khi `world_events` có sự kiện thật trong vòng `30 phút` gần đây.
- **So từ khóa theo từ nguyên vẹn (`_has_any`)**: dấu người chơi gõ được giữ nghĩa, nên "không" không bị hiểu là "kho", "giờ" không phải "gió". Gõ không dấu vẫn hiểu.
- **Đối thoại danh vọng Guild thấp (`is_guild_traitor`)**: Một hàm chung `is_guild_traitor(rep)` (`rep <= -20`) dùng cho chốt chat `_talk_to_role_npc`, tag `mc1_traitor`, và não offline `_role_fallback` (luôn kiểm danh vọng `valoria_guild`, kể cả với Vesper). Người chơi ở mức `<= -20` vẫn được nói chuyện với LLM/offline kèm khối `LOW-REP TOOL OVERRIDE` do code sinh (thay thế hoàn toàn danh sách tool persona: chỉ `none`, `offer_quest`, `complete_quest`, riêng Orin thêm `start_ascension_trial`, cấm bịa đồ/số lượng, đồng thời chèn tiến độ nhiệm vụ đang làm); code chặn cứng mọi tool ngoài danh sách (kể cả đường từ khóa và `auto_vip` ở `trust >= 50`), khi chặn sẽ thay lời thoại bằng câu `low_rep_*` qua `_pick_variant` và xóa sạch `memory_note`/`memory_tags`. Không đưa danh sách hàng/Mythic/Special Deal vào prompt; trò chuyện thuần không đổi danh vọng Guild (trust riêng với từng NPC vẫn đổi như cũ). Ba mức thái độ theo `PersonalityProfile`: `-10..-19` dè chừng (emote `stepback`, không chặn quyền lợi), `-20..-49` khinh (emote `offended`), `<= -50` căm ghét (emote `threat`, không tấn công vì danh vọng thấp). Lý do tội chỉ truy vấn từ `world_events` qua `get_events_for_actor` với `event_type` thuộc `{guild_assault, ally_attacked, innocent_slain}` và `actor` khớp chính xác (không so từ khóa, không so chuỗi con, bỏ ký ức tự do); dịu hơn nếu đang làm hoặc vừa trả nhiệm vụ trong ngày; không đếm hỏi dồn khi đang giữ nhiệm vụ của NPC đó; lỗi nhận/trả nhiệm vụ có đủ biến thể EN/VI qua `_pick_variant` và thông báo hệ thống đúng ngôn ngữ. Ở chế độ offline, `_has_any` giữ nguyên cho toàn bộ não offline (giữ khớp số nhiều/biến thể), riêng hai nhánh xin nhiệm vụ trong `_role_fallback` dùng `_has_word` (so nguyên từ trên chuỗi bỏ dấu, cho phép `s` số nhiều để `"any quests?"`/`"errands?"` vẫn khớp nhưng `"question"`/`"request"` không khớp `"quest"`), hỗ trợ đầy đủ cụm xin việc EN/VI có/không dấu, và cả **11 thương nhân** có đủ 3 câu `scorned` + 3 câu `hated` EN/VI (`special_roles.yaml`); Orin & Lyra cũng có `offer_quest`/`complete_quest` trong persona thường. Phía Java `onUseEntity` trả 4 câu EN / 4 câu VI ngẫu nhiên không lặp theo `clientInformation().language()`.

---

## 4. Schema Cơ sở dữ liệu SQLite WAL + FTS5 ([memory_store.py](../../ai-director/src/memory_store.py))

Dữ liệu lưu tại `/app/data/npc_memory.db` (bật `PRAGMA journal_mode=WAL; synchronous=NORMAL;`), tổng **15 bảng**:

| Bảng | Mục đích | Khóa chính / Chỉ mục nổi bật |
|---|---|---|
| `conversations` | Lịch sử đối thoại theo từng cặp NPC–Player | `idx_conv_npc_player(npc_id, player, id DESC)` |
| `memories` | Ký ức dài hạn có `importance`, `category`, `tags`, `pinned`, `search_text` chuẩn hóa bỏ dấu | `idx_mem_npc(npc_id, id DESC)` |
| `memories_fts` | Bảng ảo **FTS5 (`unicode61`)** truy xuất ngữ nghĩa nhanh không cần vector embedding server | Virtual table liên kết `memories` |
| `npc_relationships` | Quan hệ từng NPC–Player: `interactions`, `mood`, `impression_summary`, **`trust_score`**, `known_facts_json`, **`grudge_score`**, **`grudge_reasons_json`** | `PRIMARY KEY (npc_id, player)` |
| `reputation` | Danh vọng 4 phe (`valoria`, `merchant_guild`, `wild_rangers`, `shadow_syndicate`) | `PRIMARY KEY (player, faction)` |
| `world_events` | Nhật ký sử thi thế giới (dùng cho Aldric kể chuyện & gossip giữa các NPC) | `idx_events_time(id DESC)` |
| `bounties` | Danh sách chiến tích hạ bandit chờ nhận thưởng ở `Orin` | `id AUTOINCREMENT` |
| `active_quests` | Nhiệm vụ động (`deliver_item`, `slay_bandit`...) của từng người chơi, hỗ trợ `expires_at`, hoàn thành/bỏ nguyên tử (`status = 'active'`) & sổ nhiệm vụ Aldric (HT.6) | `idx_quests_player_status(player, status)` |
| `npc_tactics` | Bộ `policy_json`, `prev_policy_json`, `adaptation_level`, `wins/losses`, `best_fitness`, `custom_taunt` | `PRIMARY KEY (npc_id, player)` |
| `match_history` | Toàn bộ lịch sử `MATCH_REPORT` + `policy_json` từng trận | `idx_match_hist_npc_player` |
| `match_draws` | Các trận không ai thắng (`MATCH_DRAW`), giữ 500 trận gần nhất | `id AUTOINCREMENT` |
| `pvp_tricks` | Mỗi lần người chơi dùng một mẹo đánh một chiều: ai, mẹo gì, với NPC và phe nào, có thắng không | `idx_pvp_tricks_player(player, used_at)` |
| `faction_intel` | Chia sẻ chiến thuật khắc chế & bài học chung cho cả phe đối với một người chơi | `PRIMARY KEY (faction, player)` |
| `nemesis_records` | Hồ sơ Nemesis (`rank`, `kills_on_player`, `title_suffix`, **`weakness`**, `active`) | `PRIMARY KEY (npc_id, player)` |
| `ascension_records` | Tiến trình vượt ải Ascension Trial Tier I–V của người chơi | `PRIMARY KEY (player)` |
| `player_dossiers` | Hồ sơ phong cách chơi tổng hợp (`summary`, `playstyle_tags_json`) | `PRIMARY KEY (player)` |
| `reflection_queue` + `cooldowns` + `kv_state` | Hàng đợi suy luận nền (`combat`/`consolidate`), cooldown phước lành/drop, trạng thái bền vững | `key PRIMARY KEY` |

---

## 5. Personality Engine & Chỉ số Hận thù Ẩn ([personality.py](../../ai-director/src/personality.py))

Mỗi NPC trong số 30 nhân vật sở hữu 1 `PersonalityProfile`:
```python
@dataclass(frozen=True)
class PersonalityProfile:
    npc_id: str
    archetype: str          # vd: "Chivalric Honor-Bound Oathbreaker"
    temperament: str        # vd: "noble", "volatile", "greedy", "stoic"
    warmth: float           # 0.0..1.0 - độ thân thiện mặc định
    trust_gain_mult: float  # Hệ số tăng thân mật
    grudge_mult: float      # Hệ số nhạy cảm với hận thù (0.75x..2.1x)
    rep_influence: float    # Mức độ quan tâm tới danh vọng người chơi
    greed: float            # 0.0..1.0 - phản ứng với tiền/mãi lộ
    volatility: float       # Độ dễ nổi nóng
    courage: float          # Độ gan lỳ
    primary_faction: str    # valoria | wild_rangers | shadow_syndicate
    likes: tuple[str, ...]
    dislikes: tuple[str, ...]
    speech_quirk: str
```

### Công thức dịch chuyển Hận thù Ẩn (`compute_grudge_shift`)
`grudge_score` nằm trong `[0..100]`, kết hợp **tính cách** và **trạng thái hiện tại (Hysteresis)**:

| Sự kiện | Nhân vật Trọng Danh Dự (`Kaelen`, `Ignis`, `Vanguard`, `greed <= 0.2`) | Nhân vật Tham Tiền (`Garrett`, `Corvus`, `Malakor`, `greed >= 0.7`) |
|---|---|---|
| **Bị người chơi thắng sòng phẳng (`fair_duel`)** | **Giảm hận thù** (`-8`) & **tăng kính trọng (`+trust`)** | Tăng nhẹ hận thù theo `grudge_mult` |
| **Bị người chơi cheese / bẫy / nổ lén (`cheese`)** | **Hận thù tăng bùng nổ** (`+28..+35 × grudge_mult`) | Tăng mạnh hận thù (`+22..+28`) |
| **Người chơi trả phí mãi lộ (`pay_toll`)** | Ít tác dụng | **Giảm mạnh hận thù** (`-15..-22`) & dễ bỏ qua |
| **Hiệu ứng Trễ Cảm Xúc (Hysteresis)** | Khi đang **Huyết thù (`grudge >= 75`)**: tốc độ giảm hận thù bị nén còn **`0.35x`** (rất khó nguôi) | Khi đang **Thân thiện (`trust >= 15, grudge <= 15`)**: tốc độ tăng hận thù bị nén còn **`0.35x–0.55x`** |

### Tác động thực tế của `grudge_score` trong game
- **`grudge >= 75` (Blood Feud)**: Tần suất spawn săn người chơi rút ngắn (`0.65x`, sàn an toàn `8 phút`), xuất hiện ngay trong stance **`HOSTILE`**, gọi thẳng đích danh lý do thù hận gần nhất (`grudge_reasons[-1]`) trong câu thoại mở màn.
- **`grudge <= 10` & `trust >= 15` (Friendly Rapport)**: Tần suất bị cướp quấy nhiễu giãn dài (`1.45x`), dễ thương lượng/bỏ qua khi gặp mặt.
