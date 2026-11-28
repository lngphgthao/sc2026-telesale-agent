"use client";
import { useEffect } from "react";
import { useWorkspace } from "@/features/conversations/components/workspace-provider";
import {
	INBOX_PAGE_SIZE,
	Inbox,
	customerName,
	sessionLabel,
} from "@/features/conversations/components/inbox";
import { Conversation } from "@/features/conversations/components/conversation";
import { ContextPanel } from "@/features/conversations/components/context-panel";
import {
	Kpis,
	LIST_MAX_AGE_MS,
	useApiPage,
	useApiResource,
} from "@/lib/api/api-data";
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

/** Channel identity colours: validated categorical palette (--series-*), fixed order, never cycled. */
const CHANNEL_SERIES: Record<(typeof CHANNELS)[number], string> = {
	telegram: "var(--series-1)",
	hotline: "var(--series-2)",
	zalo_oa: "var(--series-3)",
	chat_fanpage: "var(--series-4)",
	web_chat: "var(--series-5)",
};

const pct = (n: number, total: number) =>
	total ? Math.round((n / total) * 100) : 0;

/** Donut geometry: radius and ring width in SVG units; a 2-unit gap separates the segments. */
const DONUT_R = 52;
const DONUT_W = 16;
const DONUT_C = 2 * Math.PI * DONUT_R;
const DONUT_GAP = 2;

/**
 * Part-to-whole across channels: a donut with the total in the middle and a legend ranked by
 * count. Channel colours stay fixed (--series-*), so a channel keeps its colour as the ranking moves.
 */
function ChannelMix({ sessions }: { sessions: SessionListItem[] }) {
	const { t } = useI18n();
	const copy = t.workspace.home;
	const rows = CHANNELS.map((channel) => ({
		key: channel,
		label: t.common.channelLabels[channel],
		n: sessions.filter((s) => s.channel === channel).length,
		color: CHANNEL_SERIES[channel],
	})).sort((a, b) => b.n - a.n);
	const total = rows.reduce((sum, row) => sum + row.n, 0);
	const shown = rows.filter((row) => row.n > 0);
	const gap = shown.length > 1 ? DONUT_GAP : 0;
	let offset = 0;
	const segments = shown.map((row) => {
		const length = (row.n / total) * DONUT_C;
		const segment = { ...row, dash: Math.max(length - gap, 0.5), offset };
		offset += length;
		return segment;
	});
	return (
		<section
			className="card flex h-[300px] flex-col"
			aria-labelledby="channel-mix-title"
		>
			<div className="card-head">
				<div>
					<h2 id="channel-mix-title">{copy.channelMix}</h2>
				</div>
			</div>
			<div className="flex min-h-0 flex-1 items-center gap-6 px-5 pt-2 pb-2 max-sm:flex-col max-sm:items-stretch">
				<figure className="relative m-0 grid size-[150px] flex-none place-items-center self-center">
					<svg
						viewBox="0 0 128 128"
						className="size-full -rotate-90"
						role="img"
						aria-label={rows.map((row) => `${row.label} ${row.n}`).join(", ")}
					>
						<circle
							cx="64"
							cy="64"
							r={DONUT_R}
							fill="none"
							stroke="var(--sunk)"
							strokeWidth={DONUT_W}
						/>
						{segments.map((segment) => (
							<circle
								key={segment.key}
								cx="64"
								cy="64"
								r={DONUT_R}
								fill="none"
								stroke={segment.color}
								strokeWidth={DONUT_W}
								strokeDasharray={`${segment.dash} ${DONUT_C}`}
								strokeDashoffset={-segment.offset}
							>
								<title>{`${segment.label}: ${segment.n} (${pct(segment.n, total)}%)`}</title>
							</circle>
						))}
					</svg>
					<figcaption className="absolute inset-0 grid place-content-center text-center">
						<b className="font-display text-[30px] leading-none font-semibold tracking-[-0.03em] text-ink tabular-nums">
							{total}
						</b>
						<span className="mt-1 text-[11.5px] text-muted">
							{copy.donutLabel}
						</span>
					</figcaption>
				</figure>
				<ol className="m-0 grid min-w-0 flex-1 list-none gap-2.5 p-0">
					{rows.map((row) => (
						<li
							key={row.key}
							className="grid grid-cols-[10px_minmax(0,1fr)_auto_2.75rem] items-center gap-x-2.5 gap-y-1 text-sm"
						>
							<span
								className="size-2.5 rounded-[3px]"
								style={{ background: row.color }}
								aria-hidden="true"
							/>
							<span className="truncate text-ink">{row.label}</span>
							<b className="tabular-nums text-ink">{row.n}</b>
							<span className="text-right text-xs tabular-nums text-muted">
								{pct(row.n, total)}%
							</span>
							<span
								className="col-start-2 col-end-5 h-1 overflow-hidden rounded-full bg-sunk"
								aria-hidden="true"
							>
								<span
									className="block h-full rounded-full"
									style={{
										width: `${pct(row.n, total)}%`,
										background: row.color,
									}}
								/>
							</span>
						</li>
					))}
				</ol>
			</div>
		</section>
	);
}

