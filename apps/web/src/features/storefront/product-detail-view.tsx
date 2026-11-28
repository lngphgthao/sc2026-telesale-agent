"use client";

import Link from "next/link";
import { useState } from "react";
import { ProductImage } from "@/features/catalog/product-image";
import type { LoginCustomerChannel } from "@/features/authentication/portal/types";
import { fmtVND } from "@/lib/api/api-data";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import type { Product } from "@/types/api";
import { ChannelMark } from "./channel-badge";
import { CATEGORY_SLUG, industryOf } from "./industries";
import { ProductTile, useCatalogProducts, useStockState } from "./products-view";
import { useOpenChat } from "./storefront-shell";
import { variantForColor, variantPrice } from "./product-variants";

const REACH: LoginCustomerChannel[] = ["Zalo", "Facebook", "Phone"];

/**
 * One product: photo, price, stock, warranty, options, the ways to ask about it, and others from
 * the same group. The backend has no single-product endpoint, so it reads the catalog.
 */
export function ProductDetailView({ sku, initialProducts }: { sku: string; initialProducts: Product[] | null }) {
	const { t } = useI18n();
	const { products, loading, error } = useCatalogProducts(initialProducts);
	const catalog = products ?? [];
	const product = catalog.find((item) => item.sku === sku);

	if (!products) {
		return (
			<p className="sub pt-10" role={error ? "alert" : "status"}>
				{loading ? t.common.loading : t.storefront.products.unavailable}
			</p>
		);
	}
	if (!product) {
		return (
			<div className="mt-10 rounded-card border border-edge bg-panel p-10 text-center shadow-glass">
				<p className="m-0 text-muted">{t.storefront.product.notFound}</p>
				<Link href="/products" className="btn mt-4 h-10 justify-center px-4">
					{t.storefront.product.backToCatalog}
				</Link>
			</div>
		);
	}
	const industry = industryOf(product.category);
	const related = catalog
		.filter((item) => item.sku !== product.sku && !item.discontinued && industryOf(item.category) === industry)
		.slice(0, 4);
	return <ProductDetail key={product.sku} product={product} related={related} />;
}

