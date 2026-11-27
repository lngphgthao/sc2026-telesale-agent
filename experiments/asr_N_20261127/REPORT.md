# N — Báo cáo N0 và trạng thái N1



Model cố định: Hynt offline ad6f873b. Phân tích hậu nghiệm, chỉ đọc output K1. Không sửa c3561be, kết quả K1 hay code sản phẩm.



## N0: khớp hình học từng lượt

152 cuộc / 2181 lượt GT. U1 khớp 2138, U3 khớp 2160. **Thắng 22, thua 0, như nhau 2159.** Tỷ lệ thua/thắng =0, dưới ngưỡng dừng1/3. N0 đạt.

22/22 lượt thắng có cầu nối Reverb recovery bị chặn: hai query có cụm giọng khác nhau, hai vùng Silero kề cầu trội về hai vai GT khác nhau, và candidate U1 đã hợp qua cầu. Đây là cùng họ cơ chế D04, theo bằng chứng hình học/nhãn cụm trong trace; chưa phải kiểm chứng nghe âm thanh độc lập.

Định nghĩa giữ nguyên I: ghép một-một, giao nhau >=50% cả GT và hyp; bỏ qua vai. Cả hai cùng matched nhưng khác idx/text vẫn được ghi “như nhau” về metric này, không tuyên bố chữ/vai giống nhau. all_turns.json chứa đủ2181 lượt; changed_turns.json chứa cả các lượt thay counterpart; wins.json có trace bridge từng ca.



## Ranh giới bổ sung: có3 ca thua

Theo midpoint, một-một, ±0,25s: **29 thắng /3 thua**; 3/29=10,34%, cũng dưới1/3. Cả3 có hai lượt GT kề nhau vẫn khớp hình học trong U3. Không được đánh tráo “0 lượt thua” thành “0 ranh giới thua”.

| Cuộc | Mốc GT s | Lệch U3 s | Chữ GT trước → sau |

|---|---:|---:|---|

| DS-C057-S1 | 11.416448 | +0.418552 | Dạ mình dùng chủ yếu cho ai? → Dùng cho cả nhà thôi em. |

| DS-S012-S1 | 8.905510 | -0.270510 | Khoảng hai triệu nha em. → Dạ mình dùng chủ yếu cho ai? |

| DS-S042-S1 | 56.593219 | -0.278219 | COD nha. → Em đọc lại đơn nhé: Hoa, số điện thoại không chín sáu một bảy chín năm tám một sáu, giao tới số tám mươi đường Cách Mạng Tháng Tám, mẫu Bộ lõi lọc thay thế RO 1-2-3, tổng ba trăm chín mươi nghìn đồng. cô xác nhận đúng chưa? |



Ba mốc đều nằm trong±0,5s ở kiểm tra độ nhạy; metric chính±0,25s vẫn ghi là thua. boundary_losses.json có cả text/role/start/end U1 và U3 để nghe đối chiếu. Không chạy ASR, không đổi dung sai để làm đẹp kết quả.

False-positive geometric turns toàn tập: U1=37, U3=30. Đây không đồng nghĩa số lượt dư theo count, vì có thể đồng thời split/merge.



## Danh sách22 lượt thắng

| Cuộc | GT idx | Bắt đầu–kết thúc s | Chữ |

|---|---:|---|---|

| DS-S012-S1 | 5 | 11.421–12.861 | Dùng cho cả nhà luôn em. |

| DS-S025-S1 | 3 | 6.064–7.664 | Khoảng hai triệu đổ lại thôi em. |

| DS-S030-S1 | 13 | 44.813–46.013 | Đúng rồi em đó. |

| DS-S030-S1 | 14 | 46.420–48.020 | Cho em xin địa chỉ giao hàng? |

| DS-S030-S1 | 17 | 54.102–55.222 | COD đó em. |

| DS-S042-S1 | 3 | 6.980–8.580 | Khoảng một triệu thôi em. |

| DS-S042-S1 | 4 | 8.994–10.754 | Dạ mình dùng chủ yếu cho ai? |

| DS-S045-S1 | 4 | 9.245–10.765 | Dạ mình dùng chủ yếu cho ai? |

| DS-S045-S1 | 5 | 11.126–12.886 | Dùng cho cả nhà luôn em. |

| DS-S052-S1 | 3 | 6.218–7.658 | Khoảng một triệu đổ lại em. |

| DS-S052-S1 | 4 | 8.261–10.101 | Dạ mình dùng chủ yếu cho ai? |

| DS-S052-S1 | 5 | 10.497–12.177 | Dùng cho cả nhà luôn em. |

| DS-S054-S1 | 13 | 38.026–38.826 | Đúng rồi em. |

| DS-S067-S1 | 4 | 7.448–8.968 | Dạ mình dùng chủ yếu cho ai? |

| DS-S067-S1 | 5 | 9.341–10.701 | Dùng cho cả nhà đấy em. |

| DS-S100-S1 | 13 | 42.938–44.138 | Dạ đúng vậy em. |

| DS-S108-S1 | 4 | 8.312–9.832 | Dạ mình dùng chủ yếu cho ai? |

| DS-S108-S1 | 5 | 10.219–11.819 | Dùng cho cả nhà thôi em. |

| DS-S124-S1 | 3 | 5.940–7.220 | Khoảng một triệu thôi em. |

| DS-S130-S1 | 3 | 5.832–7.032 | Khoảng hai triệu đó em. |

| DS-S130-S1 | 4 | 7.389–9.149 | Dạ mình dùng chủ yếu cho ai? |

| DS-S130-S1 | 15 | 44.115–45.075 | Vâng, đúng rồi em. |



## N1

N1_SPEC.json khóa30 ID chọn ngẫu nhiên seed2026 từ toàn152 test, không chọn theo kết quả. Chạy timing-only U1/U3 mỗi cuộc một lần, xen kẽ thứ tự, warm-up dev riêng bị loại. Ngưỡng median ratio<=1,25; vượt thì dừng, không N2/N3. Trước khi đo cần CPU<=10% và không job song song, theo cách A.

Chưa có quyết định chấp nhận ngoại lệ: ngoại lệ của chủ dự án có điều kiện N0 và N1 cùng đạt. Không đổi kết quả “U1 được chọn” của K1.



## Luồng U3 đã khóa

U3 tính embedding/gom cụm sơ bộ từ các vùng U1 trước khi quyết định chặn bridge recovery, rồi vẫn chạy lượt embedding/gom cụm cuối trên vùng đã lọc. Chưa tái sử dụng bank sơ bộ thay bank cuối; thay đổi hình học vùng có thể thay cửa sổ cuối. Đây là chi phí thêm thật; không tối ưu thuật toán để vượt timing sau khi xem kết quả. Reverb/Silero không chạy lại trong prepass này.