/** A handoff waiting longer than this is flagged. */
const HANDOFF_SLA_MS = 5 * 60 * 1000;

function waitedSince(item: SessionListItem) {
	const at = item.last_turn_at ?? item.ended_at ?? item.started_at;
	const time = at ? Date.parse(at) : Number.NaN;
	return Number.isNaN(time) ? null : Math.max(0, Date.now() - time);
}

/**
 * Sessions the assistant handed to a person, oldest wait first. Read-only: taking a case needs a
 * staff write API, so a row only opens the conversation.
 */
function HandoffQueue({
	items,
	onOpen,
}: {
	items: SessionListItem[];
	onOpen: (sessionId: string) => void;
}) {
	const { t } = useI18n();
	const copy = t.workspace.home.handoffQueue;
	const rows = items
		.map((item) => ({ item, waited: waitedSince(item) }))
		.sort((a, b) => (b.waited ?? 0) - (a.waited ?? 0));
	return (
		<section
			className="card flex h-[300px] flex-col"
			aria-labelledby="handoff-queue-title"
		>
			<div className="card-head">
				<div>
					<h2 id="handoff-queue-title" className="flex items-center gap-2">
						<span
							className="size-2.5 rounded-full bg-(--red-ink)"
							aria-hidden="true"
						/>
						{copy.title}
						<span className="tag">{items.length}</span>
					</h2>
				</div>
			</div>
			{rows.length === 0 && (
				<p className="m-0 px-5 pt-4 pb-5 text-sm text-muted">{copy.empty}</p>
			)}
			<ul className="m-0 min-h-0 flex-1 list-none overflow-y-auto p-0 [&>li:first-child]:border-t-0">
				{rows.map(({ item, waited }) => {
					const late = waited != null && waited > HANDOFF_SLA_MS;
					return (
						<li key={item.session_id} className="border-t border-line">
							<button
								type="button"
								className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-0.5 px-5 py-3 text-left text-sm hover:bg-hov"
								onClick={() => onOpen(item.session_id)}
							>
								<span className="flex min-w-0 items-center gap-2">
									<strong className="truncate font-semibold text-ink">
										{customerName(item, t.workspace.inbox.unknownCustomer)}
									</strong>
									<span className="shrink-0 text-xs text-faint">
										{t.common.channelLabels[item.channel ?? ""] ?? item.channel}
									</span>
								</span>
								<span
									className={`row-span-2 text-right text-xs font-semibold tabular-nums ${
										late ? "text-(--red-ink)" : "text-muted"
									}`}
								>
									{waited == null ? "—" : copy.waited(formatWait(waited, copy))}
								</span>
								<span className="truncate text-xs text-muted">
									{item.last_message_preview ?? copy.noPreview}
								</span>
							</button>
						</li>
					);
				})}
			</ul>
		</section>
	);
}

function formatWait(
	ms: number,
	copy: {
		minutes: (n: number) => string;
		hours: (n: number) => string;
		days: (n: number) => string;
	},
) {
	const minutes = Math.floor(ms / 60000);
	if (minutes < 60) return copy.minutes(Math.max(1, minutes));
	const hours = Math.floor(minutes / 60);
	if (hours < 24) return copy.hours(hours);
	return copy.days(Math.floor(hours / 24));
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
	const handoffs = recent.items.filter(
		(item) => sessionLabel(item) === "Handoff",
	);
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
			<div className="mb-4 grid grid-cols-1 gap-4 lg:grid-cols-2">
				<HandoffQueue
					items={handoffs}
					onOpen={(id) => w.setActiveSessionId(id)}
				/>
				<ChannelMix sessions={recent.items} />
			</div>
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