function ProductDetail({ product, related }: { product: Product; related: Product[] }) {
	const { t } = useI18n();
	const copy = t.storefront.product;
	const openChat = useOpenChat();
	const [variantSku, setVariantSku] = useState<string | undefined>(() =>
		(product.variants.find((variant) => variant.stock > 0) ?? product.variants[0])?.variant_sku,
	);
	const selected = product.variants.find((variant) => variant.variant_sku === variantSku)
		?? product.variants.find((variant) => variant.stock > 0) ?? product.variants[0];
	const stock = useStockState(selected ? { ...product, stock: selected.stock, in_stock: selected.stock > 0 } : product);
	const price = variantPrice(product.list_price_vnd, selected);
	const colors = [...new Set(product.variants.flatMap((variant) => variant.color ? [variant.color] : []))];
	const sizes = [...new Set(product.variants.flatMap((variant) => variant.size ? [variant.size] : []))];
	const industry = industryOf(product.category);

	return (
		<>
			<nav aria-label={copy.breadcrumbAria} className="pt-7 text-[13px] text-muted">
				<ol className="m-0 flex list-none flex-wrap items-center gap-1.5 p-0">
					<li>
						<Link href="/products" className="text-muted no-underline hover:text-ink">
							{t.storefront.nav.products}
						</Link>
					</li>
					{industry && (
						<li className="before:mr-1.5 before:content-['/']">
							<Link href={`/products?category=${CATEGORY_SLUG[industry]}`} className="text-muted no-underline hover:text-ink">
								{t.products.industries[industry]}
							</Link>
						</li>
					)}
					<li className="truncate text-ink before:mr-1.5 before:text-muted before:content-['/']" aria-current="page">
						{product.name}
					</li>
				</ol>
			</nav>

			<article className="mt-5 grid items-start gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
				<ProductImage
					product={product}
					color={selected?.color}
					priority
					className="aspect-square size-auto w-full rounded-card border border-edge text-7xl shadow-glass"
				/>

				<div className="grid gap-5">
					<div>
						<span className="text-[13px] font-medium text-muted">{product.brand}</span>
						<h1 className="m-0 mt-1 font-display text-[clamp(28px,3.4vw,40px)] leading-[1.08] font-semibold tracking-[-0.035em] text-balance text-ink">
							{product.name}
						</h1>
						<p className="m-0 mt-2 text-xs text-faint">
							{copy.sku}: {product.sku}
						</p>
					</div>

					<div className="flex flex-wrap items-end gap-x-5 gap-y-2">
						<b className="font-display text-[34px] leading-none font-semibold tracking-[-0.03em] text-ink tabular-nums">
							{price != null ? fmtVND(price) : t.storefront.products.priceOnRequest}
						</b>
						<span className={`inline-flex items-center gap-1.5 text-sm font-semibold before:size-2 before:rounded-full before:bg-current ${stock.tone}`}>
							{product.discontinued ? copy.discontinued : stock.label}
						</span>
					</div>

					{/* null means the catalog does not say; only 0 means "no warranty". */}
					{product.warranty_months != null && (
						<p className="m-0 inline-flex items-center gap-2 text-sm text-body [&_.ico]:size-4 [&_.ico]:text-ngoc-ink">
							<Icon name="check" />
							{product.warranty_months > 0 ? copy.warranty(product.warranty_months) : copy.noWarranty}
						</p>
					)}

					{product.discontinued && product.successor_sku && (
						<Link href={`/products/${encodeURIComponent(product.successor_sku)}`} className="btn h-10 w-fit justify-center px-4">
							{copy.successor}
							<Icon name="arrow" />
						</Link>
					)}

					{product.variants.length > 0 && (
						<div className="grid gap-4">
							{colors.length > 0 && (
								<fieldset className="m-0 min-w-0 border-0 p-0">
									<legend className="mb-2 text-[13px] font-semibold text-ink">{copy.color}</legend>
									<div className="flex flex-wrap gap-2">
										{colors.map((color) => (
											<button
												key={color}
												type="button"
												aria-pressed={selected?.color === color}
												onClick={() => setVariantSku(variantForColor(product.variants, color, selected?.size)?.variant_sku)}
												className={`min-h-11 rounded-[14px] border px-4 py-2 text-sm font-semibold transition-colors ${selected?.color === color ? "border-ngoc-ink bg-hov text-ngoc-ink ring-1 ring-ngoc-ink" : "border-edge bg-hov text-ink hover:bg-pop"}`}
											>
												{copy.colorNames[color as keyof typeof copy.colorNames] ?? color}
											</button>
										))}
									</div>
								</fieldset>
							)}
							{sizes.length > 0 && (
								<fieldset className="m-0 min-w-0 border-0 p-0">
									<legend className="mb-2 text-[13px] font-semibold text-ink">{copy.size}</legend>
									<div className="flex flex-wrap gap-2">
										{sizes.map((size) => {
											const variant = product.variants.find((item) => item.size === size && item.color === selected?.color);
											return (
												<button
													key={size}
													type="button"
													disabled={!variant}
													aria-pressed={selected?.size === size}
													onClick={() => setVariantSku(variant?.variant_sku)}
													className={`min-h-11 min-w-11 rounded-[14px] border px-3 py-2 text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-40 ${selected?.size === size ? "border-ngoc-ink bg-hov text-ngoc-ink ring-1 ring-ngoc-ink" : "border-edge bg-hov text-ink hover:bg-pop"}`}
												>
													<b className="font-semibold">{size}</b>
													{variant && variant.price_delta_vnd > 0 && <span className="ml-2 text-xs">{copy.priceDelta(fmtVND(variant.price_delta_vnd))}</span>}
													{variant && variant.stock <= 0 && <span className="mt-1 block text-xs">{copy.variantStock(variant.stock)}</span>}
												</button>
											);
										})}
									</div>
								</fieldset>
							)}
							{!colors.length && !sizes.length && (
								<div className="flex flex-wrap gap-2" role="group" aria-label={copy.variants}>
									{product.variants.map((variant) => (
										<button key={variant.variant_sku} type="button" aria-pressed={selected === variant} onClick={() => setVariantSku(variant.variant_sku)} className="btn min-h-11 px-3">
											{variant.variant_sku}
										</button>
									))}
								</div>
							)}
							{selected && (
								<div aria-live="polite" aria-atomic="true" className="grid gap-1 text-sm text-muted">
									<p className="m-0">{copy.variantStock(selected.stock)}</p>
									{selected.price_delta_vnd > 0 && (
										<p className="m-0 font-medium text-ngoc-ink">{copy.surcharge(fmtVND(selected.price_delta_vnd))}</p>
									)}
								</div>
							)}
						</div>
					)}

					<div className="grid gap-3 rounded-card border border-edge bg-panel p-4 shadow-glass">
						<button
							type="button"
							className="btn primary h-12 w-full justify-center text-[15px]"
							onClick={() => openChat({ sku: product.sku })}
						>
							<Icon name="chat" />
							{copy.ask}
						</button>
						<div className="flex flex-wrap items-center gap-2 text-[13px] text-muted">
							<span className="w-full">{copy.orVia}</span>
							{REACH.map((channel) => (
								<button
									key={channel}
									type="button"
									className="inline-flex h-10 flex-1 items-center justify-center gap-2 rounded-full border border-edge bg-hov px-3 text-[13px] font-semibold text-ink hover:bg-pop"
									onClick={() => openChat({ channel, sku: product.sku })}
								>
									<ChannelMark channel={channel} />
									{channel === "Phone" ? t.storefront.home.hotline : t.channels[channel].label}
								</button>
							))}
						</div>
					</div>

					<ul className="m-0 grid list-none gap-2 p-0 sm:grid-cols-3">
						{copy.perks.map((perk) => (
							<li key={perk.title}>
								<Link
									href={`/policies#${perk.anchor}`}
									className="block h-full rounded-[18px] border border-edge bg-hov p-3 text-ink no-underline hover:bg-pop"
								>
									<b className="block text-[13px] font-semibold">{perk.title}</b>
									<span className="mt-1 block text-xs text-muted">{perk.body}</span>
								</Link>
							</li>
						))}
					</ul>
				</div>
			</article>

			{related.length > 0 && (
				<section className="pt-14">
					<h2 className="m-0 mb-5 font-display text-[clamp(22px,2.4vw,28px)] font-semibold tracking-[-0.03em] text-ink">
						{copy.related}
					</h2>
					<ul className="m-0 grid list-none grid-cols-2 gap-3 p-0 sm:gap-[18px] lg:grid-cols-4">
						{related.map((item) => (
							<ProductTile key={item.sku} product={item} />
						))}
					</ul>
				</section>
			)}
		</>
	);
}
