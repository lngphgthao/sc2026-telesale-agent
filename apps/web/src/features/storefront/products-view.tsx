"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { ProductImage } from "@/features/catalog/product-image";
import { fmtVND, useApiResource } from "@/lib/api/api-data";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import type { Product, ProductsPage } from "@/types/api";
import { CATEGORY_SLUG, INDUSTRIES, type Industry } from "./industries";
import { useOpenChat } from "./storefront-shell";

const CATALOG_URL = "/api/products?limit=100";
const CATALOG_MAX_AGE_MS = 5 * 60 * 1000;

/** Products from the server render; the browser only fetches when the server could not. */
export function useCatalogProducts(initial: Product[] | null) {
	const page = useApiResource<ProductsPage>(initial ? null : CATALOG_URL, undefined, CATALOG_MAX_AGE_MS);
	return {
		products: initial ?? page.data?.data ?? null,
		loading: !initial && !page.data && !page.error,
		error: !initial && !page.data && Boolean(page.error),
	};
}

/** The public catalog: filter by product group, search, and ask the assistant about any product. */
export function ProductsView({ initialIndustry, initialProducts }: { initialIndustry?: Industry; initialProducts: Product[] | null }) {
	const { t } = useI18n();
	const copy = t.storefront.products;
	const catalog = useCatalogProducts(initialProducts);
	const [industry, setIndustry] = useState<Industry | "all">(initialIndustry ?? "all");
	const [query, setQuery] = useState("");

	const products = useMemo(() => {
		const needle = query.trim().toLocaleLowerCase();
		return (catalog.products ?? [])
			.filter((p) => !p.discontinued)
			.filter((p) => industry === "all" || (p.category ?? "").startsWith(industry))
			.filter((p) => !needle || `${p.name} ${p.brand ?? ""}`.toLocaleLowerCase().includes(needle));
	}, [catalog.products, industry, query]);

	const choose = (next: Industry | "all") => {
		setIndustry(next);
		const url = new URL(window.location.href);
		if (next === "all") url.searchParams.delete("category");
		else url.searchParams.set("category", CATEGORY_SLUG[next]);
		window.history.replaceState(window.history.state, "", url);
	};

	return (
		<>
			<div className="pt-9 pb-2">
				<h1 className="m-0 font-display text-[clamp(32px,4vw,44px)] leading-[1.05] font-semibold tracking-[-0.04em] text-ink">
					{copy.title}
				</h1>
				<p className="m-0 mt-2.5 max-w-[62ch] text-[15.5px] text-body">{copy.lede}</p>
			</div>

			<div className="mt-5 mb-[18px] flex flex-wrap items-center gap-2.5">
				<div className="flex flex-wrap gap-1.5" role="group" aria-label={copy.filterAria}>
					{(["all", ...INDUSTRIES] as const).map((key) => (
						<button
							key={key}
							type="button"
							aria-pressed={industry === key}
							onClick={() => choose(key)}
							className={`h-9 rounded-full border-0 px-4 text-[12.5px] font-semibold transition-colors ${
								industry === key
									? "bg-[image:var(--grad)] text-white shadow-glow"
									: "bg-sunk text-muted hover:text-ink"
							}`}
						>
							{key === "all" ? copy.all : t.products.industries[key]}
						</button>
					))}
				</div>
				<label className="relative ml-auto block max-md:ml-0 max-md:w-full">
					<span className="sr-only">{copy.search}</span>
					<span className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-muted [&_.ico]:size-4">
						<Icon name="search" />
					</span>
					<input
						type="search"
						value={query}
						onChange={(event) => setQuery(event.target.value)}
						placeholder={copy.search}
						className="h-10 w-[280px] rounded-full border border-line-strong bg-hov pr-4 pl-10 text-[13.5px] text-ink focus:border-cham-800 focus:bg-pop max-md:w-full"
					/>
				</label>
			</div>

			{catalog.error && (
				<div className="banner" role="alert">
					{copy.unavailable}
				</div>
			)}
			{catalog.loading && <p className="sub">{t.common.loading}</p>}
			{catalog.products && products.length === 0 && (
				<p className="rounded-card border border-edge bg-panel p-10 text-center text-muted shadow-glass">{copy.empty}</p>
			)}

			<ul className="m-0 grid list-none grid-cols-2 gap-3 p-0 sm:gap-[18px] lg:grid-cols-3 xl:grid-cols-4">
				{products.map((product, index) => (
					<ProductTile key={product.sku} product={product} priority={index < 4} />
				))}
			</ul>
		</>
	);
}

/** Stock wording and tone shared by the tiles and the product page. */
export function useStockState(product: Product) {
	const { t } = useI18n();
	const copy = t.storefront.products;
	if (!product.in_stock) return { label: copy.outOfStock, tone: "text-red-ink" };
	if (product.stock <= 5) return { label: copy.lowStock, tone: "text-dong-ink" };
	return { label: copy.inStock, tone: "text-ngoc-ink" };
}

/** Catalog card; the photo and name open the product page. */
export function ProductTile({ product, priority = false }: { product: Product; priority?: boolean }) {
	const { t } = useI18n();
	const copy = t.storefront.products;
	const openChat = useOpenChat();
	const stock = useStockState(product);
	const href = `/products/${encodeURIComponent(product.sku)}`;
	return (
		<li className="flex flex-col overflow-hidden rounded-card border border-edge bg-panel shadow-glass transition-[translate,box-shadow] duration-300 ease-out-expo hover:-translate-y-[3px] hover:shadow-lift">
			<Link href={href} tabIndex={-1} aria-hidden="true" className="block">
				<ProductImage product={product} priority={priority} className="aspect-square size-auto w-full rounded-none border-0 text-5xl" />
			</Link>
			<div className="flex flex-1 flex-col gap-1.5 px-4 pt-3.5 pb-4">
				<span className="text-xs font-medium text-muted">{product.brand}</span>
				<h2 className="m-0 line-clamp-2 min-h-[2.7em] text-[14.5px] leading-snug font-semibold text-ink">
					<Link href={href} className="text-ink no-underline hover:text-link">
						{product.name}
					</Link>
				</h2>
				<div className="mt-auto flex items-end justify-between gap-2 pt-1">
					<b className="font-display text-lg leading-none font-semibold tracking-[-0.02em] text-ink tabular-nums">
						{product.list_price_vnd != null ? fmtVND(product.list_price_vnd) : copy.priceOnRequest}
					</b>
					<span className={`inline-flex items-center gap-1.5 text-xs font-semibold before:size-1.5 before:rounded-full before:bg-current ${stock.tone}`}>
						{stock.label}
					</span>
				</div>
				<button
					type="button"
					className="btn small mt-2 h-9 w-full justify-center"
					onClick={() => openChat({ sku: product.sku })}
				>
					<Icon name="chat" />
					{copy.ask}
				</button>
			</div>
		</li>
	);
}
