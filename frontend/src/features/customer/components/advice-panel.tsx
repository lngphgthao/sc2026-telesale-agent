"use client";

import { memo, useEffect, useRef, useState } from "react";
import { fmtVND, getCached, useApiResource } from "@/lib/api-data";
import type { CustomerChannel } from "@/features/portal/types";
import { useI18n } from "@/lib/i18n/provider";
import type {
	CallBriefSummary,
	CustomerResponse,
	CustomerSummary,
	MemoryEvent,
	Product,
	ProductsPage,
} from "@/types/api";

const CATALOG_MAX_AGE_MS = 5 * 60 * 1000;
const FACT_KINDS = new Set<MemoryEvent["kind"]>([
	"fact_set",
	"fact_superseded",
	"fact_deleted",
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

/** Active profile facts; refetched whenever the live stream reports a fact change. */
function useProfileFacts(customerId: string | null, factEvents: number) {
	const profile = useApiResource<CustomerResponse>(
		customerId ? `/api/customers/${encodeURIComponent(customerId)}` : null,
	);
	const { reload } = profile;
	const seenRef = useRef(factEvents);
	useEffect(() => {
		if (seenRef.current === factEvents) return;
		seenRef.current = factEvents;
		reload();
	}, [factEvents, reload]);
	return profile.data?.profile_facts ?? [];
}

function clip(text: string, max = 140) {
	return text.length > max ? `${text.slice(0, max)}…` : text;
}

export const AdvicePanel = memo(function AdvicePanel({
	channel,
	identity,
	customer,
	customerName,
	callBrief,
	memoryEvents,
}: {
	channel: CustomerChannel;
	identity: string;
	customer: CustomerSummary | null;
	customerName: string;
	callBrief: CallBriefSummary | null;
	memoryEvents: MemoryEvent[];
}) {
	const { t } = useI18n();
	const copy = t.customer.advice;
	const phoneChannel = channel === "Phone";
	const catalog = useCatalog();
	const factEvents = memoryEvents.filter((event) =>
		FACT_KINDS.has(event.kind),
	).length;
	const facts = useProfileFacts(customer?.customer_id ?? null, factEvents);

	const factValue = (key: string, value: unknown) => {
		if (typeof value === "boolean") return value ? copy.yes : copy.no;
		if (typeof value === "number") {
			if (key.endsWith("_vnd")) return fmtVND(value);
			if (key.endsWith("_m2")) return `${value} m²`;
			return String(value);
		}
		if (typeof value === "string") return value;
		if (Array.isArray(value) && value.every((item) => typeof item === "string"))
			return value.join(", ");
		return "";
	};
	const rows = [
		{ label: copy.name, value: customer?.name || customerName },
		{ label: t.channels[channel].identityLabel, value: identity },
		// The phone login already shows the number as its identity.
		{
			label: copy.phone,
			value: phoneChannel ? "" : (customer?.phone_masked ?? ""),
		},
		...facts
			.filter(
				(fact) => !fact.key.startsWith("_") && fact.key !== "privacy_deletion",
			)
			.map((fact) => ({
				label: copy.factLabels[fact.key] ?? fact.key.replace(/_/g, " "),
				value: factValue(fact.key, fact.value),
			})),
	].filter((row) => row.value);
	const pastSessions = (callBrief?.recent_sessions ?? [])
		.map((session) => session.summary.trim())
		.filter(Boolean)
		.slice(0, 2);

	const advised = callBrief?.products_advised ?? [];
	const advisedSkus = new Set(advised.map((item) => item.sku));
	const products = catalog.filter((product) => advisedSkus.has(product.sku));
	// The same sku/promo can be advised in several sessions; show it once, with its latest status.
	const promos = [
		...new Map(
			advised
				.filter((item) => item.promo_code)
				.map((item) => [`${item.sku}-${item.promo_code}`, item] as const),
		).values(),
	];
	return (
		<aside className="demo-sidebar" aria-label={copy.aria}>
			<div className="demo-card memory-card">
				<div className="eyebrow">{copy.remembering}</div>
				<dl className="memory-facts">
					{rows.map((row) => (
						<div key={row.label}>
							<dt>{row.label}</dt>
							<dd>{clip(row.value, 60)}</dd>
						</div>
					))}
				</dl>
				{pastSessions.length > 0 && (
					<>
						<div className="memory-subtitle">{copy.pastSessions}</div>
						{pastSessions.map((summary) => (
							<p className="memory-past" key={summary}>
								{clip(summary)}
							</p>
						))}
					</>
				)}
			</div>
			<div className="demo-card">
				<h3>{copy.advisedTitle}</h3>
				{products.length ? (
					products.slice(0, 3).map((product) => (
						<div className="demo-product" key={product.sku}>
							<div className="product-art" aria-hidden="true">
								▤
							</div>
							<div>
								<strong>{product.name}</strong>
								<small>
									{product.list_price_vnd
										? `${fmtVND(product.list_price_vnd)} ${copy.listPrice}`
										: product.category}
								</small>
							</div>
						</div>
					))
				) : (
					<div className="promo-note">{copy.noProducts}</div>
				)}
			</div>
			<div className="demo-card">
				<h3>{copy.promosTitle}</h3>
				{promos.length ? (
					promos.map((item) => {
						const status =
							item.promo_still_active === false
								? copy.promoExpired
								: item.promo_still_active
									? copy.promoActive
									: "";
						return (
							<div
								className="demo-product"
								key={`${item.sku}-${item.promo_code}`}
							>
								<div className="product-art" aria-hidden="true">
									%
								</div>
								<div>
									<strong>{item.promo_code}</strong>
									<small>
										{item.sku}
										{status ? ` · ${status}` : ""}
									</small>
								</div>
							</div>
						);
					})
				) : (
					<div className="promo-note">{copy.noPromos}</div>
				)}
			</div>
		</aside>
	);
});
