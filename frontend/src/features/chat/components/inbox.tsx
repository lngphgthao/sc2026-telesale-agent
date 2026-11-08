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

/** ``channel-icon`` modifier and glyph from the mock, keyed by backend channel. */
export function channelIcon(ch: string | null): { cls: string; mark: string } {
	if (ch === "telegram") return { cls: "web", mark: "✈" };
	if (ch === "hotline") return { cls: "phone", mark: "☎" };
	if (ch === "zalo_oa") return { cls: "zalo", mark: "Z" };
	if (ch === "chat_fanpage") return { cls: "facebook", mark: "f" };
	return { cls: "web", mark: "⌨" };
}

export function StatusTag({ label }: { label: SessionLabel }) {
	return <span className={`status s-${label.toLowerCase()}`}>{label}</span>;
}

const INBOX_POLL_MS = 10000;
export const INBOX_PAGE_SIZE = 50;

const CHANNEL_FILTERS: ChannelFilter[] = [
	"All",
	"telegram",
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
		const params = new URLSearchParams({ limit: String(INBOX_PAGE_SIZE) });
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
		<section className="card">
			<div className="card-head">
				<div>
					<h2>Interaction inbox</h2>
					<div className="mutedline">
						Sessions from every channel, newest first
					</div>
				</div>
				<span className="counter">{filtered.length} items</span>
			</div>
			<div className="inbox-tools">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder="Search customer or message…"
						aria-label="Search customer or message"
					/>
				</div>
				{customerFilter && (
					<div className="chips">
						<button
							type="button"
							className="chip active"
							onClick={() => setCustomerFilter(null)}
						>
							Customer {customerFilter} ×
						</button>
					</div>
				)}
				<div className="chips">
					{CHANNEL_FILTERS.map((c) => (
						<button
							key={c}
							type="button"
							className={channelFilter === c ? "chip active" : "chip"}
							aria-pressed={channelFilter === c}
							onClick={() => setChannelFilter(c)}
						>
							{c === "All" ? "All" : CHANNEL_LABELS[c]}
						</button>
					))}
				</div>
				<div className="chips">
					{STATUS_FILTERS.map((s) => (
						<button
							key={s.value}
							type="button"
							className={statusFilter === s.value ? "chip active" : "chip"}
							aria-pressed={statusFilter === s.value}
							onClick={() => setStatusFilter(s.value)}
						>
							{s.label}
						</button>
					))}
				</div>
			</div>
			<div className="interaction-list">
				<DataStatus loading={sessions.loading} error={sessions.error} />
				{!sessions.loading && !sessions.error && filtered.length === 0 && (
					<div className="empty">No interactions match these filters.</div>
				)}
				{filtered.map((x) => {
					const icon = channelIcon(x.channel);
					return (
						<button
							type="button"
							key={x.session_id}
							className={
								x.session_id === activeSessionId
									? "interaction selected"
									: "interaction"
							}
							aria-current={
								x.session_id === activeSessionId ? "true" : undefined
							}
							onClick={() => {
								setActiveSessionId(x.session_id);
								setContextTab("overview");
							}}
						>
							<div className="interaction-top">
								<div className={`channel-icon ${icon.cls}`}>{icon.mark}</div>
								<div className="person">
									<strong>{customerName(x)}</strong>
									<small>
										{CHANNEL_LABELS[x.channel ?? ""] ?? x.channel} ·{" "}
										{x.session_id}
									</small>
								</div>
								<span className="time">
									{formatDateTime(x.last_turn_at ?? x.started_at)}
								</span>
							</div>
							<div className="preview">
								{x.last_message_preview ?? "Chưa có tin nhắn"}
							</div>
							<div className="interaction-bottom">
								<StatusTag label={sessionLabel(x)} />
								<span className="priority">{x.turn_count} turns</span>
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
