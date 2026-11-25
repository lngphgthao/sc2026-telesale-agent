"use client";
import { useEffect } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import {
	INBOX_PAGE_SIZE,
	Inbox,
	customerName,
	sessionLabel,
	type SessionLabel,
} from "@/features/chat/components/inbox";
import { Conversation } from "@/features/chat/components/conversation";
import { ContextPanel } from "@/features/chat/components/context-panel";
import {
	Kpis,
	LIST_MAX_AGE_MS,
	useApiPage,
	useApiResource,
} from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { SessionListItem, SessionStats } from "@/types/api";

const CHART_POLL_MS = 30000;
// Same URL as the unfiltered inbox, so both share one cached request.
const CHART_SESSIONS_URL = `/api/sessions?limit=${INBOX_PAGE_SIZE}`;
const CHANNELS = [
	"telegram",
	"hotline",
	"zalo_oa",
	"chat_fanpage",
	"web_chat",
] as const;

function ShareBars({
	title,
	rows,
}: {
	title: string;
	rows: { key: string; label: string; n: number }[];
}) {
	const total = rows.reduce((sum, row) => sum + row.n, 0);
	return (
		<section className="card">
			<div className="card-head">
				<div>
					<h2>{title}</h2>
				</div>
			</div>
			<ul className="flex flex-col gap-2 px-4 pb-4">
				{rows.map((row) => {
					const pct = total ? Math.round((row.n / total) * 100) : 0;
					return (
						<li
							key={row.key}
							className="grid grid-cols-[7rem_1fr_2rem] items-center gap-2 text-sm"
						>
							<span className="truncate text-ink">{row.label}</span>
							<span className="h-1.5 bg-sunk">
								<span
									className="block h-full bg-cham"
									style={{ width: `${pct}%` }}
								/>
							</span>
							<b className="text-right tabular-nums">{row.n}</b>
						</li>
					);
				})}
			</ul>
		</section>
	);
}

function ChannelMix({ sessions }: { sessions: SessionListItem[] }) {
	const { t } = useI18n();
	return (
		<ShareBars
			title={t.workspace.home.channelMix}
			rows={CHANNELS.map((channel) => ({
				key: channel,
				label: t.common.channelLabels[channel],
				n: sessions.filter((s) => s.channel === channel).length,
			}))}
		/>
	);
}

const STATUS_ORDER: SessionLabel[] = ["Handoff", "Open", "Pending", "Resolved"];
const TODO_ORDER: SessionLabel[] = ["Handoff", "Pending", "Open"];

function StatusBars({ sessions }: { sessions: SessionListItem[] }) {
	const { t } = useI18n();
	return (
		<ShareBars
			title={t.workspace.home.statusTitle}
			rows={STATUS_ORDER.map((label) => ({
				key: label,
				label: t.workspace.sessionLabels[label],
				n: sessions.filter((s) => sessionLabel(s) === label).length,
			}))}
		/>
	);
}

export function WorkspaceView() {
	const { t } = useI18n();
	const copy = t.workspace.home;
	const w = useWorkspace();
	const stats = useApiResource<SessionStats>(
		"/api/sessions/stats",
		undefined,
		LIST_MAX_AGE_MS,
	);
	const recent = useApiPage<SessionListItem>(
		CHART_SESSIONS_URL,
		CHART_POLL_MS,
		LIST_MAX_AGE_MS,
	);
	const { reload } = stats;
	const { reload: reloadRecent } = recent;
	useEffect(() => {
		if (w.refreshKey) {
			reload();
			reloadRecent();
		}
	}, [w.refreshKey, reload, reloadRecent]);
	const s = stats.data;
	const count = (value: number | undefined) =>
		value === undefined ? "—" : String(value);
	// To-do order: handoffs need a person now, then callbacks due, then sessions still open.
	const todo = recent.items
		.map((item) => ({ item, label: sessionLabel(item) }))
		.filter(({ label }) => label !== "Resolved")
		.sort((a, b) => TODO_ORDER.indexOf(a.label) - TODO_ORDER.indexOf(b.label));
	return (
		<>
			<div className="page-head">
				<div>
					<h1>{t.workspace.titles.workspace}</h1>
				</div>
			</div>
			{(stats.error || recent.error) && (
				<div className="banner" role="alert">
					<strong>{copy.backendUnavailable}</strong>{" "}
					{stats.error || recent.error}
				</div>
			)}
			<section className="card mb-4">
				<div className="card-head">
					<div>
						<h2>{copy.workTitle}</h2>
					</div>
				</div>
				{todo.length === 0 ? (
					<p className="px-4 pb-4 text-sm text-muted">{copy.workEmpty}</p>
				) : (
					<ul>
						{todo.slice(0, 6).map(({ item, label }) => (
							<li key={item.session_id} className="border-t border-line">
								<button
									type="button"
									className="flex w-full items-center justify-between gap-3 px-4 py-2 text-left text-sm"
									onClick={() => w.setActiveSessionId(item.session_id)}
								>
									<span className="flex min-w-0 items-center gap-3">
										<span className={`status s-${label.toLowerCase()}`}>
											{t.workspace.sessionLabels[label]}
										</span>
										<span className="truncate">
											{customerName(item, t.workspace.inbox.unknownCustomer)}
										</span>
									</span>
									<span className="shrink-0 text-faint">
										{t.common.channelLabels[item.channel ?? ""] ?? item.channel}
									</span>
								</button>
							</li>
						))}
					</ul>
				)}
			</section>
			<Kpis
				items={[
					{
						label: copy.kpiOpen,
						value: count(s?.active),
						note: copy.kpiOpenNote,
						icon: "inbox",
					},
					{
						label: copy.kpiCallbacks,
						value: count(s?.by_outcome?.hen_goi_lai),
						note: copy.kpiCallbacksNote,
						icon: "clock",
					},
					{
						label: copy.kpiHandoffs,
						value: count(s?.handoff),
						note: copy.kpiHandoffsNote,
						icon: "handoff",
					},
					{
						label: copy.kpiEnded,
						value: count(s?.ended),
						note: copy.kpiEndedNote,
						icon: "check",
					},
				]}
			/>
			{recent.items.length > 0 && (
				<div className="mb-4 grid grid-cols-1 gap-4 md:grid-cols-2">
					<ChannelMix sessions={recent.items} />
					<StatusBars sessions={recent.items} />
				</div>
			)}
			<div
				className={w.contextOpen ? "workspace" : "workspace context-collapsed"}
			>
				<Inbox />
				<Conversation />
				{w.contextOpen && <ContextPanel />}
			</div>
		</>
	);
}
