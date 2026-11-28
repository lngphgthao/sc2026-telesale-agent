"use client";
import { useEffect } from "react";
import {
	DataStatus,
	LIST_MAX_AGE_MS,
	avatarTone,
	fmtVND,
	formatDateTime,
	initials,
	personName,
	useApiPage,
	useApiResource,
} from "@/lib/api/api-data";
import type { Messages } from "@/lib/i18n";
import { useI18n } from "@/lib/i18n/provider";
import {
	factLabel,
	factSources,
	factValue,
	isPublicFact,
	sessionHandle,
} from "@/lib/facts";
import { Icon } from "@/components/ui/icons";
import type {
	Callback,
	CallBriefSummary,
	CustomerResponse,
	MemoryEvent,
	Order,
	ProfileFactItem,
	SessionResponse,
} from "@/types/api";
import { IDENTITY_TAG_CLASS } from "./conversation";
import { CustomerDetails } from "../../customers/components/customer-details";
import { useWorkspace, type ContextTab } from "./workspace-provider";

const TABS: ContextTab[] = ["overview", "journey", "case"];

type TimelineItem = {
	title: string;
	detail: string;
	time: string;
	id: string;
	/** A changed fact: the old value is struck through before the new one. */
	change?: { key: string; was: string; now: string };
};
type Stagger = React.CSSProperties & { "--i": number };
const step = (i: number): Stagger => ({ "--i": i });
type ContextCopy = Messages["workspace"]["context"];

export function Timeline({ items }: { items: TimelineItem[] }) {
	return (
		<div className="timeline">
			{items.map((h) => (
				<div className="timeline-item" key={h.id}>
					<strong>{h.title}</strong>
					{h.change ? (
						<p>
							{h.change.key} = <s className="was">{h.change.was}</s>{" "}
							<mark className="said">{h.change.now}</mark>
						</p>
					) : (
						<p>{h.detail}</p>
					)}
					<small>{h.time}</small>
				</div>
			))}
		</div>
	);
}

function memoryDetail(event: MemoryEvent, copy: ContextCopy) {
	if (event.kind === "fact_set" || event.kind === "fact_superseded") {
		const previous =
			event.kind === "fact_superseded"
				? copy.previous(JSON.stringify(event.previous_value))
				: "";
		return `${event.key} = ${JSON.stringify(event.value)}${previous}`;
	}
	return event.summary;
}

function factText(value: unknown) {
	return typeof value === "string" ? value : JSON.stringify(value);
}

/**
 * What the customer said, each fact cited back to the session and turn it came from. A fact
 * with no source turn gets no link: it says so instead of pretending to know.
 */
function CitedFacts({
	facts,
	sources,
	activeSessionId,
	onOpenSession,
	from,
}: {
	facts: ProfileFactItem[];
	sources: Map<string, MemoryEvent>;
	activeSessionId: string | null;
	onOpenSession: (id: string) => void;
	from: number;
}) {
	const { t } = useI18n();
	const copy = t.workspace.context;
	const advice = t.customer.advice;
	const rows = facts
		.filter((fact) => isPublicFact(fact.key))
		.map((fact) => ({ fact, value: factValue(fact.key, fact.value, advice) }))
		.filter((row) => row.value)
		.slice(0, 5);
	if (!rows.length) return null;
	return (
		<>
			<div className="brief-said" style={step(from)}>
				{copy.said}
			</div>
			<ul className="brief-facts">
				{rows.map(({ fact, value }, index) => {
					const source = sources.get(fact.key);
					const was =
						source?.kind === "fact_superseded"
							? factValue(fact.key, source.previous_value, advice)
							: "";
					const label = factLabel(fact.key, advice);
					const sessionId = source?.session_id ?? null;
					const where =
						sessionId && source?.turn_number
							? copy.source(sessionHandle(source), source.turn_number)
							: null;
					return (
						<li key={fact.key} style={step(from + 1 + index)}>
							<span className="fact-key">{label}</span>
							<span className="fact-value">
								{was && was !== value && (
									<>
										<s className="was">{was}</s>{" "}
									</>
								)}
								<mark className="said">{value}</mark>
							</span>
							{where === null || sessionId === null ? (
								<span className="cite is-unknown">{copy.sourceUnknown}</span>
							) : sessionId !== activeSessionId ? (
								<button
									type="button"
									className="cite"
									title={sessionId}
									aria-label={copy.sourceAria(label, where)}
									onClick={() => onOpenSession(sessionId)}
								>
									<Thread />
									{where}
								</button>
							) : (
								<span className="cite" title={sessionId}>
									<Thread />
									{where}
								</span>
							)}
						</li>
					);
				})}
			</ul>
		</>
	);
}

