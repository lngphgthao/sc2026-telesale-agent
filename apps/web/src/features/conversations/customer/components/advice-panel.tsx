"use client";

import { memo, useEffect, useRef, useState } from "react";
import { fmtVND, getCached, useApiResource } from "@/lib/api/api-data";
import { factLabel, factSources, factValue, isPublicFact } from "@/lib/facts";
import { ProductImage } from "@/features/catalog/product-image";
import type { CustomerChannel } from "@/features/authentication/portal/types";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import type {
	CallBriefSummary,
	CustomerResponse,
	CustomerSummary,
	MemoryEvent,
	Product,
	ProductsPage,
} from "@/types/api";

const CATALOG_MAX_AGE_MS = 5 * 60 * 1000;

/* Advice sidebar styling, shared by its three cards. ``--platform`` is the channel colour set on
   the page (Zalo blue, Facebook indigo, …) by the customer shell. */
const CARD = "rounded-[24px] border border-edge bg-panel p-[18px] shadow-glass";
const CARD_TITLE =
	"mt-0.5 mb-3.5 font-display text-base leading-[1.3] font-semibold tracking-[-0.015em]";
const ITEM =
	"mb-3 flex items-center gap-[13px] rounded-[18px] border border-line bg-[linear-gradient(135deg,var(--platform-soft),transparent_80%)] p-3";
const ITEM_ART =
	"grid size-[60px] shrink-0 place-items-center rounded-[18px] bg-pop text-(--platform) shadow-[inset_0_1px_0_var(--hi)] [&_.ico]:size-6";
const ITEM_META = "mt-[3px] block text-[12.5px] text-muted";
const NOTE =
	"rounded-[12px] border-[1.5px] border-dashed border-[color-mix(in_srgb,var(--platform)_50%,transparent)] bg-(--platform-soft) px-3.5 py-3 text-[13px] leading-[1.55] text-(--platform)";
const FACT_KINDS = new Set<MemoryEvent["kind"]>([
	"fact_set",
	"fact_superseded",
	"fact_deleted",
]);

