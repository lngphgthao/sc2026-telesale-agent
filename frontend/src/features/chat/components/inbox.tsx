"use client";
import { useEffect, useMemo, useState } from "react";
import {
	CHANNEL_LABELS,
	DataStatus,
	LoadMore,
	formatDateTime,
	useApiPage,
} from "@/lib/api-data";
import type { SessionListItem } from "@/types/api";
import {
	useWorkspace,
	type ChannelFilter,
	type StatusFilter,
} from "./workspace-provider";

export type SessionLabel = "Open" | "Pending" | "Handoff" | "Resolved";

/** Nhãn hiển thị suy ra từ ``status``/``outcome``/``has_handoff`` của phiên. */
export function sessionLabel(
	item: Pick<SessionListItem, "status" | "outcome" | "has_handoff">,
): SessionLabel {
	if (item.outcome === "chuyen_may" || item.has_handoff) return "Handoff";
	if (item.status !== "ended") return "Open";
	if (item.outcome === "hen_goi_lai") return "Pending";
	return "Resolved";
}

export function customerName(item: Pick<SessionListItem, "customer">) {
	const c = item.customer;
	if (!c) return "Khách chưa nhận diện";
	return [c.honorific, c.name].filter(Boolean).join(" ") || c.customer_id;
}

function chClass(ch: string | null) {
	return ch === "hotline"
		? "bg-[#e7f7ef] text-[#17835c]"
		: ch === "zalo_oa"
			? "bg-[#e9f1ff] text-[#2563c8]"
			: "bg-[#edf0ff] text-[#4b58bc]";
}
function chLetter(ch: string | null) {
	return ch === "hotline"
		? "☎"
		: ch === "zalo_oa"
			? "Z"
			: ch === "chat_fanpage"
				? "f"
				: "⌨";
}
export function stClass(s: SessionLabel) {
	if (s === "Pending") return "bg-[#fff3dc] text-[#a56809]";
	if (s === "Resolved") return "bg-[#e7f7ee] text-[#148052]";
	if (s === "Handoff") return "bg-[#f4eaff] text-[#8651b6]";
	return "bg-[#edf1ff] text-[#435bc8]";
}

const INBOX_POLL_MS = 3000;

const CHANNEL_FILTERS: ChannelFilter[] = [
	"All",
	"hotline",
	"zalo_oa",
	"chat_fanpage",
	"web_chat",
];
const STATUS_FILTERS: { value: StatusFilter; label: string }[] = [
	{ value: "All", label: "All status" },
	{ value: "active", label: "Open" },
	{ value: "ended", label: "Ended" },
];

