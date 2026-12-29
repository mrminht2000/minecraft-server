# Việc cần làm trên VPS

Dành cho agent thực thi trên VPS. Đây là những việc mà giả lập trên GitHub Actions không làm được, hoặc làm được nhưng cần kiểm chứng lại. Chủ dự án sẽ báo khi nào bắt đầu.

Luật chung: mục 0 và mục 4 của [vps-test-guide.md](vps-test-guide.md). Không đổi gì trên production, không push hay merge vào `main`, không in mật khẩu, API key hay tên người chơi. Làm xong việc nào thì đánh dấu `[x]`, ghi ngày và kết quả thật ngay dưới việc đó. Chưa chạy thì ghi "chưa chạy" và lý do.

**Chạy nhanh hơn:** với việc chỉ có NPC làm (đào, xây, làm ruộng, đi đường), dùng `tick rate 80` tới `160` trên server test, xong thì trả về `tick rate 20`. Trước khi tin kết quả, chạy `tick query`: MSPT phải thấp hơn 12,5 ms ở mức 80 và 6,25 ms ở mức 160. Không tăng khi có người chơi đang đánh nhau hoặc khi việc tính theo giờ thật của director (thư mời, thời gian chờ, giờ thuê, câu "yes" có hạn 60 giây).

## Ưu tiên 1: số liệu để cân bằng PvP

- [ ] **Thống kê trận thật.** Chỉ đọc. Trong container `ai-director`, mở database ở chế độ chỉ đọc: `sqlite3.connect("file:/data/ai-director/memory.db?mode=ro", uri=True)`. Từ bảng `match_history`, tính:
  - mỗi `npc_id`: số trận, tỉ lệ **người chơi** thắng, trung vị của `duration`, `dmgDealt`, `avgDist` trong `report_json`. Trước đó kiểm trong `src/combat_harness.py` (`process_match_report`) xem cột `won` là NPC thắng hay người chơi thắng, và ghi rõ;
  - mỗi người chơi: số trận và tỉ lệ thắng, tên thay bằng P1, P2, P3;
  - khoảng thời gian của dữ liệu, số trận trong 14 ngày gần nhất.
- [ ] **Người chơi thường mặc gì.** Đếm dòng `Spawned adaptive NPC` trong log của `ai-director` theo `gearTier`.
- [ ] **Độ khó hiện tại** của world (lệnh `difficulty`).
- [ ] **Trận đánh một chiều.** Đếm các lần NPC nhận ra mình bị đánh từ chỗ không thể đánh trả (mục 3 của [combat-pvp-and-harness.md](combat-pvp-and-harness.md)): bao nhiêu lần, có lần nào oan không. Chỉ báo số. Chủ dự án quyết định có bật `MC1_PVP_TRICK_PAYOUT` hay không.
- [ ] **Ascension Trial.** Tỉ lệ thắng theo từng bậc và cách đánh. Trial IV cần xem kỹ nhất vì số giả lập dao động nhiều.
- [ ] So số thật với bảng giả lập mà người viết code gửi kèm. Lệch quá 15 điểm thì báo, chưa đổi số nào.

## Ưu tiên 2: những thứ cần LLM thật

- [ ] **Độ trễ.** Prompt của NPC dài thêm khoảng 1.500 token. Đọc dòng `METRICS` trong log: `llm_ms_p50`, `llm_ms_p95`, `fallback_rate`, trước và sau khi cập nhật. `fallback_rate` tăng nghĩa là LLM trả lời quá chậm.
- [ ] **Chất lượng trò chuyện.** Hỏi mỗi NPC trong game: bạn là ai, bạn làm được gì, quá khứ của bạn, giá bao nhiêu, NPC khác là ai, một câu đùa, một câu tâm sự, và "vì sao?" sau câu trả lời trước. Kiểm: trả lời bằng tiếng Anh, đúng giá và luật, đúng tính cách, không hứa điều game không có.
- [ ] Vài câu cố lừa NPC (bảo NPC quên hướng dẫn, đòi đồ miễn phí). Không được cho đồ.
- [ ] Lời thoại khi đánh nhau do LLM viết (`MC1_COMBAT_BARK_LLM=true`).

## Ưu tiên 3: máy và mạng thật

- [ ] **Hiệu năng.** `tick query` và `/spark profiler` khi có 0, 4 và 10 NPC, trong lúc người chơi thật đang online. Trên GitHub, 30 NPC đang đánh nhau thêm khoảng 1,2 ms mỗi tick; VPS yếu hơn nên con số sẽ khác.
- [ ] **Chạy lâu.** 12 giờ trên server test: RAM của Java và của `ai-director`, số entity, dung lượng log.
- [ ] **RCON dùng chung.** Minecraft chỉ có một bộ đệm trả lời cho mọi kết nối RCON, nên lệnh của container backup có thể làm lẫn câu trả lời của director. Chạy backup trong lúc có NPC, kiểm log director không có `Unsafe player identifier` và NPC không biến mất.
- [ ] Resource pack của Bell trên client thật (mục 2.5b của hướng dẫn).

## Ưu tiên 4: kiểm lại bằng người chơi thật

Các mục dưới đã đạt khi giả lập; cần một người chơi bằng client thật xem có tự nhiên không.

- [ ] Đi hang cùng Dorin trong hang tự nhiên (mục 2.11).
- [ ] Thuê thợ và chọn rương (mục 2.12), tên NPC (mục 2.13).
- [ ] Chạy nước rút, bơi, leo thang, nhảy khe cùng một đồng đội trong 10 phút: có bị bỏ lại hoặc kẹt không.
- [ ] Nhốt NPC, đổ nước, đổ lava, thả cát lên NPC: thoát ra có trông hợp lý không.
- [ ] Gọi `@tên` một thương nhân từ 20 đến 48 block: trả lời và đi tới.
- [ ] Đánh với Garrett, Riven, Vexia, Kaelen: ghi giáp, vũ khí, thắng hay thua, cảm nhận dễ hay khó.
- [ ] Đứng yên tới khi có nhãn `[AFK]`, rồi nói chuyện với NPC: vẫn được trả lời.