/** Product catalog for the customer page; shared through the API cache, so callers share one request. */
export function useCatalog() {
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
	currentProductSku,
	memoryEvents,
}: {
	channel: CustomerChannel;
	identity: string;
	customer: CustomerSummary | null;
	customerName: string;
	callBrief: CallBriefSummary | null;
	currentProductSku?: string | null;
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

	// Facts written during this conversation, newest per key: they get the live highlight.
	const fresh = factSources(memoryEvents);
	const rows = [
		{ key: "name", label: copy.name, value: customer?.name || customerName },
		{ key: "identity", label: t.channels[channel].identityLabel, value: identity },
		// The phone login already shows the number as its identity.
		{
			key: "phone",
			label: copy.phone,
			value: phoneChannel ? "" : (customer?.phone_masked ?? ""),
		},
		...facts
			.filter((fact) => isPublicFact(fact.key))
			.map((fact) => ({
				key: fact.key,
				label: factLabel(fact.key, copy),
				value: factValue(fact.key, fact.value, copy),
			})),
	].filter((row) => row.value);
	const pastSessions = (callBrief?.recent_sessions ?? [])
		.map((session) => session.summary.trim())
		.filter(Boolean)
		.slice(0, 2);

	const advised = callBrief?.products_advised ?? [];
	const advisedSkus = new Set(advised.map((item) => item.sku));
	const current = currentProductSku
		? catalog.find((product) => product.sku === currentProductSku)
		: undefined;
	// The product being discussed now leads the list, even when it was never "advised".
	const products = [
		...(current ? [current] : []),
		...catalog.filter(
			(product) => advisedSkus.has(product.sku) && product.sku !== current?.sku,
		),
	];
	// The same sku/promo can be advised in several sessions; show it once, with its latest status.
	const promos = [
		...new Map(
			advised
				.filter((item) => item.promo_code)
				.map((item) => [`${item.sku}-${item.promo_code}`, item] as const),
		).values(),
	];
	return (
		<aside
			className="grid gap-4 max-[850px]:grid-cols-2 max-[520px]:grid-cols-1 min-[851px]:sticky min-[851px]:top-[86px]"
			aria-label={copy.aria}
		>
			<div className={CARD}>
				<div className="mb-3 flex items-center gap-2 text-[12.5px] font-semibold text-ink">
					<span
						aria-hidden="true"
						className="size-2 rounded-full bg-(--platform) animate-[ping3_2.4s_ease-out_infinite]"
					/>
					{copy.remembering}
				</div>
				<dl className="m-0 grid gap-2">
					{rows.map((row) => {
						const event = fresh.get(row.key);
						const previous =
							event?.kind === "fact_superseded"
								? factValue(row.key, event.previous_value, copy)
								: "";
						return (
							<div
								key={row.key}
								className="flex justify-between gap-3 border-b border-line pb-2 text-[13px] last:border-b-0 last:pb-0"
							>
								<dt className="flex shrink-0 flex-col gap-0.5 text-muted">
									{row.label}
									{event && (
										<small className="just-noted">
											{copy.justRemembered(event.turn_number)}
										</small>
									)}
								</dt>
								<dd className="m-0 text-right font-semibold [overflow-wrap:anywhere]">
									{previous && previous !== row.value && (
										<>
											<s className="was">
												<span className="sr-only">{copy.previously}: </span>
												{clip(previous, 40)}
											</s>{" "}
										</>
									)}
									{event ? (
										<mark className="said" key={event.event_id}>
											{clip(row.value, 60)}
										</mark>
									) : (
										clip(row.value, 60)
									)}
								</dd>
							</div>
						);
					})}
				</dl>
				{pastSessions.length > 0 && (
					<>
						<div className="mt-3.5 mb-1.5 text-xs font-semibold text-muted">
							{copy.pastSessions}
						</div>
						{pastSessions.map((summary) => (
							<p
								className="mb-2 text-[13px] leading-normal [overflow-wrap:anywhere]"
								key={summary}
							>
								{clip(summary)}
							</p>
						))}
					</>
				)}
			</div>
			<div className={CARD}>
				<h3 className={CARD_TITLE}>{copy.advisedTitle}</h3>
				{products.length ? (
					products.slice(0, 3).map((product) => (
						<div
							className={ITEM}
							key={product.sku}
							data-current={product.sku === current?.sku ? "true" : undefined}
						>
							<ProductImage
								product={product}
								className="size-[60px] rounded-[18px] border-0"
							/>
							<div className="min-w-0">
								<strong className="block">{product.name}</strong>
								{product.sku === current?.sku && (
									<span className="current-product-tag">{copy.currentProduct}</span>
								)}
								<small className={ITEM_META}>
									{product.list_price_vnd
										? `${fmtVND(product.list_price_vnd)} ${copy.listPrice}`
										: product.category}
								</small>
							</div>
						</div>
					))
				) : (
					<div className={NOTE}>{copy.noProducts}</div>
				)}
			</div>
			<div className={CARD}>
				<h3 className={CARD_TITLE}>{copy.promosTitle}</h3>
				{promos.length ? (
					promos.map((item) => {
						const status =
							item.promo_still_active === false
								? copy.promoExpired
								: item.promo_still_active
									? copy.promoActive
									: "";
						return (
							<div className={ITEM} key={`${item.sku}-${item.promo_code}`}>
								<div className={ITEM_ART} aria-hidden="true">
									<Icon name="tag" />
								</div>
								<div>
									<strong className="block">{item.promo_code}</strong>
									<small className={ITEM_META}>
										{item.sku}
										{status ? ` · ${status}` : ""}
									</small>
								</div>
							</div>
						);
					})
				) : (
					<div className={NOTE}>{copy.noPromos}</div>
				)}
			</div>
		</aside>
	);
});
