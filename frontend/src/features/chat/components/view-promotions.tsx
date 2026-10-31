"use client";
import { useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { DataStatus, LoadMore, fmtVND, useApiPage } from "@/lib/api-data";
import type { Product, Promotion, PromotionStatus } from "@/types/api";

export function promoApplies(promo: Promotion, product: Pick<Product, "sku" | "category">) {
	return promo.targets.some(
		(t) =>
			t.target_type === "all" ||
			(t.target_type === "sku" && t.target_value === product.sku) ||
			(t.target_type === "category" &&
				!!product.category &&
				(product.category === t.target_value || product.category.startsWith(`${t.target_value}/`))),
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

const STATUS_LABELS: Record<PromotionStatus, string> = { active: "Active", upcoming: "Upcoming", expired: "Expired" };

export function PromotionsView() {
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const [st, setSt] = useState<PromotionStatus | "All">("All");
	const data = useApiPage<Promotion>(`/api/promotions?limit=100${st === "All" ? "" : `&status=${st}`}`);
	const products = useApiPage<Product>("/api/products?limit=100");
	const list = data.items.filter((p) =>
		[p.promo_code, p.name, p.type].join(" ").toLowerCase().includes(q.toLowerCase()),
	);
	return (
		<div>
			<div className="mb-4 flex items-start justify-between">
				<div>
					<div className="text-[11px] font-extrabold uppercase text-[#3859d7]">
						Offers & eligibility
					</div>
					<h1 className="text-[25px] font-bold">Promotions</h1>
					<p className="text-[13px] text-[#6b7788]">
						Status as of the call date. Check conditions with the pricing tool before quoting a discount.
					</p>
				</div>
			</div>
			<div className="mb-4 grid grid-cols-1 gap-2.5 rounded-[13px] border bg-white p-3 sm:grid-cols-[minmax(0,1fr)_200px_200px]">
				<input
					value={q}
					onChange={(e) => setQ(e.target.value)}
					placeholder="Search name, code, type…"
					className="rounded-[9px] border bg-[#fbfcfe] p-2.5 outline-none"
				/>
				<select
					value={st}
					onChange={(e) => setSt(e.target.value as PromotionStatus | "All")}
					className="rounded-[9px] border bg-[#fbfcfe] p-2.5"
				>
					<option value="All">All statuses</option>
					<option value="active">Active</option>
					<option value="upcoming">Upcoming</option>
					<option value="expired">Expired</option>
				</select>
				<div className="rounded-[9px] border bg-[#fbfcfe] p-2.5 text-xs text-[#6b7788]">
					{list.length} offers
				</div>
			</div>
			<DataStatus loading={data.loading && !data.items.length} error={data.error} empty={!data.loading && !list.length} />
			<div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
				{list.map((p) => (
					<article
						key={p.promo_code}
						className="flex flex-col gap-3 rounded-[15px] border bg-white p-4"
					>
						<div className="flex gap-3">
							<div className="grid h-[58px] w-[58px] place-items-center rounded-[14px] bg-[#fff8ee] text-[28px] text-[#a9660a]">
								%
							</div>
							<div>
								<h2 className="text-[15px] font-semibold">{p.name}</h2>
								<div className="mt-1 text-[10px] text-[#8993a2]">
									{p.promo_code} · {p.type}
								</div>
								<div className="mt-2">
									<span
										className={`rounded-md px-2 py-1 text-[10px] font-bold ${p.status === "active" ? "bg-[#e7f7ee] text-[#148052]" : p.status === "upcoming" ? "bg-[#edf1ff] text-[#455bca]" : "bg-[#f1f4f8]"}`}
									>
										{STATUS_LABELS[p.status]}
									</span>
								</div>
							</div>
						</div>
						<div className="text-[23px] font-extrabold text-[#a9660a]">
							{promoValue(p)}
						</div>
						<div className="mt-auto flex items-center justify-between border-t pt-2.5">
							<small className="text-[#6b7788]">
								{p.starts_on ?? "—"} → {p.ends_on ?? "—"}
							</small>
							<button
								type="button"
								className="rounded-lg border px-2 py-1.5 text-xs font-semibold"
								onClick={() => {
									const linked = products.items.filter((x) => promoApplies(p, x));
									w.openModal({
										title: p.name,
										confirmText: "Close",
										body: (
											<div className="text-xs">
												<p>Min order: {p.min_order_vnd ? fmtVND(p.min_order_vnd) : "none"}</p>
												<p className="mt-1">Stackable: {p.stackable ? "yes" : "no"}</p>
												<p className="mt-1">
													Applies to:{" "}
													{p.targets.map((t) => (t.target_type === "all" ? "all products" : t.target_value)).join(", ") || "—"}
												</p>
												<p className="mt-2">
													Products: {linked.map((x) => x.name).join(", ") || "—"}
												</p>
											</div>
										),
									});
								}}
							>
								View terms ↗
							</button>
						</div>
					</article>
				))}
			</div>
			<LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
		</div>
	);
}
