"use client";
import { useMemo, useRef, useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { promoApplies } from "@/features/chat/components/view-promotions";
import {
	CATALOG_MAX_AGE_MS,
	DataStatus,
	Kpis,
	LoadMore,
	Pager,
	SkeletonCards,
	fmtVND,
	useApiPage,
	usePaged,
} from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { Product, Promotion } from "@/types/api";

type Availability = "In stock" | "Low stock" | "Out of stock";
type Section = "onSale" | "outOfStock" | "discontinued";
const LOW_STOCK = 5;
/** Stock that fills the meter; anything above reads as "plenty". */
const STOCK_FULL = 60;
const PAGE_SIZE = 9;
const AVAILABILITY: Availability[] = ["In stock", "Low stock", "Out of stock"];
const SECTIONS: Section[] = ["onSale", "outOfStock", "discontinued"];
const INDUSTRY_ICON: Record<string, string> = {
	"gia-dung": "⌂",
	"thoi-trang": "◇",
	"me-be": "♡",
};

function availability(p: Product): Availability {
	if (p.stock <= 0) return "Out of stock";
	return p.stock <= LOW_STOCK ? "Low stock" : "In stock";
}

function section(p: Product): Section {
	if (p.discontinued) return "discontinued";
	return p.stock > 0 ? "onSale" : "outOfStock";
}

/** ``gia-dung/noi-chien`` → ``gia-dung``; drives the tag colour and icon. */
function industry(p: Pick<Product, "category">) {
	return (p.category ?? "").split("/")[0];
}

const STOCK_TONE: Record<Availability, string> = {
	"In stock": "ok",
	"Low stock": "low",
	"Out of stock": "out",
};

/** ``gia-dung/noi-chien`` → "Gia dụng · noi-chien" (sub-categories have no translated names). */
function categoryLabel(value: string, industries: Record<string, string>) {
	const [root, sub] = value.split("/");
	const name = industries[root] ?? root;
	return sub ? `${name} · ${sub}` : name;
}

function IndustryTag({ product }: { product: Product }) {
	const { t } = useI18n();
	const key = industry(product);
	if (!key) return null;
	return (
		<span
			className="tag industry"
			data-industry={key}
			title={product.category ?? undefined}
		>
			{t.products.industries[key] ?? key}
		</span>
	);
}

/** Big stock number + meter; the most important fact for an agent quoting a product. */
function StockMeter({
	product: p,
	large = false,
}: {
	product: Product;
	large?: boolean;
}) {
	const { t } = useI18n();
	const copy = t.products;
	const state = availability(p);
	const tone = p.discontinued ? "off" : STOCK_TONE[state];
	const hint = p.discontinued
		? copy.stockDiscontinued
		: state === "Out of stock"
			? copy.stockOut
			: state === "Low stock"
				? copy.stockLow
				: copy.availability[state];
	return (
		<div className={`stock-meter${large ? " large" : ""}`} data-tone={tone}>
			<div className="stock-figure">
				<strong>{p.stock}</strong>
				<span>{copy.stockLabel}</span>
			</div>
			<div className="stock-bar" aria-hidden="true">
				<i
					style={{ width: `${Math.min(100, (p.stock / STOCK_FULL) * 100)}%` }}
				/>
			</div>
			<small>{hint}</small>
		</div>
	);
}

function ProductDetail({
	product: p,
	promos,
}: {
	product: Product;
	promos: Promotion[];
}) {
	const { t } = useI18n();
	const copy = t.products.detail;
	const linked = promos.filter((x) => promoApplies(x, p));
	const key = industry(p);
	return (
		<div className="detail-sheet">
			<header className="sheet-hero">
				<div className="catalog-art sheet-art" data-industry={key || undefined}>
					{INDUSTRY_ICON[key] ?? "▤"}
				</div>
				<div className="sheet-hero-text">
					<h3>{p.name}</h3>
					<small>
						SKU {p.sku}
						{p.brand ? ` · ${p.brand}` : ""}
					</small>
					<div className="catalog-meta">
						<IndustryTag product={p} />
						{p.discontinued && (
							<span className="tag amber">{t.products.discontinued}</span>
						)}
						{p.successor_sku && (
							<span className="tag">
								{t.products.replacedBy(p.successor_sku)}
							</span>
						)}
					</div>
				</div>
				<div className="sheet-price">
					<strong>
						{p.list_price_vnd != null ? fmtVND(p.list_price_vnd) : "—"}
					</strong>
					<small>{t.products.listPrice}</small>
				</div>
			</header>
			<section className="sheet-section">
				<h4>{copy.stockTitle}</h4>
				<StockMeter product={p} large />
			</section>
			<div className="sheet-stats">
				<div>
					<label>{copy.category}</label>
					<strong>
						{p.category
							? categoryLabel(p.category, t.products.industries)
							: "—"}
					</strong>
				</div>
				<div>
					<label>{copy.brand}</label>
					<strong>{p.brand ?? "—"}</strong>
				</div>
				<div>
					<label>{copy.warranty}</label>
					<strong>
						{p.warranty_months != null ? copy.months(p.warranty_months) : "—"}
					</strong>
				</div>
				<div>
					<label>{copy.lifecycle}</label>
					<strong>
						{p.discontinued ? t.products.discontinued : copy.active}
					</strong>
				</div>
			</div>
			{p.variants.length > 0 && (
				<section className="sheet-section">
					<h4>
						{copy.variants} · {p.variants.length}
					</h4>
					<div className="policy-table">
						<table>
							<thead>
								<tr>
									<th>{copy.variantCol}</th>
									<th>{copy.stockCol}</th>
									<th>{copy.priceCol}</th>
								</tr>
							</thead>
							<tbody>
								{p.variants.map((v) => (
									<tr key={v.variant_sku}>
										<td>
											{[v.size, v.color].filter(Boolean).join(" / ") ||
												v.variant_sku}
										</td>
										<td className={v.stock > 0 ? "num" : "num is-out"}>
											{v.stock}
										</td>
										<td className="num">
											{v.price_delta_vnd
												? `+${fmtVND(v.price_delta_vnd)}`
												: "—"}
										</td>
									</tr>
								))}
							</tbody>
						</table>
					</div>
				</section>
			)}
			<section className="sheet-section">
				<h4>{copy.activePromos}</h4>
				{linked.length ? (
					<ul className="history-list">
						{linked.map((x) => (
							<li key={x.promo_code}>
								<div>
									<strong>{x.name}</strong>
									<small>{x.promo_code}</small>
								</div>
								<span className="tag green">
									{t.promotions.status[x.status]}
								</span>
							</li>
						))}
					</ul>
				) : (
					<p className="sheet-empty">{copy.noPromo}</p>
				)}
			</section>
			<p className="source-note">{copy.sourceNote}</p>
		</div>
	);
}

function ProductCard({
	product: p,
	offers,
	onOpen,
}: {
	product: Product;
	offers: number;
	onOpen: () => void;
}) {
	const { t } = useI18n();
	const copy = t.products;
	const key = industry(p);
	return (
		<article className="catalog-card product-card" data-section={section(p)}>
			<div className="catalog-card-top">
				<div className="catalog-art" data-industry={key || undefined}>
					{INDUSTRY_ICON[key] ?? "▤"}
				</div>
				<div style={{ minWidth: 0, flex: 1 }}>
					<h2>{p.name}</h2>
					<div className="sku">
						SKU {p.sku}
						{p.brand ? ` · ${p.brand}` : ""}
					</div>
				</div>
			</div>
			<div className="catalog-meta">
				<IndustryTag product={p} />
				{offers > 0 && (
					<span className="tag blue">{copy.activeOffers(offers)}</span>
				)}
				{p.variants.length > 0 && (
					<span className="tag">{copy.variants(p.variants.length)}</span>
				)}
				{p.successor_sku && (
					<span className="tag">{copy.replacedBy(p.successor_sku)}</span>
				)}
			</div>
			<div className="card-bottom">
				<StockMeter product={p} />
				<div className="catalog-price">
					{p.list_price_vnd != null ? fmtVND(p.list_price_vnd) : "—"}{" "}
					<small>{copy.listPrice}</small>
				</div>
				<div className="card-foot">
					<small style={{ color: "var(--muted)" }}>
						{p.warranty_months != null
							? copy.warranty(p.warranty_months)
							: "\u00a0"}
					</small>
					<button className="btn small" type="button" onClick={onOpen}>
						{copy.viewDetails}
					</button>
				</div>
			</div>
		</article>
	);
}

function ProductSection({
	kind,
	items,
	resetKey,
	render,
}: {
	kind: Section;
	items: Product[];
	resetKey: string;
	render: (p: Product) => React.ReactNode;
}) {
	const { t } = useI18n();
	const copy = t.products.sections;
	const anchor = useRef<HTMLDivElement>(null);
	const paged = usePaged(items, PAGE_SIZE, resetKey);
	return (
		<>
			<div
				className="policy-section-head catalog-section-head"
				data-section={kind}
				ref={anchor}
			>
				<div>
					<h2>{copy[kind]}</h2>
				</div>
				<span className="tag">{copy.count(items.length)}</span>
			</div>
			<div className="customer-grid">
				{paged.items.map(render)}
				{!items.length && <div className="empty">{copy.empty}</div>}
			</div>
			<Pager
				page={paged.page}
				count={paged.count}
				onChange={paged.setPage}
				anchor={anchor}
			/>
		</>
	);
}

export function ProductsView() {
	const { t } = useI18n();
	const copy = t.products;
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const [cat, setCat] = useState("All");
	const [av, setAv] = useState<Availability | "All">("All");
	const data = useApiPage<Product>(
		"/api/products?limit=100",
		undefined,
		CATALOG_MAX_AGE_MS,
	);
	const promos = useApiPage<Promotion>(
		"/api/promotions?limit=100&status=active",
		undefined,
		CATALOG_MAX_AGE_MS,
	);
	const cats = useMemo(
		() =>
			[
				...new Set(
					data.items
						.map((p) => p.category)
						.filter((c): c is string => Boolean(c)),
				),
			].sort(),
		[data.items],
	);
	const list = data.items.filter(
		(p) =>
			(cat === "All" || p.category === cat) &&
			(av === "All" || availability(p) === av) &&
			[p.sku, p.name, p.brand, p.category]
				.join(" ")
				.toLowerCase()
				.includes(q.toLowerCase()),
	);
	const countBy = (state: Availability) =>
		data.items.filter((p) => availability(p) === state).length;
	const resetKey = [q, cat, av].join("|");
	const open = (p: Product) =>
		w.openModal({
			title: p.name,
			confirmText: copy.closeDetails,
			wide: true,
			body: <ProductDetail product={p} promos={promos.items} />,
		});
	const render = (p: Product) => (
		<ProductCard
			key={p.sku}
			product={p}
			offers={promos.items.filter((x) => promoApplies(x, p)).length}
			onOpen={() => open(p)}
		/>
	);
	return (
		<>
			<div className="page-head">
				<div>
					<h1>{copy.title}</h1>
				</div>
				<span className="demo-pill">{copy.pill}</span>
			</div>
			<Kpis
				items={[
					{
						label: copy.kpiItems,
						value: data.items.length,
						note: copy.kpiItemsNote,
						icon: "box",
					},
					{
						label: copy.availability["In stock"],
						value: countBy("In stock"),
						note: copy.kpiInStockNote(LOW_STOCK),
						icon: "check",
					},
					{
						label: copy.availability["Low stock"],
						value: countBy("Low stock"),
						note: copy.kpiLowNote,
						icon: "clock",
					},
					{
						label: copy.kpiCategories,
						value: cats.length,
						note: copy.kpiCategoriesNote,
						icon: "layers",
					},
				]}
			/>
			<div className="catalog-toolbar">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder={copy.search}
						aria-label={copy.searchAria}
					/>
				</div>
				<select
					className="catalog-select"
					value={cat}
					onChange={(e) => setCat(e.target.value)}
					aria-label={copy.categoryAria}
				>
					<option value="All">{copy.allCategories}</option>
					{cats.map((c) => (
						<option key={c} value={c}>
							{categoryLabel(c, copy.industries)}
						</option>
					))}
				</select>
				<select
					className="catalog-select"
					value={av}
					onChange={(e) => setAv(e.target.value as Availability | "All")}
					aria-label={copy.availabilityAria}
				>
					<option value="All">{copy.allAvailability}</option>
					{AVAILABILITY.map((value) => (
						<option key={value} value={value}>
							{copy.availability[value]}
						</option>
					))}
				</select>
			</div>
			<DataStatus loading={false} error={data.error} />
			{data.loading && !data.items.length && <SkeletonCards />}
			{!data.loading && !data.error && !list.length && (
				<div className="empty">{copy.empty}</div>
			)}
			{list.length > 0 &&
				SECTIONS.map((kind) => {
					const items = list.filter((p) => section(p) === kind);
					// An empty "discontinued"/"out of stock" group adds noise; on-sale always shows.
					if (!items.length && kind !== "onSale") return null;
					return (
						<ProductSection
							key={kind}
							kind={kind}
							items={items}
							resetKey={resetKey}
							render={render}
						/>
					);
				})}
			<LoadMore
				hasMore={data.hasMore}
				loading={data.loading}
				onClick={() => void data.loadMore()}
			/>
		</>
	);
}
