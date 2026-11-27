import type { IconName } from "@/lib/icons";
import type { Locale } from "@/lib/i18n";

/**
 * Customer-facing policy terms, rewritten for shoppers from the customer-visible documents in
 * BTC-cap-nhat-11-2026/policy (đổi trả, bảo hành, vận chuyển & thanh toán, khuyến mãi, lịch nghỉ).
 * Agent-only notes (tool names, telesale rules, chunk ids) are left out. Clause codes match the
 * source so the assistant's citations line up. Update both languages when a source changes.
 * `**text**` marks emphasis.
 */
export type PolicyClause =
	| { code: string; title: string; body: string }
	| { code: string; title: string; table: { head: [string, string]; rows: Array<[string, string]> }; note?: string };

export type PolicyDoc = {
	id: string;
	icon: IconName;
	title: string;
	version: string;
	ask: string;
	highlights: Array<[value: string, label: string]>;
	clauses: PolicyClause[];
};

const VI: PolicyDoc[] = [
	{
		id: "returns",
		icon: "loop",
		title: "Đổi trả & hoàn tiền",
		version: "Phiên bản 10/2026",
		ask: "Cho mình hỏi về chính sách đổi trả",
		highlights: [
			["7 ngày", "đổi trả kể từ ngày nhận hàng"],
			["30 ngày", "đổi mới nếu lỗi nhà sản xuất (gia dụng, mẹ & bé)"],
			["3–5 ngày", "hoàn tiền sau khi shop nhận lại hàng"],
		],
		clauses: [
			{ code: "DT-01", title: "Thời hạn đổi trả", body: "Bạn được đổi hoặc trả sản phẩm trong vòng **7 ngày** kể từ ngày nhận hàng (theo ngày ký nhận). Gia dụng và mẹ & bé có lỗi kỹ thuật từ nhà sản xuất được đổi mới trong **30 ngày**." },
			{ code: "DT-02", title: "Điều kiện đổi trả", body: "Sản phẩm còn nguyên tem, nhãn, hộp, chưa qua sử dụng (giày, áo chưa giặt, đế chưa mòn), kèm hóa đơn hoặc mã đơn hàng. Đồ lót, bình sữa, núm ti đã bóc seal **không** được đổi trả vì lý do vệ sinh." },
			{ code: "DT-03", title: "Đổi size, màu (thời trang)", body: "Lần đổi **đầu tiên** của một đơn: miễn phí, shop chịu phí vận chuyển hai chiều. Từ lần thứ hai: 30.000đ mỗi chiều. Nếu size hoặc màu mới hết hàng, bạn chọn sản phẩm khác cùng giá hoặc nhận hoàn tiền." },
			{ code: "DT-04", title: "Hoàn tiền", body: "Hoàn trong **3–5 ngày làm việc** sau khi shop nhận lại hàng và kiểm tra đạt điều kiện. Đơn COD hoàn qua chuyển khoản; đơn trả online hoàn về phương thức thanh toán ban đầu." },
			{ code: "DT-05", title: "Sản phẩm lỗi do nhà sản xuất", body: "Gia dụng và mẹ & bé được đổi mới 1-1 trong 30 ngày khi trung tâm bảo hành xác nhận lỗi. Sau 30 ngày áp dụng chính sách bảo hành." },
			{ code: "DT-06", title: "Trường hợp không được đổi trả", body: "Hư hỏng do người dùng (rơi vỡ, vào nước, sai điện áp), hàng xả kho ghi rõ “không đổi trả”, hoặc quá 7 ngày kể từ ngày nhận (trừ lỗi nhà sản xuất)." },
			{ code: "DT-07", title: "Cách yêu cầu đổi trả", body: "Gọi hotline hoặc nhắn Zalo, cho biết mã đơn và lý do. Shop gửi đơn vị vận chuyển đến lấy hàng trong 1–2 ngày làm việc." },
		],
	},
	{
		id: "warranty",
		icon: "check",
		title: "Bảo hành",
		version: "Phiên bản 10/2026",
		ask: "Sản phẩm của mình được bảo hành bao lâu?",
		highlights: [
			["36 tháng", "thân máy lọc nước RO"],
			["24 tháng", "máy lọc không khí AirPure, Samsung"],
			["+12 tháng", "gói bảo hành mở rộng, 8% giá sản phẩm"],
		],
		clauses: [
			{ code: "BH-01", title: "Thời hạn theo nhóm hàng", body: "Máy lọc không khí AirPure, Samsung: **24 tháng**; Xiaomi: 12 tháng. Máy lọc nước RO: **36 tháng** cho thân máy, lõi lọc không bảo hành. Quạt, nồi chiên, máy hút sữa, máy tiệt trùng, xe đẩy, ghế ô tô: 12 tháng. Giày, áo khoác: không bảo hành, áp dụng đổi trả 7 ngày. Thời hạn của từng sản phẩm ghi trong thông tin sản phẩm." },
			{ code: "BH-02", title: "Phạm vi bảo hành", body: "Lỗi kỹ thuật do nhà sản xuất: motor, bo mạch, cảm biến, nguồn. Không bảo hành hao mòn tự nhiên (màng lọc, lõi lọc, pin) và hư hỏng do rơi vỡ, vào nước, côn trùng, sai điện áp, tự tháo máy." },
			{ code: "BH-03", title: "Cách bảo hành", body: "Mang sản phẩm đến trung tâm bảo hành của hãng, hoặc gửi về shop để shop chuyển giúp (bạn chịu phí chiều đi). Thời gian xử lý 7–15 ngày làm việc. Shop không cho mượn máy lọc nước thay thế trong thời gian bảo hành." },
			{ code: "BH-04", title: "Màng lọc và lõi lọc", body: "Màng HEPA nên thay sau **6–12 tháng** tùy môi trường; lõi RO số 1–3 sau 6–9 tháng. Màng, lõi thay thế không bảo hành và không đổi trả sau khi bóc seal." },
			{ code: "BH-05", title: "Bảo hành mở rộng", body: "Mua thêm 12 tháng với giá bằng **8% giá sản phẩm**, áp dụng cho gia dụng trên 3.000.000đ, mua trong 15 ngày kể từ ngày nhận hàng." },
		],
	},
	{
		id: "delivery",
		icon: "truck",
		title: "Giao hàng & thanh toán",
		version: "Phiên bản 10/2026",
		ask: "Đơn của mình bao lâu thì giao tới?",
		highlights: [
			["1–2 ngày", "giao nội thành Hà Nội, TP.HCM, Đà Nẵng"],
			["0đ", "phí thu hộ COD"],
			["500.000đ", "đơn mẹ & bé từ mức này được miễn phí giao"],
		],
		clauses: [
			{
				code: "VC-01",
				title: "Thời gian giao hàng",
				table: {
					head: ["Khu vực", "Ngày làm việc"],
					rows: [
						["Nội thành Hà Nội, TP.HCM, Đà Nẵng (đặt sau 16h tính từ hôm sau)", "1–2"],
						["Ngoại thành 3 thành phố trên; Bình Dương, Đồng Nai, Hải Phòng, Cần Thơ", "2–3"],
						["Tỉnh thành khác (Tây Nguyên, Tây Bắc: 3–5)", "2–4"],
						["Vùng sâu, hải đảo; không nhận hàng cồng kềnh", "5–7"],
					],
				},
				note: "Ngày làm việc không gồm Chủ nhật, ngày lễ và ngày nghỉ của shop.",
			},
			{ code: "VC-02", title: "Phí vận chuyển", body: "Mẹ & bé: miễn phí toàn quốc cho đơn từ **500.000đ** trong thời gian chương trình. Ngành khác: 25.000đ nội thành, 35.000đ liên tỉnh, miễn phí cho đơn từ 2.000.000đ. Hàng cồng kềnh (máy lọc nước, xe đẩy, ghế ô tô) phụ thu 30.000đ ngoài nội thành." },
			{ code: "VC-03", title: "Thanh toán khi nhận hàng (COD)", body: "Nhận COD toàn quốc cho đơn dưới 10.000.000đ, phí thu hộ **0đ**. Bạn được kiểm tra ngoại quan trước khi thanh toán nhưng không dùng thử." },
			{ code: "VC-04", title: "Thanh toán online", body: "Chuyển khoản, MoMo, ZaloPay, thẻ nội địa và quốc tế; đơn trả trước được giao trước đơn COD cùng khu vực. Shop **chưa hỗ trợ trả góp**." },
			{ code: "VC-05", title: "Xác nhận đơn", body: "Đơn COD trên 2.000.000đ được nhân viên gọi xác nhận trước khi giao. Nếu không liên lạc được sau 2 lần gọi trong 24 giờ, đơn được giữ 3 ngày rồi hủy." },
		],
	},
	{
		id: "promotions",
		icon: "tag",
		title: "Khuyến mãi",
		version: "Hiệu lực từ 01/10/2026",
		ask: "Hiện có khuyến mãi gì không?",
		highlights: [
			["Ngày tạo đơn", "quyết định khuyến mãi được áp dụng"],
			["Có lợi nhất", "tự chọn khi nhiều chương trình cùng đủ điều kiện"],
			["Cộng dồn", "miễn phí giao, COD 0đ cộng với mọi chương trình"],
		],
		clauses: [
			{ code: "KM-01", title: "Hiệu lực theo ngày tạo đơn", body: "Khuyến mãi áp dụng khi **ngày tạo đơn** nằm trong thời gian chương trình. Giá đã báo trước đó không được giữ nếu chương trình đã hết hạn, trừ đơn đã có mã đơn trước ngày hết hạn." },
			{ code: "KM-03", title: "Cộng dồn chương trình", body: "Miễn phí giao hàng và miễn phí thu hộ cộng được với mọi chương trình khác. Hai chương trình giảm giá không cộng dồn trên cùng một sản phẩm." },
			{ code: "KM-04", title: "Chọn chương trình có lợi nhất", body: "Khi một sản phẩm đủ điều kiện nhiều chương trình, shop tính giá cuối của từng chương trình từ giá niêm yết và áp dụng **giá thấp nhất** cho bạn, kèm tên chương trình." },
		],
	},
	{
		id: "opening-hours",
		icon: "clock",
		title: "Giờ làm việc & lịch nghỉ",
		version: "Quý 4/2026",
		ask: "Tổng đài làm việc đến mấy giờ?",
		highlights: [
			["08:00–21:00", "Thứ Hai đến Thứ Bảy"],
			["09:00–18:00", "Chủ nhật, chỉ nhận đơn"],
			["07:00–23:00", "ngày sale 11/11"],
		],
		clauses: [
			{ code: "LN-01", title: "Giờ làm việc tổng đài", body: "Thứ Hai – Thứ Bảy: 08:00–21:00. Chủ nhật: 09:00–18:00, chỉ nhận đơn, không xử lý đổi trả. Hẹn gọi lại ngoài giờ sẽ được dời sang khung gần nhất trong giờ làm việc." },
			{ code: "LN-02", title: "Ngày nghỉ quý 4/2026", body: "**26/10**: nghỉ toàn công ty, không giao hàng. **11/11**: tổng đài mở 07:00–23:00. **24–25/12**: nội thành có thể giao chậm 1 ngày. **01/01/2027**: nghỉ Tết Dương lịch, không giao hàng." },
			{ code: "LN-03", title: "Ảnh hưởng đến thời gian giao", body: "Ngày nghỉ và ngày lễ không tính vào ngày làm việc khi tính thời gian giao. Ví dụ: đơn nội thành đặt Thứ Sáu 23/10 sẽ giao Thứ Ba 27/10." },
		],
	},
];

