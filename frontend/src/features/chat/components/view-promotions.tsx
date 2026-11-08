"use client";
import { useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { DataStatus, Kpis, LoadMore, fmtVND, useApiPage } from "@/lib/api-data";
import type { Product, Promotion, PromotionStatus } from "@/types/api";

export function promoApplies(promo: Promotion, product: Pick<Product, "sku" | "category">) {
	return promo.targets.some(
		(t) =>
			t.target_type === "all" ||
			(t.target_type === "sku" && t.target_value === product.sku) ||
			(t.target_type === "category" &&
				!!product.category &&
				product.category.startsWith(t.target_value)),
	);
}

export function promoValue(p: Promotion) {
	if (p.type === "freeship") return "Free shipping";
	if (p.type === "freecod") return "Free COD";
	if (p.type === "gift") return p.gift_sku ? `Gift · ${p.gift_sku}` : "Gift";
	if (p.discount_percent) return `${p.discount_percent}%`;
	if (p.discount_vnd) return fmtVND(p.discount_vnd);
	return p.type;
}

export const STATUS_LABELS: Record<PromotionStatus, string> = { active: "Active", upcoming: "Upcoming", expired: "Expired" };
const STATUS_TAG: Record<PromotionStatus, string> = { active: "tag green", upcoming: "tag blue", expired: "tag" };

function targetsText(p: Promotion) {
	return p.targets.map((t) => (t.target_type === "all" ? "all products" : t.target_value)).join(", ") || "—";
}

function PromotionDetail({ promo: p, products }: { promo: Promotion; products: Product[] }) {
	const linked = products.filter((x) => promoApplies(p, x));
	return (
		<>
			<div className="catalog-detail">
				<div className="detail-block">
					<label>Code</label>
					<strong>{p.promo_code}</strong>
				</div>
				<div className="detail-block">
					<label>Status</label>
					<strong>
						{STATUS_LABELS[p.status]} · {p.type}
					</strong>
				</div>
				<div className="detail-block">
					<label>Offer</label>
					<strong>{promoValue(p)}</strong>
				</div>
				<div className="detail-block">
					<label>Minimum order</label>
					<strong>{p.min_order_vnd ? fmtVND(p.min_order_vnd) : "No minimum"}</strong>
				</div>
				<div className="detail-block">
					<label>Start date</label>
					<strong>{p.starts_on ?? "—"}</strong>
				</div>
				<div className="detail-block">
					<label>End date</label>
					<strong>{p.ends_on ?? "—"}</strong>
				</div>
				<div className="detail-block">
					<label>Stackable</label>
					<strong>{p.stackable ? "Yes" : "No"}</strong>
				</div>
				<div className="detail-block">
					<label>Applies to</label>
					<strong>{targetsText(p)}</strong>
				</div>
				<div className="detail-block full">
					<label>Eligible products</label>
					{linked.length ? (
						linked.map((x) => (
							<p key={x.sku} style={{ fontSize: 12, margin: "5px 0" }}>
								<strong>{x.name}</strong> · {x.sku}
								{x.list_price_vnd != null ? ` · ${fmtVND(x.list_price_vnd)}` : ""}
							</p>
						))
					) : (
						<strong>No matching products.</strong>
					)}
				</div>
			</div>
			<p className="source-note">Status as of the call date. Confirm eligibility with the pricing tool before quoting a discount.</p>
		</>
	);
}

export function PromotionsView() {
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const [st, setSt] = useState<PromotionStatus | "All">("All");
	const [type, setType] = useState("All");
	const data = useApiPage<Promotion>("/api/promotions?limit=100");
	const products = useApiPage<Product>("/api/products?limit=100");
	const types = [...new Set(data.items.map((p) => p.type))];
	const list = data.items.filter(
		(p) =>
			(st === "All" || p.status === st) &&
			(type === "All" || p.type === type) &&
			[p.promo_code, p.name, p.type, targetsText(p)].join(" ").toLowerCase().includes(q.toLowerCase()),
	);
	const countBy = (status: PromotionStatus) => data.items.filter((p) => p.status === status).length;
	return (
		<>
			<div className="page-head">
				<div>
					<h1>Promotions</h1>
					<p className="sub">Status as of the call date. Check conditions with the pricing tool before quoting a discount.</p>
				</div>
				<span className="demo-pill">Live promotions</span>
			</div>
			<Kpis
				items={[
					{ label: "Total promotions", value: data.items.length, note: "Loaded from the catalog", icon: "tag" },
					{ label: "Active", value: countBy("active"), note: "Still verify terms and eligibility", icon: "check" },
					{ label: "Upcoming", value: countBy("upcoming"), note: "Not active yet · never announce", icon: "clock" },
					{ label: "Expired", value: countBy("expired"), note: "Do not offer as current", icon: "alert" },
				]}
			/>
			<div className="catalog-toolbar">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder="Search promotion name, code, or product…"
						aria-label="Search promotions"
					/>
				</div>
				<select
					className="catalog-select"
					value={st}
					onChange={(e) => setSt(e.target.value as PromotionStatus | "All")}
					aria-label="Status"
				>
					<option value="All">All statuses</option>
					<option value="active">Active</option>
					<option value="upcoming">Upcoming</option>
					<option value="expired">Expired</option>
				</select>
				<select className="catalog-select" value={type} onChange={(e) => setType(e.target.value)} aria-label="Offer type">
					<option value="All">All offer types</option>
					{types.map((t) => (
						<option key={t}>{t}</option>
					))}
				</select>
			</div>
			<DataStatus loading={data.loading && !data.items.length} error={data.error} />
			<div className="customer-grid">
				{!data.loading && !data.error && !list.length && <div className="empty">No promotions match these filters.</div>}
				{list.map((p) => (
					<article className="catalog-card" key={p.promo_code}>
						<div className="catalog-card-top">
							<div className="catalog-art promo-art">％</div>
							<div style={{ minWidth: 0, flex: 1 }}>
								<h2>{p.name}</h2>
								<div className="sku">Code {p.promo_code}</div>
								<div className="catalog-meta" style={{ marginTop: 8 }}>
									<span className={STATUS_TAG[p.status]}>{STATUS_LABELS[p.status]}</span>
									<span className="tag">{p.type}</span>
								</div>
							</div>
						</div>
						<div className="promo-value">{promoValue(p)}</div>
						<div className="kv">
							<div>
								<label>Valid from</label>
								<strong>{p.starts_on ?? "—"}</strong>
							</div>
							<div>
								<label>Valid until</label>
								<strong>{p.ends_on ?? "—"}</strong>
							</div>
							<div>
								<label>Minimum order</label>
								<strong>{p.min_order_vnd ? fmtVND(p.min_order_vnd) : "No minimum"}</strong>
							</div>
							<div>
								<label>Applies to</label>
								<strong>{targetsText(p)}</strong>
							</div>
						</div>
						<div className="card-foot">
							<small style={{ color: "var(--muted)" }}>{p.stackable ? "Stackable" : "Not stackable"}</small>
							<button
								className="btn small"
								type="button"
								onClick={() =>
									w.openModal({
										title: p.name,
										confirmText: "Close details",
										body: <PromotionDetail promo={p} products={products.items} />,
									})
								}
							>
								View terms ↗
							</button>
						</div>
					</article>
				))}
			</div>
			<LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
		</>
	);
}