/** The silk thread from a remembered fact back to where it was said; drawn once on entry. */
function Thread() {
	return (
		<svg className="thread" viewBox="0 0 22 12" aria-hidden="true">
			<path d="M1 2c6 0 6 8 12 8h8" pathLength={1} />
		</svg>
	);
}

function CallBrief({
	brief,
	facts = [],
	sources,
	activeSessionId = null,
	onOpenSession,
}: {
	brief: CallBriefSummary | null | undefined;
	facts?: ProfileFactItem[];
	sources?: Map<string, MemoryEvent>;
	activeSessionId?: string | null;
	onOpenSession?: (id: string) => void;
}) {
	const { t } = useI18n();
	const copy = t.workspace.context;
	if (!brief) return <p className="sub text-xs">{copy.noBrief}</p>;
	return (
		<div className="brief call-brief">
			<div className="brief-label" style={step(0)}>
				{brief.has_history ? copy.returning : copy.noHistory}
				{typeof brief.latency_ms === "number"
					? ` · ${brief.latency_ms} ms`
					: ""}
			</div>
			<p style={step(1)}>
				{brief.current_need ? copy.need(brief.current_need) : copy.noNeed}
			</p>
			{brief.recent_sessions.map((item, index) => (
				<p
					key={`${item.date}-${index}`}
					style={{ marginTop: 6, ...step(2 + index) }}
				>
					{item.date.slice(0, 10)}: {item.summary}
					{item.outcome
						? ` (${t.common.outcomes[item.outcome] ?? item.outcome})`
						: ""}
				</p>
			))}
			{brief.stale_warnings?.map((warning) => (
				<p key={warning} className="brief-warn" style={{ marginTop: 6 }}>
					{copy.warning(warning)}
				</p>
			))}
			{brief.open_blockers.map((blocker) => (
				<p key={blocker} className="brief-warn" style={{ marginTop: 6 }}>
					{copy.recheck(blocker)}
				</p>
			))}
			{sources && onOpenSession && (
				<CitedFacts
					facts={facts}
					sources={sources}
					activeSessionId={activeSessionId}
					onOpenSession={onOpenSession}
					from={2 + brief.recent_sessions.length}
				/>
			)}
		</div>
	);
}

/** Runtime session facts (formerly the ··· modal); the profile above is a separate, longer-lived record. */
function SessionDetails({ session }: { session: SessionResponse | null }) {
	const { t } = useI18n();
	const copy = t.workspace.conversation;
	if (!session) return null;
	const outcome = session.outcome
		? (t.common.outcomes[session.outcome] ?? session.outcome)
		: null;
	return (
		<>
			<div className="section-title">
				<strong>{copy.detailsTitle}</strong>
			</div>
			<div className="kv">
				<div>
					<label>{copy.sessionId}</label>
					<strong>{session.session_id}</strong>
				</div>
				<div>
					<label>{copy.channel}</label>
					<strong>
						{t.common.channelLabels[session.channel ?? ""] ??
							session.channel ??
							"—"}
					</strong>
				</div>
				<div>
					<label>{copy.callDate}</label>
					<strong>{session.call_date ?? "—"}</strong>
				</div>
				<div>
					<label>{copy.started}</label>
					<strong>{formatDateTime(session.started_at)}</strong>
				</div>
				<div>
					<label>{copy.outcome}</label>
					<strong>{outcome ?? "—"}</strong>
				</div>
			</div>
			<p className="sub mt-2 text-xs">{copy.detailsNote}</p>
		</>
	);
}

