"use client";

import { useEffect, useState } from "react";
import type { CustomerChannel } from "@/features/portal/types";
import { fmtVND, getCached } from "@/lib/api-data";
import type { CallBriefSummary, MemoryEvent, Product, ProductsPage } from "@/types/api";

const CATALOG_MAX_AGE_MS = 5 * 60 * 1000;
const CHANNEL_NAMES: Record<CustomerChannel, string> = { Facebook: "Facebook", Zalo: "Zalo", Phone: "Điện thoại" };
const MEMORY_KINDS = new Set<MemoryEvent["kind"]>([
	"fact_set",
	"fact_superseded",
	"order_created",
	"callback_scheduled",
	"handoff_created",
]);

function useCatalog() {
	const [catalog, setCatalog] = useState<Product[]>([]);
	useEffect(() => {
		let cancelled = false;
		getCached<ProductsPage>("/api/products?limit=100", CATALOG_MAX_AGE_MS)
			.then((page) => {
				if (!cancelled) setCatalog(page.data);
			})
			.catch(() => undefined);
		return () => {
			cancelled = true;
		};
	}, []);
	return catalog;
}

function clip(text: string, max = 34) {
	return text.length > max ? `${text.slice(0, max)}…` : text;
}

function memoryChip(event: MemoryEvent) {
	if (event.kind === "fact_set" || event.kind === "fact_superseded") {
		const value = typeof event.value === "string" ? event.value : JSON.stringify(event.value);
		return clip(`${event.key} · ${value}`);
	}
	return clip(event.summary);
}

export function AdvicePanel({
	channel,
	customerName,
	callBrief,
	memoryEvents,
}: {
	channel: CustomerChannel;
	customerName: string;
	callBrief: CallBriefSummary | null;
	memoryEvents: MemoryEvent[];
}) {
	const catalog = useCatalog();
	const advised = callBrief?.products_advised ?? [];
	const advisedSkus = new Set(advised.map((item) => item.sku));
	const products = catalog.filter((product) => advisedSkus.has(product.sku));
	const promos = advised.filter((item) => item.promo_code);
	const remembered = memoryEvents.filter((event) => MEMORY_KINDS.has(event.kind)).slice(0, 3);
	const chips = [
		...remembered.map((event, index) => ({ text: memoryChip(event), fresh: index === 0 })),
		...(callBrief?.current_need ? [{ text: clip(`Nhu cầu · ${callBrief.current_need}`), fresh: false }] : []),
		{ text: `Kênh · ${CHANNEL_NAMES[channel]}`, fresh: false },
		{ text: `Tên · ${customerName}`, fresh: false },
	];
	return (
		<aside className="demo-sidebar" aria-label="Thông tin tư vấn">
			<div className="demo-card memory-card">
				<div className="eyebrow">Sudo Home đang nhớ</div>
				<div className="mem-chips">
					{chips.map((chip, index) => (
						<span key={`${index}-${chip.text}`} className={chip.fresh ? "fresh" : undefined}>
							{chip.text}
						</span>
					))}
				</div>
				<p className="sub" style={{ fontSize: 12, margin: "12px 0 0" }}>
					{callBrief?.status === "loading"
						? "Đang nạp tóm tắt cuộc gọi…"
						: callBrief?.status === "error"
							? "Chưa lấy được Call Brief từ máy chủ."
							: "Từ Call Brief và bộ nhớ của trợ lý; bạn có thể yêu cầu xoá bất cứ lúc nào."}
				</p>
			</div>
			<div className="demo-card">
				<div className="eyebrow">Đã được tư vấn</div>
				<h3 style={{ marginTop: 2 }}>Sản phẩm trợ lý đã gợi ý</h3>
				{products.length ? (
					products.slice(0, 3).map((product) => (
						<div className="demo-product" key={product.sku}>
							<div className="product-art" aria-hidden="true">
								▤
							</div>
							<div>
								<strong>{product.name}</strong>
								<small>
									{product.list_price_vnd ? `${fmtVND(product.list_price_vnd)} (niêm yết)` : product.category}
								</small>
							</div>
						</div>
					))
				) : (
					<p className="sub" style={{ fontSize: 12, marginBottom: 0 }}>
						Chưa có sản phẩm từ trợ lý.
					</p>
				)}
			</div>
			<div className="demo-card">
				<div className="eyebrow">Ưu đãi</div>
				<h3 style={{ marginTop: 2 }}>Ưu đãi đã nhắc tới</h3>
				<div className="promo-note">
					{promos.length
						? promos.map((item) => (
								<div key={`${item.sku}-${item.promo_code}`}>
									{item.promo_code}
									{item.promo_still_active === false ? " · đã hết hạn" : item.promo_still_active ? " · còn hiệu lực" : ""}
								</div>
							))
						: "Chưa có ưu đãi nào trong phiên. Giá và ưu đãi luôn được trợ lý kiểm tra lại khi báo."}
				</div>
			</div>
			<div className="demo-card">
				<strong style={{ fontSize: 12 }}>🔒 Trải nghiệm riêng tư</strong>
				<p className="sub" style={{ fontSize: 12, margin: "6px 0 0" }}>
					Tin nhắn đi qua trợ lý AI. File ghi âm được nhận dạng bằng ASR chạy local rồi gửi như tin nhắn.
				</p>
			</div>
		</aside>
	);
}
