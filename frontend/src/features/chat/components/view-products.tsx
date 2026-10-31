"use client";
import { useMemo, useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { promoApplies } from "@/features/chat/components/view-promotions";
import { DataStatus, LoadMore, fmtVND, useApiPage } from "@/lib/api-data";
import type { Product, Promotion } from "@/types/api";

type Availability = "In stock" | "Low stock" | "Out of stock";
const LOW_STOCK = 5;

function availability(p: Product): Availability {
	if (p.stock <= 0) return "Out of stock";
	return p.stock <= LOW_STOCK ? "Low stock" : "In stock";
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
	return (
		<div>
			<div className="mb-4 flex items-start justify-between">
				<div>
					<div className="text-[11px] font-extrabold uppercase text-[#3859d7]">
						Product catalog
					</div>
					<h1 className="text-[25px] font-bold">Products</h1>
					<p className="text-[13px] text-[#6b7788]">
						List prices and stock as of the call date. Quotes must still come from the pricing tool.
					</p>
				</div>
			</div>
			<div className="mb-4 grid grid-cols-1 gap-2.5 rounded-[13px] border bg-white p-3 sm:grid-cols-[minmax(0,1fr)_200px_200px]">
				<input
					value={q}
					onChange={(e) => setQ(e.target.value)}
					placeholder="Search name, SKU, brand…"
					className="rounded-[9px] border bg-[#fbfcfe] p-2.5 outline-none"
				/>
				<select
					value={cat}
					onChange={(e) => setCat(e.target.value)}
					className="rounded-[9px] border bg-[#fbfcfe] p-2.5"
				>
					<option value="All">All categories</option>
					{cats.map((c) => (
						<option key={c}>{c}</option>
					))}
				</select>
				<select
					value={av}
					onChange={(e) => setAv(e.target.value)}
					className="rounded-[9px] border bg-[#fbfcfe] p-2.5"
				>
					<option value="All">All availability</option>
					<option>In stock</option>
					<option>Low stock</option>
					<option>Out of stock</option>
				</select>
			</div>
			<DataStatus loading={data.loading && !data.items.length} error={data.error} empty={!data.loading && !list.length} />
			<div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
				{list.map((p) => {
					const state = availability(p);
					return (
						<article
							key={p.sku}
							className="flex flex-col gap-3 rounded-[15px] border bg-white p-4"
						>
							<div className="flex gap-3">
								<div className="grid h-[58px] w-[58px] shrink-0 place-items-center rounded-[14px] bg-gradient-to-br from-[#edf1ff] to-[#f7f8ff] text-[28px]">
									▤
								</div>
								<div>
									<h2 className="text-[15px] font-semibold">{p.name}</h2>
									<div className="mt-1 text-[10px] text-[#8993a2]">
										SKU {p.sku}
										{p.brand ? ` · ${p.brand}` : ""}
									</div>
									<div className="mt-2 flex flex-wrap gap-1.5">
										{p.category && (
											<span className="rounded-md bg-[#f1f4f8] px-2 py-1 text-[10px] font-bold">
												{p.category}
											</span>
										)}
										<span
											className={`rounded-md px-2 py-1 text-[10px] font-bold ${state === "In stock" ? "bg-[#e7f7ee] text-[#148052]" : state === "Low stock" ? "bg-[#fff3dc] text-[#a56809]" : "bg-[#f1f4f8]"}`}
										>
											{state}
										</span>
										{p.discontinued && (
											<span className="rounded-md bg-[#fdecec] px-2 py-1 text-[10px] font-bold text-[#b42318]">
												Discontinued
											</span>
										)}
									</div>
								</div>
							</div>
							<div className="text-[22px] font-extrabold">
								{p.list_price_vnd != null ? fmtVND(p.list_price_vnd) : "—"}{" "}
								<small className="text-[11px] font-normal text-[#8993a2]">list price</small>
							</div>
							<div className="mt-auto flex items-center justify-between border-t pt-2.5">
								<small className="text-[#6b7788]">
									Stock {p.stock}
									{p.warranty_months != null ? ` · ${p.warranty_months} months warranty` : ""}
								</small>
								<button
									type="button"
									className="rounded-lg border px-2 py-1.5 text-xs font-semibold"
									onClick={() => {
										const linked = promos.items.filter((x) => promoApplies(x, p));
										w.openModal({
											title: p.name,
											confirmText: "Close details",
											body: (
												<div className="text-xs leading-relaxed">
													{p.successor_sku && <p>Successor: {p.successor_sku}</p>}
													{p.variants.length > 0 && (
														<ul className="mt-2 list-disc pl-5">
															{p.variants.map((v) => (
																<li key={v.variant_sku}>
																	{[v.size, v.color].filter(Boolean).join(" / ") || v.variant_sku} · stock {v.stock}
																	{v.price_delta_vnd ? ` · +${fmtVND(v.price_delta_vnd)}` : ""}
																</li>
															))}
														</ul>
													)}
													<p className="mt-2">
														Active promos:{" "}
														{linked.length ? linked.map((x) => x.promo_code).join(", ") : "none"}
													</p>
													<p className="mt-2 text-[10px] text-[#8993a2]">
														Verify price/inventory with the tools before committing.
													</p>
												</div>
											),
										});
									}}
								>
									View details ↗
								</button>
							</div>
						</article>
					);
				})}
			</div>
			<LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
		</div>
	);
}
