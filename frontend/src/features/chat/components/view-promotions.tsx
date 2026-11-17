"use client";
import { useRef, useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import {
	CATALOG_MAX_AGE_MS,
	DataStatus,
	Kpis,
	LoadMore,
	Pager,
	SkeletonCards,
	daysBetween,
	fmtVND,
	useApiPage,
	usePaged,
} from "@/lib/api-data";
import type { Messages } from "@/lib/i18n";
import { useI18n } from "@/lib/i18n/provider";
import type { Product, Promotion, PromotionStatus } from "@/types/api";

type PromoCopy = Messages["promotions"];
const SECTIONS: PromotionStatus[] = ["active", "upcoming", "expired"];
const PAGE_SIZE = 9;

export function promoApplies(
	promo: Promotion,
	product: Pick<Product, "sku" | "category">,
) {
	return promo.targets.some(
		(t) =>
			t.target_type === "all" ||
			(t.target_type === "sku" && t.target_value === product.sku) ||
			(t.target_type === "category" &&
				!!product.category &&
				product.category.startsWith(t.target_value)),
	);
}

function promoValue(p: Promotion, copy: PromoCopy) {
	if (p.type === "freeship" || p.type === "freecod") return copy.types[p.type];
	if (p.type === "gift") return copy.gift(p.gift_sku);
	if (p.discount_percent) return `${p.discount_percent}%`;
	if (p.discount_vnd) return fmtVND(p.discount_vnd);
	return copy.types[p.type] ?? p.type;
}

const STATUS_TAG: Record<PromotionStatus, string> = {
	active: "tag green",
	upcoming: "tag amber",
	expired: "tag",
};

function targetsText(p: Promotion, copy: PromoCopy) {
	return (
		p.targets
			.map((t) => (t.target_type === "all" ? copy.allProducts : t.target_value))
			.join(", ") || "—"
	);
}

function PromotionDetail({
	promo: p,
	products,
}: {
	promo: Promotion;
	products: Product[];
}) {
	const { t } = useI18n();
	const copy = t.promotions;
	const linked = products.filter((x) => promoApplies(p, x));
	return (
		<div className="detail-sheet">
			<header className="sheet-hero promo-hero" data-status={p.status}>
				<div className="catalog-art promo-art sheet-art">％</div>
				<div className="sheet-hero-text">
					<h3>{p.name}</h3>
					<small>{copy.code(p.promo_code)}</small>
					<div className="catalog-meta">
						<span className={STATUS_TAG[p.status]}>
							{copy.status[p.status]}
						</span>
						<span className="tag">{copy.types[p.type] ?? p.type}</span>
						<span className={p.stackable ? "tag blue" : "tag"}>
							{p.stackable ? copy.stackable : copy.notStackable}
						</span>
					</div>
				</div>
				<div className="sheet-price">
					<strong className="promo-value">{promoValue(p, copy)}</strong>
					<small>{copy.detail.offer}</small>
				</div>
			</header>
			<div className="sheet-stats">
				<div>
					<label>{copy.detail.startDate}</label>
					<strong>{p.starts_on ?? "—"}</strong>
				</div>
				<div>
					<label>{copy.detail.endDate}</label>
					<strong>{p.ends_on ?? "—"}</strong>
				</div>
				<div>
					<label>{copy.minOrder}</label>
					<strong>
						{p.min_order_vnd ? fmtVND(p.min_order_vnd) : copy.noMinimum}
					</strong>
				</div>
				<div>
					<label>{copy.appliesTo}</label>
					<strong>{targetsText(p, copy)}</strong>
				</div>
			</div>
			<section className="sheet-section">
				<h4>
					{copy.detail.eligible} · {linked.length}
				</h4>
				{linked.length ? (
					<ul className="history-list">
						{linked.map((x) => (
							<li key={x.sku}>
								<div>
									<strong>{x.name}</strong>
									<small>{x.sku}</small>
								</div>
								<strong>
									{x.list_price_vnd != null ? fmtVND(x.list_price_vnd) : "—"}
								</strong>
							</li>
						))}
					</ul>
				) : (
					<p className="sheet-empty">{copy.detail.noMatching}</p>
				)}
			</section>
			<p className="source-note">{copy.detail.sourceNote}</p>
		</div>
	);
}

function PromotionCard({
	promo: p,
	eligible,
	onOpen,
}: {
	promo: Promotion;
	eligible: number | null;
	onOpen: () => void;
}) {
	const { t } = useI18n();
	const copy = t.promotions;
	const days = daysBetween(p.starts_on, p.ends_on);
	return (
		<article className="catalog-card promo-card" data-status={p.status}>
			<div className="catalog-card-top">
				<div className="catalog-art promo-art">％</div>
				<div style={{ minWidth: 0, flex: 1 }}>
					<h2>{p.name}</h2>
					<div className="sku">{copy.code(p.promo_code)}</div>
				</div>
			</div>
			<div className="catalog-meta">
				<span className={STATUS_TAG[p.status]}>{copy.status[p.status]}</span>
				<span className="tag">{copy.types[p.type] ?? p.type}</span>
				<span className={p.stackable ? "tag blue" : "tag"}>
					{p.stackable ? copy.stackable : copy.notStackable}
				</span>
			</div>
			<div className="card-bottom">
				<div className="promo-value">{promoValue(p, copy)}</div>
				<div className="kv">
					<div>
						<label>{copy.validFrom}</label>
						<strong>{p.starts_on ?? "—"}</strong>
					</div>
					<div>
						<label>{copy.validUntil}</label>
						<strong>{p.ends_on ?? "—"}</strong>
					</div>
					<div>
						<label>{copy.minOrder}</label>
						<strong>
							{p.min_order_vnd ? fmtVND(p.min_order_vnd) : copy.noMinimum}
						</strong>
					</div>
					<div>
						<label>{copy.appliesTo}</label>
						<strong title={targetsText(p, copy)}>{targetsText(p, copy)}</strong>
					</div>
				</div>
				<div className="card-foot">
					<small style={{ color: "var(--muted)" }}>
						{[
							days ? copy.duration(days) : null,
							eligible !== null ? copy.eligibleCount(eligible) : null,
						]
							.filter(Boolean)
							.join(" · ")}
					</small>
					<button className="btn small" type="button" onClick={onOpen}>
						{copy.viewTerms}
					</button>
				</div>
			</div>
		</article>
	);
}

function PromotionSection({
	status,
	items,
	resetKey,
	render,
}: {
	status: PromotionStatus;
	items: Promotion[];
	resetKey: string;
	render: (p: Promotion) => React.ReactNode;
}) {
	const { t } = useI18n();
	const copy = t.promotions.sections;
	const anchor = useRef<HTMLDivElement>(null);
	const paged = usePaged(items, PAGE_SIZE, resetKey);
	return (
		<>
			<div
				className="policy-section-head catalog-section-head"
				data-section={status}
				ref={anchor}
			>
				<div>
					<h2>{copy[status]}</h2>
					<p className="sub">{copy[`${status}Sub`]}</p>
				</div>
				<span className={STATUS_TAG[status]}>{copy.count(items.length)}</span>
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

export function PromotionsView() {
	const { t } = useI18n();
	const copy = t.promotions;
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const [st, setSt] = useState<PromotionStatus | "All">("All");
	const [type, setType] = useState("All");
	const data = useApiPage<Promotion>(
		"/api/promotions?limit=100",
		undefined,
		CATALOG_MAX_AGE_MS,
	);
	const products = useApiPage<Product>(
		"/api/products?limit=100",
		undefined,
		CATALOG_MAX_AGE_MS,
	);
	const types = [...new Set(data.items.map((p) => p.type))];
	const list = data.items.filter(
		(p) =>
			(st === "All" || p.status === st) &&
			(type === "All" || p.type === type) &&
			[p.promo_code, p.name, p.type, copy.types[p.type], targetsText(p, copy)]
				.join(" ")
				.toLowerCase()
				.includes(q.toLowerCase()),
	);
	const countBy = (status: PromotionStatus) =>
		data.items.filter((p) => p.status === status).length;
	const render = (p: Promotion) => (
		<PromotionCard
			key={p.promo_code}
			promo={p}
			eligible={
				products.items.length
					? products.items.filter((x) => promoApplies(p, x)).length
					: null
			}
			onOpen={() =>
				w.openModal({
					title: p.name,
					confirmText: copy.closeDetails,
					wide: true,
					body: <PromotionDetail promo={p} products={products.items} />,
				})
			}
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
						label: copy.kpiTotal,
						value: data.items.length,
						note: copy.kpiTotalNote,
						icon: "tag",
					},
					{
						label: copy.status.active,
						value: countBy("active"),
						note: copy.kpiActiveNote,
						icon: "check",
					},
					{
						label: copy.status.upcoming,
						value: countBy("upcoming"),
						note: copy.kpiUpcomingNote,
						icon: "clock",
					},
					{
						label: copy.status.expired,
						value: countBy("expired"),
						note: copy.kpiExpiredNote,
						icon: "alert",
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
					value={st}
					onChange={(e) => setSt(e.target.value as PromotionStatus | "All")}
					aria-label={copy.statusAria}
				>
					<option value="All">{copy.allStatuses}</option>
					<option value="active">{copy.status.active}</option>
					<option value="upcoming">{copy.status.upcoming}</option>
					<option value="expired">{copy.status.expired}</option>
				</select>
				<select
					className="catalog-select"
					value={type}
					onChange={(e) => setType(e.target.value)}
					aria-label={copy.typeAria}
				>
					<option value="All">{copy.allTypes}</option>
					{types.map((value) => (
						<option key={value} value={value}>
							{copy.types[value] ?? value}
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
				SECTIONS.map((status) => {
					const items = list.filter((p) => p.status === status);
					if (!items.length) return null;
					return (
						<PromotionSection
							key={status}
							status={status}
							items={items}
							resetKey={[q, st, type].join("|")}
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