export function ContextPanel() {
	const { t } = useI18n();
	const copy = t.workspace.context;
	const w = useWorkspace();
	// Cùng URL session với Conversation: dùng cache chung, không poll riêng.
	const session = useApiResource<SessionResponse>(
		w.activeSessionId
			? `/api/sessions/${encodeURIComponent(w.activeSessionId)}`
			: null,
		undefined,
		LIST_MAX_AGE_MS,
	);
	const customerId = session.data?.customer?.customer_id ?? null;
	const base = customerId
		? `/api/customers/${encodeURIComponent(customerId)}`
		: null;
	const customer = useApiResource<CustomerResponse>(
		base,
		undefined,
		LIST_MAX_AGE_MS,
	);
	const memory = useApiPage<MemoryEvent>(
		base && w.contextTab !== "case" ? `${base}/memory-events?limit=50` : null,
		undefined,
		LIST_MAX_AGE_MS,
	);
	const orders = useApiPage<Order>(
		base && w.contextTab === "case" ? `${base}/orders` : null,
		undefined,
		LIST_MAX_AGE_MS,
	);
	const callbacks = useApiPage<Callback>(
		base && w.contextTab === "case" ? `${base}/callbacks` : null,
		undefined,
		LIST_MAX_AGE_MS,
	);
	const { reload: reloadSession } = session;
	const { reload: reloadCustomer } = customer;
	const { reload: reloadMemory } = memory;
	useEffect(() => {
		if (!w.refreshKey) return;
		reloadSession();
		reloadCustomer();
		reloadMemory();
	}, [w.refreshKey, reloadSession, reloadCustomer, reloadMemory]);
	const c = customer.data;
	const journey: TimelineItem[] = memory.items.map((event) => ({
		id: event.event_id,
		title: `${copy.layers[event.layer]}${event.turn_number ? copy.turnSuffix(event.turn_number) : ""}`,
		detail: memoryDetail(event, copy),
		time: formatDateTime(event.occurred_at),
		change:
			event.kind === "fact_superseded" && event.key
				? {
						key: event.key,
						was: factText(event.previous_value),
						now: factText(event.value),
					}
				: undefined,
	}));
	const sources = factSources(memory.items);
	const status = session.data?.identity_status;
	const identity = status
		? {
				cls: IDENTITY_TAG_CLASS[status],
				text: t.workspace.conversation.identity[status],
			}
		: null;
	const verified = status === "resolved";
	const region = c?.region ? (t.common.regions[c.region] ?? c.region) : null;

	return (
		<aside className="card context-card">
			<div className="card-head">
				<div>
					<h2>{copy.title}</h2>
				</div>
				{customerId && (
					<button
						className="btn small"
						type="button"
						onClick={() =>
							w.openModal({
								title: c ? personName(c) : customerId,
								confirmText: t.common.close,
								wide: true,
								body: <CustomerDetails customerId={customerId} />,
							})
						}
					>
						{copy.viewProfile}
					</button>
				)}
			</div>
			<div className="context-tabs" role="tablist">
				{TABS.map((key) => (
					<button
						key={key}
						type="button"
						role="tab"
						id={`context-tab-${key}`}
						aria-selected={w.contextTab === key}
						className={w.contextTab === key ? "active" : undefined}
						onClick={() => w.setContextTab(key)}
					>
						{copy.tabs[key]}
					</button>
				))}
			</div>
			<div
				className="context-body"
				role="tabpanel"
				aria-labelledby={`context-tab-${w.contextTab}`}
			>
				{!w.activeSessionId && <div className="empty">{copy.noSelection}</div>}
				{w.activeSessionId && !session.loading && !customerId && (
					<>
						<div className="identity-box unverified">
							<div className="identity-title">
								<span>! {identity?.text ?? copy.notIdentified}</span>
								<span className="text-xs text-muted">{copy.restricted}</span>
							</div>
							<p>{copy.unidentifiedText}</p>
						</div>
						<div className="section-title">
							<strong>{t.common.callBrief}</strong>
						</div>
						<CallBrief
							key={w.activeSessionId}
							brief={session.data?.call_brief}
						/>
						<SessionDetails session={session.data} />
					</>
				)}
				{customerId && (
					<>
						<DataStatus loading={customer.loading} error={customer.error} />
						{w.contextTab === "overview" && (
							<>
								{c && (
									<div className="profile-top">
										<div
											className="avatar"
											data-tone={avatarTone(c.customer_id)}
										>
											{initials(c.name)}
										</div>
										<div>
											<strong>{personName(c)}</strong>
											<small>
												{c.customer_id}
												{region ? ` · ${region}` : ""}
											</small>
										</div>
									</div>
								)}
								<div
									className={
										verified ? "identity-box" : "identity-box unverified"
									}
								>
									<div className="identity-title">
										<span>
											{verified ? "✓" : "!"}{" "}
											{identity?.text ?? copy.identityUnknown}
										</span>
									</div>
								</div>
								<div className="section-title">
									<strong>{t.common.callBrief}</strong>
								</div>
								<CallBrief
									key={w.activeSessionId}
									brief={session.data?.call_brief}
									facts={c?.profile_facts}
									sources={sources}
									activeSessionId={w.activeSessionId}
									onOpenSession={w.setActiveSessionId}
								/>
								<div className="section-title">
									<strong>{copy.details}</strong>
								</div>
								<div className="kv">
									<div>
										<label>{copy.phone}</label>
										<strong>{c?.phone ?? "—"}</strong>
									</div>
									<div>
										<label>{copy.customerId}</label>
										<strong>{customerId}</strong>
									</div>
									<div>
										<label>{copy.zaloId}</label>
										<strong style={{ overflowWrap: "anywhere" }}>
											{c?.zalo_id ?? "—"}
										</strong>
									</div>
									<div>
										<label>{copy.fbId}</label>
										<strong style={{ overflowWrap: "anywhere" }}>
											{c?.fb_id ?? "—"}
										</strong>
									</div>
									<div>
										<label>{copy.region}</label>
										<strong>{region ?? "—"}</strong>
									</div>
									<div>
										<label>{copy.linkedChannels}</label>
										<strong>
											{c?.linked_channels
												.map((ch) => t.common.channelLabels[ch] ?? ch)
												.join(", ") || "—"}
										</strong>
									</div>
								</div>
								<div className="section-title">
									<strong>{copy.recentMemory}</strong>
									<button
										type="button"
										onClick={() => w.setContextTab("journey")}
									>
										{copy.viewTimeline}
									</button>
								</div>
								<DataStatus
									loading={memory.loading}
									error={memory.error}
									empty={!journey.length}
								/>
								<Timeline items={journey.slice(0, 3)} />
								<SessionDetails session={session.data} />
							</>
						)}
						{w.contextTab === "journey" && (
							<>
								<div className="section-title" style={{ marginTop: 0 }}>
									<strong>{copy.tabs.journey}</strong>
									<span className="tag">{copy.events(journey.length)}</span>
								</div>
								<p className="sub mb-4 text-xs">{copy.timelineNote}</p>
								<DataStatus
									loading={memory.loading}
									error={memory.error}
									empty={!journey.length}
								/>
								<Timeline items={journey} />
							</>
						)}
						{w.contextTab === "case" && (
							<>
								<div className="section-title" style={{ marginTop: 0 }}>
									<strong>{copy.orders}</strong>
									<span className="tag">{orders.items.length}</span>
								</div>
								<DataStatus
									loading={orders.loading}
									error={orders.error}
									empty={!orders.items.length}
								/>
								{orders.items.map((order) => (
									<div
										className="case"
										key={order.order_id}
										style={{ marginBottom: 10 }}
									>
										<div className="case-icon">
											<Icon name="box" />
										</div>
										<div>
											<strong>
												{order.order_id} · {fmtVND(order.total_vnd)}
											</strong>
											<small>
												{order.status ?? "—"} · {order.order_date ?? "—"}
											</small>
											{order.items.map((item) => (
												<small
													key={`${item.sku}-${item.variant_sku ?? ""}`}
													style={{ marginTop: 4 }}
												>
													{item.name ?? item.sku} × {item.quantity}
												</small>
											))}
										</div>
									</div>
								))}
								<div className="section-title">
									<strong>{copy.callbacks}</strong>
									<span className="tag">{callbacks.items.length}</span>
								</div>
								<DataStatus
									loading={callbacks.loading}
									error={callbacks.error}
									empty={!callbacks.items.length}
								/>
								{callbacks.items.map((cb) => (
									<div
										className="case"
										key={cb.callback_id}
										style={{ marginBottom: 10 }}
									>
										<div className="case-icon">
											<Icon name="clock" />
										</div>
										<div>
											<strong>{formatDateTime(cb.scheduled_at)}</strong>
											<small>
												{cb.status ?? "—"}
												{cb.source_session_id
													? ` · ${cb.source_session_id}`
													: ""}
											</small>
										</div>
									</div>
								))}
							</>
						)}
					</>
				)}
			</div>
		</aside>
	);
}