export function Inbox() {
	const {
		activeSessionId,
		setActiveSessionId,
		setContextTab,
		channelFilter,
		setChannelFilter,
		statusFilter,
		setStatusFilter,
		customerFilter,
		setCustomerFilter,
		refreshKey,
	} = useWorkspace();
	const [q, setQ] = useState("");
	const url = useMemo(() => {
		const params = new URLSearchParams({ limit: "50" });
		if (statusFilter !== "All") params.set("status", statusFilter);
		if (channelFilter !== "All") params.set("channel", channelFilter);
		if (customerFilter) params.set("customer_id", customerFilter);
		return `/api/sessions?${params}`;
	}, [statusFilter, channelFilter, customerFilter]);
	const sessions = useApiPage<SessionListItem>(url, INBOX_POLL_MS);
	const { reload } = sessions;
	useEffect(() => {
		if (refreshKey) reload();
	}, [refreshKey, reload]);
	useEffect(() => {
		if (!activeSessionId && sessions.items.length)
			setActiveSessionId(sessions.items[0].session_id);
	}, [activeSessionId, sessions.items, setActiveSessionId]);

	const filtered = sessions.items.filter((x) =>
		[customerName(x), x.session_id, x.last_message_preview]
			.join(" ")
			.toLowerCase()
			.includes(q.toLowerCase()),
	);
	return (
		<section className="overflow-hidden rounded-2xl border border-[#e7ebf1] bg-white max-h-[700px]">
			<div className="flex items-center justify-between border-b px-4 py-4">
				<div>
					<h2 className="text-[15px] font-semibold">Interaction inbox</h2>
					<div className="mt-1 text-[11px] text-[#6b7788]">
						Sessions from every channel, newest first
					</div>
				</div>
				<span className="rounded-[7px] bg-[#f1f3f7] px-2 py-1 text-[11px] font-bold text-[#667085]">
					{filtered.length} items
				</span>
			</div>
			<div className="border-b px-3 pb-2 pt-3">
				<div className="relative">
					<span className="absolute left-3 top-1.5 text-xl text-[#8994a6]">
						⌕
					</span>
					<input
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder="Search customer or message…"
						className="w-full rounded-[9px] border bg-[#fbfcfe] py-2.5 pl-9 pr-3 outline-none"
					/>
				</div>
				{customerFilter && (
					<button
						type="button"
						onClick={() => setCustomerFilter(null)}
						className="mt-2.5 rounded-[7px] border border-[#dce3ff] bg-[#edf1ff] px-2 py-1.5 text-[11px] font-bold text-[#3859d7]"
					>
						Customer {customerFilter} ×
					</button>
				)}
				<div className="mt-2.5 flex flex-wrap gap-1.5">
					{CHANNEL_FILTERS.map((c) => (
						<button
							key={c}
							type="button"
							onClick={() => setChannelFilter(c)}
							className={`rounded-[7px] px-2 py-1.5 text-[11px] font-bold ${channelFilter === c ? "border border-[#dce3ff] bg-[#edf1ff] text-[#3859d7]" : "bg-[#f4f6fa] text-[#667085]"}`}
						>
							{c === "All" ? "All" : CHANNEL_LABELS[c]}
						</button>
					))}
				</div>
				<div className="mt-1.5 flex flex-wrap gap-1.5">
					{STATUS_FILTERS.map((s) => (
						<button
							key={s.value}
							type="button"
							onClick={() => setStatusFilter(s.value)}
							className={`rounded-[7px] px-2 py-1.5 text-[11px] font-bold ${statusFilter === s.value ? "border border-[#dce3ff] bg-[#edf1ff] text-[#3859d7]" : "bg-[#f4f6fa] text-[#667085]"}`}
						>
							{s.label}
						</button>
					))}
				</div>
			</div>
			<div className="max-h-[610px] overflow-auto">
				<div className="px-4 pt-3">
					<DataStatus loading={sessions.loading} error={sessions.error} />
				</div>
				{!sessions.loading && !sessions.error && filtered.length === 0 && (
					<div className="px-4 py-9 text-center text-xs text-[#6b7788]">
						No interactions match.
					</div>
				)}
				{filtered.map((x) => {
					const label = sessionLabel(x);
					return (
						<button
							type="button"
							key={x.session_id}
							onClick={() => {
								setActiveSessionId(x.session_id);
								setContextTab("overview");
							}}
							aria-current={
								x.session_id === activeSessionId ? "true" : undefined
							}
							className={`block w-full cursor-pointer border-b border-l-[3px] px-3.5 py-3.5 text-left hover:bg-[#fafbff] ${x.session_id === activeSessionId ? "border-l-[#3859d7] bg-[#f0f3ff]" : "border-l-transparent"}`}
						>
							<div className="flex items-center gap-2.5">
								<div
									className={`grid h-8 w-8 shrink-0 place-items-center rounded-[10px] font-extrabold ${chClass(x.channel)}`}
								>
									{chLetter(x.channel)}
								</div>
								<div className="min-w-0 flex-1">
									<strong className="block truncate text-xs">
										{customerName(x)}
									</strong>
									<small className="mt-0.5 block text-[10px] text-[#6b7788]">
										{CHANNEL_LABELS[x.channel ?? ""] ?? x.channel} ·{" "}
										{x.session_id}
									</small>
								</div>
								<span className="text-[10px] text-[#8a94a4]">
									{formatDateTime(x.last_turn_at ?? x.started_at)}
								</span>
							</div>
							<div className="mb-2 ml-[41px] mt-2 truncate text-[11px] text-[#687487]">
								{x.last_message_preview ?? "Chưa có tin nhắn"}
							</div>
							<div className="ml-[41px] flex items-center justify-between">
								<span
									className={`rounded-md px-2 py-1 text-[10px] font-bold ${stClass(label)}`}
								>
									{label}
								</span>
								<span className="text-[10px] text-[#8a94a4]">
									{x.turn_count} turns
								</span>
							</div>
						</button>
					);
				})}
				<LoadMore
					hasMore={sessions.hasMore}
					loading={sessions.loading}
					onClick={() => void sessions.loadMore()}
				/>
			</div>
		</section>
	);
}
