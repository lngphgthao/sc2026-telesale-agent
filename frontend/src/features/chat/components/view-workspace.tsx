"use client";
import { useEffect, useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import {
	INBOX_PAGE_SIZE,
	Inbox,
	sessionLabel,
	type SessionLabel,
} from "@/features/chat/components/inbox";
import { Conversation } from "@/features/chat/components/conversation";
import { ContextPanel } from "@/features/chat/components/context-panel";
import { Kpis, LIST_MAX_AGE_MS, useApiPage, useApiResource } from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { SessionListItem, SessionStats } from "@/types/api";

const CHART_POLL_MS = 30000;
// Same URL as the unfiltered inbox, so both share one cached request.
const CHART_SESSIONS_URL = `/api/sessions?limit=${INBOX_PAGE_SIZE}`;
const CHANNEL_COLORS: Record<string, string> = {
	telegram: "#229ed9",
	hotline: "#18c5a0",
	zalo_oa: "#2d7bff",
	chat_fanpage: "#8a5bff",
	web_chat: "#ff5fa2",
};
const STATUS_COLORS: Record<SessionLabel, string> = {
	Open: "#4f6bff",
	Pending: "#ffb020",
	Handoff: "#a35bff",
	Resolved: "#18c5a0",
};

type Greeting = "hello" | "morning" | "afternoon" | "evening";

/** Client-only: server render shows the neutral greeting so the hour never mismatches on hydrate. */
function useGreeting(): Greeting {
	const [greeting, setGreeting] = useState<Greeting>("hello");
	useEffect(() => {
		const hour = new Date().getHours();
		setGreeting(hour < 12 ? "morning" : hour < 18 ? "afternoon" : "evening");
	}, []);
	return greeting;
}

function ChannelDonut({ sessions }: { sessions: SessionListItem[] }) {
	const { t } = useI18n();
	const copy = t.workspace.home;
	const R = 56;
	const C = 2 * Math.PI * R;
	const GAP = 7;
	const total = sessions.length;
	let offset = 0;
	const segments = Object.keys(CHANNEL_COLORS).map((channel) => {
		const n = sessions.filter((s) => s.channel === channel).length;
		const frac = total ? n / total : 0;
		const segment = {
			channel,
			n,
			len: Math.max(0, frac * C - (n ? GAP : 0)),
			offset,
		};
		offset += frac * C;
		return segment;
	});
	return (
		<section className="card">
			<div className="card-head">
				<div>
					<h2>{copy.channelMix}</h2>
				</div>
			</div>
			<div className="donut-wrap">
				<svg className="donut" viewBox="0 0 136 136" aria-hidden="true">
					<circle className="track" cx="68" cy="68" r={R} />
					{segments
						.filter((s) => s.n)
						.map((s) => (
							<circle
								key={s.channel}
								cx="68"
								cy="68"
								r={R}
								stroke={CHANNEL_COLORS[s.channel]}
								strokeDasharray={`${s.len} ${C}`}
								strokeDashoffset={-s.offset}
							/>
						))}
				</svg>
				<div className="donut-center">
					<strong>{total}</strong>
					<span>{copy.sessionsUnit}</span>
				</div>
				<ul className="legend">
					{segments.map((s) => (
						<li key={s.channel}>
							<i
								style={
									{ "--c": CHANNEL_COLORS[s.channel] } as React.CSSProperties
								}
							/>
							{t.common.channelLabels[s.channel]}
							<b>{s.n}</b>
						</li>
					))}
				</ul>
			</div>
		</section>
	);
}

function StatusBars({ sessions }: { sessions: SessionListItem[] }) {
	const { t } = useI18n();
	const copy = t.workspace.home;
	const total = sessions.length;
	return (
		<section className="card">
			<div className="card-head">
				<div>
					<h2>{copy.statusTitle}</h2>
				</div>
			</div>
			<div className="sbars">
				{(Object.keys(STATUS_COLORS) as SessionLabel[]).map((label) => {
					const n = sessions.filter((s) => sessionLabel(s) === label).length;
					return (
						<div className="sbar" key={label}>
							<span>{t.workspace.sessionLabels[label]}</span>
							<span className="trk">
								<span
									className="fill"
									style={
										{
											"--c": STATUS_COLORS[label],
											width: `${total ? Math.round((n / total) * 100) : 0}%`,
										} as React.CSSProperties
									}
								/>
							</span>
							<b>{n}</b>
						</div>
					);
				})}
			</div>
		</section>
	);
}

export function WorkspaceView() {
	const { t } = useI18n();
	const copy = t.workspace.home;
	const w = useWorkspace();
	const greeting = useGreeting();
	const stats = useApiResource<SessionStats>("/api/sessions/stats", undefined, LIST_MAX_AGE_MS);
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
		value === undefined ? "—" : String(value).padStart(2, "0");
	return (
		<>
			<div className="page-head">
				<div>
					<h1>{copy[greeting]}</h1>
				</div>
			</div>
			{stats.error && (
				<div className="banner" role="alert">
					<strong>{copy.backendUnavailable}</strong> {stats.error}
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
						value: count(s?.by_outcome.hen_goi_lai),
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
			<div className="bento">
				<ChannelDonut sessions={recent.items} />
				<StatusBars sessions={recent.items} />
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
