"use client";

import { useEffect, useState } from "react";
import { ProductImage } from "@/features/catalog/product-image";
import { fmtVND } from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { Product } from "@/types/api";
import type { CustomerTurn } from "../types";

/**
 * Pins each product the assistant advises to the reply where it first appeared in the brief.
 * After a reload every advised product lands on the latest reply: the brief carries no turn.
 */
export function useAdvisedByTurn(advised: string[], turns: CustomerTurn[]) {
	const [byTurn, setByTurn] = useState<Record<string, string>>({});
	const lastReply = [...turns]
		.reverse()
		.find((turn) => turn.from === "assistant" && !turn.pending && !turn.isError)?.id;
	useEffect(() => {
		if (!lastReply) return;
		setByTurn((previous) => {
			const fresh = advised.filter((sku) => !(sku in previous));
			if (!fresh.length) return previous;
			const next = { ...previous };
			for (const sku of fresh) next[sku] = lastReply;
			return next;
		});
	}, [advised, lastReply]);
	return (turnId: string) =>
		Object.entries(byTurn)
			.filter(([, id]) => id === turnId)
			.map(([sku]) => sku);
}

/** Compact product cards under an assistant reply. Display only: there is no ordering API yet. */
export function AdvisedProducts({ skus, catalog }: { skus: string[]; catalog: Product[] }) {
	const { t } = useI18n();
	const copy = t.customer.productCard;
	const products = skus
		.map((sku) => catalog.find((product) => product.sku === sku))
		.filter((product): product is Product => Boolean(product));
	if (!products.length) return null;
	return (
		<ul className="m-0 mt-2 grid max-w-[460px] list-none gap-2 p-0" aria-label={copy.aria}>
			{products.map((product) => {
				const state = product.discontinued
					? { label: copy.discontinued, tone: "text-faint" }
					: product.in_stock
						? { label: copy.inStock, tone: "text-(--ngoc-ink)" }
						: { label: copy.outOfStock, tone: "text-(--red-ink)" };
				return (
					<li
						key={product.sku}
						className="flex items-center gap-3 rounded-[16px] border border-line bg-pop p-2.5 pr-3.5 shadow-[0_1px_2px_rgba(10,16,60,0.05)]"
					>
						<ProductImage product={product} className="size-14 rounded-[12px] text-xl" />
						<div className="min-w-0 flex-1">
							<strong className="block truncate text-sm font-semibold text-ink">
								{product.name}
							</strong>
							<span className="mt-0.5 flex flex-wrap items-baseline gap-x-2 text-xs">
								{product.list_price_vnd != null && (
									<span className="font-semibold text-link">
										{fmtVND(product.list_price_vnd)}
									</span>
								)}
								<span className={state.tone}>{state.label}</span>
							</span>
						</div>
					</li>
				);
			})}
		</ul>
	);
}
