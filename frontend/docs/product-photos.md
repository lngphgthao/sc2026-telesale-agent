# Ảnh sản phẩm

Ảnh nằm ở `public/products/<SKU>.webp`. `ProductImage` (`src/features/catalog/product-image.tsx`) ghép đường dẫn từ SKU; sản phẩm ngừng bán dùng ảnh của mẫu thay thế (`successor_sku`). Thiếu ảnh hoặc ảnh lỗi thì ô hiện biểu tượng theo ngành hàng, nên lưới sản phẩm không vỡ khi bộ ảnh chưa đủ.

## Quy cách

| | |
|---|---|
| Định dạng | WebP |
| Kích thước | 800 × 800 (vuông, cắt giữa) |
| Dung lượng | Dưới 80 KB mỗi ảnh |
| Nội dung | Ảnh studio trên nền xanh lam nhạt, sản phẩm chiếm khoảng 70% khung, **không logo, không chữ, không nhãn hãng** |
| Tên file | `<SKU>.webp` (ví dụ `SKU-AP-X.webp`), đúng chữ hoa/thường của danh mục. Danh sách SKU ở `BTC-cap-nhat-11-2026/catalog/products.json` |
| Ảnh theo màu | `<SKU>-<màu>.webp` (ví dụ `SKU-SN-RUN1-den.webp`) |

Hiện có 51 file WebP, mỗi SKU còn bán đều có ảnh chính, tổng khoảng 1,6 MB. **13 ảnh theo màu chưa được giao diện nào dùng**: trang chi tiết mới hiển thị các phiên bản dạng chữ, chưa đổi ảnh theo màu đã chọn.

## Thêm hoặc thay ảnh

1. Chuẩn bị ảnh gốc (PNG/JPG), cắt vuông ở giữa, thu về 800 × 800, xuất WebP chất lượng khoảng 80 và kiểm tra dưới 80 KB; nếu vượt thì hạ chất lượng từng bước 5.

   Ví dụ với ImageMagick:

   ```powershell
   magick SKU-AP-X.png -resize 800x800^ -gravity center -extent 800x800 -quality 80 SKU-AP-X.webp
   ```

2. Đặt file WebP vào `public/products/` với đúng tên.
3. Mở `/products` và `/products/<SKU>` để xem; ô nào còn biểu tượng nghĩa là tên file chưa khớp SKU.

Script chuyển ảnh hàng loạt đã được gỡ sau khi bộ ảnh hiện tại hoàn tất (nó chưa từng được commit, quy cách ở trên là toàn bộ logic của nó).

## Ảnh gốc không được commit và không vào image

Ảnh gốc PNG/JPG nặng (1–2 MB mỗi ảnh). `.gitignore` và `.dockerignore` loại `public/products/*.png|jpg|jpeg`, nên chỉ WebP được commit và đưa vào Docker image. Nếu còn ảnh gốc trong `public/products/` trên máy bạn thì chúng vẫn nằm đó nhưng không bị đẩy đi; nên cất sang nơi khác (ổ chung của nhóm) cho gọn.

## Hiển thị

- Lưới và trang chi tiết dùng `<img>` thường, không qua bộ tối ưu của Next (file đã đúng kích thước).
- 4 ảnh đầu của lưới và ảnh lớn ở trang chi tiết nạp ngay với `fetchpriority="high"` (ứng viên LCP); các ảnh còn lại `loading="lazy"`.
- Ảnh 800 px hiển thị ở khoảng 170–560 px; nếu cần giảm tải thêm trên mobile, hướng tiếp theo là sinh thêm bản 400 px và dùng `srcset`.
