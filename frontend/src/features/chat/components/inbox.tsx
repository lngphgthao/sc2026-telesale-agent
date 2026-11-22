"use client";
import { useEffect, useMemo, useState } from "react";
import {
	DataStatus,
	LoadMore,
	SkeletonRows,
	formatDateTime,
	personName,
	useApiPage,
} from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { SessionListItem } from "@/types/api";
import {
	useWorkspace,
	type ChannelFilter,
	type StatusFilter,
} from "./workspace-provider";

/** Khóa trạng thái (cũng là class CSS ``s-*``); chữ hiển thị nằm ở ``t.workspace.sessionLabels``. */
export type SessionLabel = "Open" | "Pending" | "Handoff" | "Resolved";

/** Trạng thái suy ra từ ``status``/``outcome``/``has_handoff`` của phiên. */
export function sessionLabel(
	item: Pick<SessionListItem, "status" | "outcome" | "has_handoff">,
): SessionLabel {
	if (item.outcome === "chuyen_may" || item.has_handoff) return "Handoff";
	if (item.status !== "ended") return "Open";
	if (item.outcome === "hen_goi_lai") return "Pending";
	return "Resolved";
}

export function customerName(item: Pick<SessionListItem, "customer">, unknown: string) {
	return item.customer ? personName(item.customer) : unknown;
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
	const { t } = useI18n();
	return <span className={`status s-${label.toLowerCase()}`}>{t.workspace.sessionLabels[label]}</span>;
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
const STATUS_FILTERS: { value: StatusFilter; label: "statusAll" | "statusOpen" | "statusEnded" }[] = [
	{ value: "All", label: "statusAll" },
	{ value: "active", label: "statusOpen" },
	{ value: "ended", label: "statusEnded" },
];

export function Inbox() {
	const { t } = useI18n();
	const copy = t.workspace.inbox;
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
	// Sessions opened but never answered (0 turns) clutter the list; hidden unless asked for.
	const [showEmpty, setShowEmpty] = useState(false);
	const emptyCount = sessions.items.filter((x) => x.turn_count === 0).length;
	const filtered = sessions.items.filter(
		(x) =>
			(showEmpty || x.turn_count > 0) &&
			[customerName(x, copy.unknownCustomer), x.session_id, x.last_message_preview]
				.join(" ")
				.toLowerCase()
				.includes(q.toLowerCase()),
	);
	const firstVisible = filtered[0]?.session_id;
	useEffect(() => {
		if (!activeSessionId && firstVisible) setActiveSessionId(firstVisible);
	}, [activeSessionId, firstVisible, setActiveSessionId]);
	return (
		<section className="card inbox-card">
			<div className="card-head">
				<div>
					<h2>{copy.title}</h2>
					<div className="mutedline">{copy.sub}</div>
				</div>
				<span className="counter">{copy.items(filtered.length)}</span>
			</div>
			<div className="inbox-tools">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder={copy.search}
						aria-label={copy.search}
					/>
				</div>
				{customerFilter && (
					<div className="chips">
						<button
							type="button"
							className="chip active"
							onClick={() => setCustomerFilter(null)}
						>
							{copy.customerChip(customerFilter)}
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
							{c === "All" ? copy.all : t.common.channelLabels[c]}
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
							{copy[s.label]}
						</button>
					))}
					{emptyCount > 0 && (
						<button
							type="button"
							className={showEmpty ? "chip active" : "chip"}
							aria-pressed={showEmpty}
							title={copy.emptyHint}
							onClick={() => setShowEmpty((v) => !v)}
						>
							{copy.emptyChip(emptyCount)}
						</button>
					)}
				</div>
			</div>
			<div className="interaction-list">
				<DataStatus loading={false} error={sessions.error} />
				{sessions.loading && !sessions.items.length && <SkeletonRows />}
				{!sessions.loading && !sessions.error && filtered.length === 0 && (
					<div className="empty">{copy.empty}</div>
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
									<strong>{customerName(x, copy.unknownCustomer)}</strong>
									<small>
										{t.common.channelLabels[x.channel ?? ""] ?? x.channel} ·{" "}
										{x.session_id}
									</small>
								</div>
								<span className="time">
									{formatDateTime(x.last_turn_at ?? x.started_at)}
								</span>
							</div>
							<div className="preview">
								{x.last_message_preview ?? copy.noMessage}
							</div>
							<div className="interaction-bottom">
								<StatusTag label={sessionLabel(x)} />
								<span className="priority">{copy.turns(x.turn_count)}</span>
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
