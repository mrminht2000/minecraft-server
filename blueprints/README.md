# Valoria Guild Master Builder — Custom `.nbt` Blueprints

Thả bất kỳ file **Minecraft Vanilla Structure `.nbt`** nào vào thư mục này (hoặc lưu trực tiếp trong game qua `@bram save <tên>` vào `/data/mc1-blueprints/`).

## Cách thêm Blueprint mới (KHÔNG cần sửa code hay restart server)
1. **Cách 1 — Lưu trực tiếp trong game**:
   - Dùng **Guild Surveyor's Wand** chuột phải `Pos1` và `Shift + Chuột phải` `Pos2` quanh công trình bạn vừa xây.
   - Gõ `@bram save <tên>` (vd: `@bram save windmill`). File `<tên>.nbt` chuẩn Vanilla Structure sẽ tự lưu và xuất hiện ngay trong `@bram blueprints`.
2. **Cách 2 — Export từ Litematica / Minecraft Structure Block**:
   - Trong Litematica: `Load Schematics` → `Export as: Vanilla Structure (.nbt)`.
   - Chép file `.nbt` (tên chỉ gồm `a-z`, `0-9`, `_`, `-`, tối đa `96×72×96` và `<= 40000` block) vào thư mục `blueprints/` này (hoặc copy thẳng vào volume `/data/mc1-blueprints/`).
3. **Xây & xoay 4 hướng**:
   - Xem danh sách: `@bram blueprints`
   - Xem bảng vật liệu & giá thuê: `@bram cost <tên> [north|east|south|west]`
   - Xây dựng: `@bram build <tên> [north|east|south|west]` (hỗ trợ cả `0|90|180|270`, tự động xoay chính xác cầu thang, cửa, slab, gỗ!).