const EN: PolicyDoc[] = [
	{
		id: "returns",
		icon: "loop",
		title: "Returns & refunds",
		version: "Version 10/2026",
		ask: "What is your return policy?",
		highlights: [
			["7 days", "to return or exchange after delivery"],
			["30 days", "replacement for manufacturing defects (home, mother & baby)"],
			["3–5 days", "refund after the shop receives the item"],
		],
		clauses: [
			{ code: "DT-01", title: "Return window", body: "You can exchange or return a product within **7 days** of delivery (the signed delivery date). Home appliances and mother & baby products with a manufacturing defect are replaced within **30 days**." },
			{ code: "DT-02", title: "Conditions", body: "The product must keep its seals, labels and box and be unused (clothes unwashed, soles unworn), with an invoice or order code. Underwear, baby bottles and teats with a broken seal **cannot** be returned for hygiene reasons." },
			{ code: "DT-03", title: "Size and colour exchanges (fashion)", body: "The **first** exchange on an order is free, shipping both ways included. From the second exchange: 30,000đ each way. If the new size or colour is out of stock, choose another product at the same price or take a refund." },
			{ code: "DT-04", title: "Refunds", body: "Refunded within **3–5 working days** after the shop receives and checks the item. Cash-on-delivery orders are refunded by bank transfer; online payments go back to the original method." },
			{ code: "DT-05", title: "Manufacturing defects", body: "Home appliances and mother & baby products are swapped one-for-one within 30 days once the service centre confirms the defect. After 30 days the warranty applies." },
			{ code: "DT-06", title: "Not returnable", body: "Damage caused by use (drops, water, wrong voltage), clearance items marked “no returns”, or more than 7 days after delivery (except manufacturing defects)." },
			{ code: "DT-07", title: "How to request a return", body: "Call the hotline or message us on Zalo with your order code and reason. A courier collects the item within 1–2 working days." },
		],
	},
	{
		id: "warranty",
		icon: "check",
		title: "Warranty",
		version: "Version 10/2026",
		ask: "How long is my product under warranty?",
		highlights: [
			["36 months", "RO water purifier body"],
			["24 months", "AirPure and Samsung air purifiers"],
			["+12 months", "extended warranty, 8% of the price"],
		],
		clauses: [
			{ code: "BH-01", title: "Warranty by product group", body: "AirPure and Samsung air purifiers: **24 months**; Xiaomi: 12 months. RO water purifiers: **36 months** on the body, filter cores excluded. Fans, air fryers, breast pumps, sterilisers, strollers, car seats: 12 months. Shoes and jackets: no warranty, 7-day returns apply. Each product page lists its own term." },
			{ code: "BH-02", title: "What is covered", body: "Manufacturing faults: motor, circuit board, sensors, power. Not covered: normal wear (filters, cores, batteries) and damage from drops, water, insects, wrong voltage or opening the device." },
			{ code: "BH-03", title: "How to claim", body: "Take the product to the brand's service centre, or send it to the shop and we forward it (you pay the outbound shipping). Repairs take 7–15 working days. No loan water purifier is provided during repair." },
			{ code: "BH-04", title: "Filters and cores", body: "Replace HEPA filters every **6–12 months** depending on the room; RO cores 1–3 every 6–9 months. Replacement filters and cores carry no warranty and cannot be returned once unsealed." },
			{ code: "BH-05", title: "Extended warranty", body: "Add 12 months for **8% of the product price**, for home appliances over 3,000,000đ, bought within 15 days of delivery." },
		],
	},
	{
		id: "delivery",
		icon: "truck",
		title: "Delivery & payment",
		version: "Version 10/2026",
		ask: "How long will my order take to arrive?",
		highlights: [
			["1–2 days", "inner Hanoi, Ho Chi Minh City, Da Nang"],
			["0đ", "cash-on-delivery fee"],
			["500,000đ", "free delivery on mother & baby orders from"],
		],
		clauses: [
			{
				code: "VC-01",
				title: "Delivery times",
				table: {
					head: ["Area", "Working days"],
					rows: [
						["Inner Hanoi, Ho Chi Minh City, Da Nang (orders after 4 pm count from the next day)", "1–2"],
						["Outer districts of those cities; Binh Duong, Dong Nai, Hai Phong, Can Tho", "2–3"],
						["Other provinces (Central Highlands, Northwest: 3–5)", "2–4"],
						["Remote areas and islands; no bulky items", "5–7"],
					],
				},
				note: "Working days exclude Sundays, public holidays and shop closure days.",
			},
			{ code: "VC-02", title: "Shipping fees", body: "Mother & baby: free nationwide on orders from **500,000đ** while the programme runs. Other groups: 25,000đ in the city, 35,000đ between provinces, free from 2,000,000đ. Bulky items (water purifiers, strollers, car seats) add 30,000đ outside the city." },
			{ code: "VC-03", title: "Cash on delivery", body: "Available nationwide for orders under 10,000,000đ, with a **0đ** collection fee. You may inspect the package before paying but not try the product." },
			{ code: "VC-04", title: "Online payment", body: "Bank transfer, MoMo, ZaloPay, domestic and international cards; prepaid orders ship before cash-on-delivery ones in the same area. **Instalments are not available yet.**" },
			{ code: "VC-05", title: "Order confirmation", body: "Cash-on-delivery orders over 2,000,000đ get a confirmation call before shipping. If we cannot reach you after 2 calls within 24 hours, the order is held for 3 days, then cancelled." },
		],
	},
	{
		id: "promotions",
		icon: "tag",
		title: "Promotions",
		version: "In force from 01/10/2026",
		ask: "Are there any promotions right now?",
		highlights: [
			["Order date", "decides which promotion applies"],
			["Best deal", "picked for you when several apply"],
			["Stackable", "free delivery and 0đ COD combine with any deal"],
		],
		clauses: [
			{ code: "KM-01", title: "Valid on the order date", body: "A promotion applies when the **order date** falls within its period. A price quoted earlier is not held once the promotion ends, unless the order already had an order code before the end date." },
			{ code: "KM-03", title: "Combining promotions", body: "Free delivery and free cash collection combine with any other promotion. Two discounts never combine on the same product." },
			{ code: "KM-04", title: "The best deal for you", body: "When a product qualifies for several promotions, the shop works out the final price under each from the list price and applies the **lowest**, naming the promotion used." },
		],
	},
	{
		id: "opening-hours",
		icon: "clock",
		title: "Opening hours & closures",
		version: "Q4 2026",
		ask: "What are your hotline hours?",
		highlights: [
			["08:00–21:00", "Monday to Saturday"],
			["09:00–18:00", "Sunday, orders only"],
			["07:00–23:00", "11/11 sale day"],
		],
		clauses: [
			{ code: "LN-01", title: "Hotline hours", body: "Monday – Saturday: 08:00–21:00. Sunday: 09:00–18:00, orders only, no returns handled. Callbacks requested outside these hours move to the nearest open slot." },
			{ code: "LN-02", title: "Q4 2026 closures", body: "**26/10**: company day off, no deliveries. **11/11**: hotline open 07:00–23:00. **24–25/12**: city deliveries may be a day late. **01/01/2027**: New Year's Day, no deliveries." },
			{ code: "LN-03", title: "Effect on delivery", body: "Closure days and public holidays are not counted as working days. Example: a city order placed on Friday 23/10 arrives on Tuesday 27/10." },
		],
	},
];

export const POLICY_DOCS: Record<Locale, PolicyDoc[]> = { vi: VI, en: EN };
