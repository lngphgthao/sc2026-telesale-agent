"use client";
import { useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { DataStatus, LoadMore, useApiPage, useApiResource } from "@/lib/api-data";
import type { PolicyDetail, PolicyItem } from "@/types/api";

function PolicyContent({ policyId }: { policyId: string }) {
	const detail = useApiResource<PolicyDetail>(`/api/policies/${encodeURIComponent(policyId)}`);
	return (
		<div className="max-h-[60vh] overflow-auto text-xs leading-relaxed">
			<DataStatus loading={detail.loading} error={detail.error} />
			{detail.data && (
				<>
					<p className="whitespace-pre-line text-[#475467]">{detail.data.content}</p>
					<p className="mt-2 text-[10px] text-[#8993a2]">
						Versions:{" "}
						{detail.data.versions.map((v) => `${v.effective_from} → ${v.effective_to ?? "nay"}`).join(", ") || "—"}
					</p>
				</>
			)}
		</div>
	);
}

export function PoliciesView() {
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const data = useApiPage<PolicyItem>("/api/policies?limit=100");
	const matches = data.items.filter((p) =>
		[p.policy_id, p.title].join(" ").toLowerCase().includes(q.toLowerCase()),
	);
	const cur = matches.filter((p) => p.status === "current");
	const arc = matches.filter((p) => p.status === "expired");
	const card = (p: PolicyItem) => {
		const archived = p.status === "expired";
		return (
			<article
				key={p.policy_id}
				className="flex flex-col gap-2.5 rounded-[15px] border bg-white p-4"
			>
				<div className="flex gap-2.5">
					<div
						className={`grid h-[42px] w-[42px] shrink-0 place-items-center rounded-xl text-xl ${archived ? "bg-[#fff3dc] text-[#a56809]" : "bg-[#edf1ff] text-[#3859d7]"}`}
					>
						{archived ? "◷" : "▤"}
					</div>
					<div>
						<h2 className="text-[15px] font-semibold">{p.title}</h2>
						<div className="mt-1 text-[10px] text-[#8993a2]">{p.policy_id}</div>
						<div className="mt-2 flex gap-1.5">
							<span
								className={`rounded-md px-2 py-1 text-[10px] font-bold ${archived ? "bg-[#fff3dc] text-[#a56809]" : "bg-[#e7f7ee] text-[#148052]"}`}
							>
								{archived ? "Expired" : "Current"}
							</span>
							<span className="rounded-md bg-[#f1f4f8] px-2 py-1 text-[10px] font-bold">
								{p.visibility === "agent" ? "Agent only" : p.visibility === "customer" ? "Customer-facing" : "Historical"}
							</span>
						</div>
					</div>
				</div>
				<div className="grid grid-cols-2 gap-2 rounded-[10px] border bg-[#fafbfe] p-2.5 text-[11px]">
					<div>
						<label className="text-[10px] text-[#8993a2]">Effective from</label>
						<strong className="block">{p.effective_from ?? "—"}</strong>
					</div>
					<div>
						<label className="text-[10px] text-[#8993a2]">Effective to</label>
						<strong className="block">{p.effective_to ?? "—"}</strong>
					</div>
				</div>
				<div className="mt-auto flex justify-between border-t pt-2.5">
					<small className="text-[#6b7788]">
						{archived ? "Historical lookup (orders before the change)" : "Current reference"}
					</small>
					<button
						type="button"
						className="rounded-lg border px-2 py-1.5 text-xs font-semibold"
						onClick={() =>
							w.openModal({
								title: p.title,
								confirmText: "Close",
								body: <PolicyContent policyId={p.policy_id} />,
							})
						}
					>
						View ↗
					</button>
				</div>
			</article>
		);
	};
	return (
		<div>
			<div className="mb-4 flex items-start justify-between">
				<div>
					<div className="text-[11px] font-extrabold uppercase text-[#3859d7]">
						Knowledge & governance
					</div>
					<h1 className="text-[25px] font-bold">Store policies</h1>
					<p className="text-[13px] text-[#6b7788]">
						Current rules separated from expired versions. Internal documents are never shown.
					</p>
				</div>
			</div>
			<div className="mb-5 rounded-[13px] border bg-white p-3">
				<input
					value={q}
					onChange={(e) => setQ(e.target.value)}
					placeholder="Search title or ID…"
					className="w-full rounded-[9px] border bg-[#fbfcfe] p-2.5 outline-none"
				/>
			</div>
			<DataStatus loading={data.loading && !data.items.length} error={data.error} empty={!data.loading && !matches.length} />
			<div className="mb-3 flex items-end justify-between">
				<h2 className="text-[17px] font-bold">Current policies</h2>
				<span className="rounded-md bg-[#e7f7ee] px-2 py-1 text-[10px] font-bold text-[#148052]">
					{cur.length} current
				</span>
			</div>
			<div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
				{cur.map(card)}
			</div>
			<div className="mb-3 mt-8 flex items-end justify-between border-t pt-6">
				<h2 className="text-[17px] font-bold">Expired policy versions</h2>
				<span className="rounded-md bg-[#fff3dc] px-2 py-1 text-[10px] font-bold text-[#a56809]">
					{arc.length} expired
				</span>
			</div>
			<div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
				{arc.map(card)}
			</div>
			<LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
		</div>
	);
}
