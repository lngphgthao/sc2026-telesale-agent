"use client";
import { useMemo, useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { promoApplies, STATUS_LABELS } from "@/features/chat/components/view-promotions";
import { DataStatus, Kpis, LoadMore, fmtVND, useApiPage } from "@/lib/api-data";
import type { Product, Promotion } from "@/types/api";

type Availability = "In stock" | "Low stock" | "Out of stock";
const LOW_STOCK = 5;

function availability(p: Product): Availability {
	if (p.stock <= 0) return "Out of stock";
	return p.stock <= LOW_STOCK ? "Low stock" : "In stock";
}

const AVAILABILITY_TAG: Record<Availability, string> = {
	"In stock": "tag green",
	"Low stock": "tag amber",
	"Out of stock": "tag",
};

function ProductDetail({ product: p, promos }: { product: Product; promos: Promotion[] }) {
	const linked = promos.filter((x) => promoApplies(x, p));
	return (
		<>
			<div className="catalog-detail">
				<div className="detail-block">
					<label>SKU</label>
					<strong>{p.sku}</strong>
				</div>
				<div className="detail-block">
					<label>Category</label>
					<strong>{p.category ?? "—"}</strong>
				</div>
				<div className="detail-block">
					<label>List price</label>
					<strong>{p.list_price_vnd != null ? fmtVND(p.list_price_vnd) : "—"}</strong>
				</div>
				<div className="detail-block">
					<label>Availability</label>
					<strong>
						{availability(p)} · {p.stock} units
					</strong>
				</div>
				<div className="detail-block">
					<label>Warranty</label>
					<strong>{p.warranty_months != null ? `${p.warranty_months} tháng` : "—"}</strong>
				</div>
				<div className="detail-block">
					<label>Brand</label>
					<strong>{p.brand ?? "—"}</strong>
				</div>
				{(p.discontinued || p.successor_sku) && (
					<div className="detail-block full">
						<label>Lifecycle</label>
						<strong>
							{p.discontinued ? "Discontinued" : "Active"}
							{p.successor_sku ? ` · successor ${p.successor_sku}` : ""}
						</strong>
					</div>
				)}
				{p.variants.length > 0 && (
					<div className="detail-block full">
						<label>Variants</label>
						<ul className="detail-list">
							{p.variants.map((v) => (
								<li key={v.variant_sku}>
									{[v.size, v.color].filter(Boolean).join(" / ") || v.variant_sku} · stock {v.stock}
									{v.price_delta_vnd ? ` · +${fmtVND(v.price_delta_vnd)}` : ""}
								</li>
							))}
						</ul>
					</div>
				)}
				<div className="detail-block full">
					<label>Active promotions</label>
					{linked.length ? (
						linked.map((x) => (
							<p key={x.promo_code} style={{ fontSize: 12, margin: "5px 0" }}>
								<strong>{x.name}</strong> · {x.promo_code} · {STATUS_LABELS[x.status]}
							</p>
						))
					) : (
						<strong>No active promotion applies.</strong>
					)}
				</div>
			</div>
			<p className="source-note">List price and stock as of the call date. Quote prices only through the pricing tool before committing.</p>
		</>
	);
}

export function ProductsView() {
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const [cat, setCat] = useState("All");
	const [av, setAv] = useState("All");
	const data = useApiPage<Product>("/api/products?limit=100");
	const promos = useApiPage<Promotion>("/api/promotions?limit=100&status=active");
	const cats = useMemo(
		() => [...new Set(data.items.map((p) => p.category).filter((c): c is string => Boolean(c)))],
		[data.items],
	);
	const list = data.items.filter(
		(p) =>
			(cat === "All" || p.category === cat) &&
			(av === "All" || availability(p) === av) &&
			[p.sku, p.name, p.brand, p.category].join(" ").toLowerCase().includes(q.toLowerCase()),
	);
	const countBy = (state: Availability) => data.items.filter((p) => availability(p) === state).length;
	return (
		<>
			<div className="page-head">
				<div>
					<h1>Products</h1>
					<p className="sub">List prices and stock as of the call date. Quotes must still come from the pricing tool.</p>
				</div>
				<span className="demo-pill">Live catalog</span>
			</div>
			<Kpis
				items={[
					{ label: "Catalog items", value: data.items.length, note: "SKUs loaded from the catalog", icon: "box" },
					{ label: "In stock", value: countBy("In stock"), note: `More than ${LOW_STOCK} units`, icon: "check" },
					{ label: "Low stock", value: countBy("Low stock"), note: "Check before making promises", icon: "clock" },
					{ label: "Categories", value: cats.length, note: "Distinct product categories", icon: "layers" },
				]}
			/>
			<div className="catalog-toolbar">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder="Search product name, SKU, brand…"
						aria-label="Search products"
					/>
				</div>
				<select className="catalog-select" value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Category">
					<option value="All">All categories</option>
					{cats.map((c) => (
						<option key={c}>{c}</option>
					))}
				</select>
				<select className="catalog-select" value={av} onChange={(e) => setAv(e.target.value)} aria-label="Availability">
					<option value="All">All availability</option>
					<option>In stock</option>
					<option>Low stock</option>
					<option>Out of stock</option>
				</select>
			</div>
			<DataStatus loading={data.loading && !data.items.length} error={data.error} />
			<div className="customer-grid">
				{!data.loading && !data.error && !list.length && <div className="empty">No products match these filters.</div>}
				{list.map((p) => {
					const state = availability(p);
					return (
						<article className="catalog-card" key={p.sku}>
							<div className="catalog-card-top">
								<div className="catalog-art">▤</div>
								<div style={{ minWidth: 0, flex: 1 }}>
									<h2>{p.name}</h2>
									<div className="sku">
										SKU {p.sku}
										{p.brand ? ` · ${p.brand}` : ""}
									</div>
									<div className="catalog-meta" style={{ marginTop: 8 }}>
										{p.category && <span className="tag">{p.category}</span>}
										<span className={AVAILABILITY_TAG[state]}>{state}</span>
										{p.discontinued && <span className="tag amber">Discontinued</span>}
									</div>
								</div>
							</div>
							<div className="catalog-price">
								{p.list_price_vnd != null ? fmtVND(p.list_price_vnd) : "—"} <small>list price</small>
							</div>
							<div className="card-foot">
								<small style={{ color: "var(--muted)" }}>
									Stock: {p.stock}
									{p.warranty_months != null ? ` · Warranty: ${p.warranty_months} tháng` : ""}
								</small>
								<button
									className="btn small"
									type="button"
									onClick={() =>
										w.openModal({
											title: p.name,
											confirmText: "Close details",
											body: <ProductDetail product={p} promos={promos.items} />,
										})
									}
								>
									View details ↗
								</button>
							</div>
						</article>
					);
				})}
			</div>
			<LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
		</>
	);
}
