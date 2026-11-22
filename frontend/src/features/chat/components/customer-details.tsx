"use client";
import {
	DataStatus,
	avatarTone,
	fmtVND,
	formatDateTime,
	initials,
	personName,
	useApiPage,
	useApiResource,
} from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { Callback, CustomerResponse, MemoryEvent, Order, SessionListItem } from "@/types/api";
import { StatusTag, sessionLabel } from "./inbox";

function factValue(value: unknown) {
	return typeof value === "string" ? value : JSON.stringify(value);
}

/**
 * Durable customer summary for the details modal: contact, remembered profile facts,
 * episodic session summaries, recent sessions, orders and callbacks — not single-turn data.
 */
export function CustomerDetails({
	customerId,
	sessionCount,
	lastSessionAt,
	onOpenConversations,
}: {
	customerId: string;
	sessionCount?: number;
	lastSessionAt?: string | null;
	onOpenConversations?: () => void;
}) {
	const { t } = useI18n();
	const copy = t.customers;
	const p = copy.profile;
	const base = `/api/customers/${encodeURIComponent(customerId)}`;
	const customer = useApiResource<CustomerResponse>(base);
	const episodes = useApiPage<MemoryEvent>(`${base}/memory-events?layer=episodic&limit=5`);
	const sessions = useApiPage<SessionListItem>(`/api/sessions?customer_id=${encodeURIComponent(customerId)}&limit=5`);
	const orders = useApiPage<Order>(`${base}/orders`);
	const callbacks = useApiPage<Callback>(`${base}/callbacks`);
	const c = customer.data;
	const none = t.common.notAvailable;
	const region = c?.region ? (t.common.regions[c.region] ?? c.region) : null;
	const spent = orders.items.reduce((sum, order) => sum + order.total_vnd, 0);
	const contact: { label: string; value: string | null | undefined }[] = [
		{ label: t.common.channelLabels.hotline, value: c?.phone },
		{ label: t.common.channelLabels.zalo_oa, value: c?.zalo_id },
		{ label: t.common.channelLabels.chat_fanpage, value: c?.fb_id },
	];
	const stats = [
		{ label: p.statSessions, value: String(sessionCount ?? sessions.items.length) },
		{ label: p.statLastContact, value: lastSessionAt ? formatDateTime(lastSessionAt) : none },
		{ label: p.statOrders, value: orders.items.length ? `${orders.items.length} · ${fmtVND(spent)}` : "0" },
		{ label: p.statCallbacks, value: String(callbacks.items.length) },
	];

	return (
		<div className="detail-sheet">
			<DataStatus loading={customer.loading && !c} error={customer.error} />
			{c && (
				<header className="sheet-hero">
					<div className="avatar sheet-avatar" data-tone={avatarTone(c.customer_id)}>
						{initials(c.name)}
					</div>
					<div className="sheet-hero-text">
						<h3>{personName(c)}</h3>
						<small>
							{c.customer_id}
							{region ? ` · ${region}` : ""}
						</small>
						<div className="catalog-meta">
							{c.linked_channels.map((ch) => (
								<span className="tag blue" key={ch}>
									{t.common.channelLabels[ch] ?? ch}
								</span>
							))}
						</div>
					</div>
					{onOpenConversations && Boolean(sessionCount) && (
						<button className="btn small" type="button" onClick={onOpenConversations}>
							{copy.openWorkspace}
						</button>
					)}
				</header>
			)}
			<div className="sheet-stats">
				{stats.map((s) => (
					<div key={s.label}>
						<label>{s.label}</label>
						<strong>{s.value}</strong>
					</div>
				))}
			</div>
			<section className="sheet-section">
				<h4>{p.contact}</h4>
				<div className="contact-list">
					{contact.map((item) => (
						<div key={item.label}>
							<span>{item.label}</span>
							<strong className={item.value ? undefined : "is-empty"}>{item.value || none}</strong>
						</div>
					))}
				</div>
			</section>
			<section className="sheet-section">
				<h4>{p.factsTitle}</h4>
				<p className="sheet-note">{p.factsNote}</p>
				{c?.profile_facts.length ? (
					<ul className="fact-list">
						{c.profile_facts.map((fact) => (
							<li key={fact.key}>
								<span>{fact.key}</span>
								<strong>{factValue(fact.value)}</strong>
								{fact.valid_until && <small>{p.validUntil(fact.valid_until.slice(0, 10))}</small>}
							</li>
						))}
					</ul>
				) : (
					<p className="sheet-empty">{p.noFacts}</p>
				)}
			</section>
			<section className="sheet-section">
				<h4>{p.episodesTitle}</h4>
				<DataStatus loading={episodes.loading && !episodes.items.length} error={episodes.error} />
				{episodes.items.length ? (
					<ul className="episode-list">
						{episodes.items.map((event) => (
							<li key={event.event_id}>
								<small>{formatDateTime(event.occurred_at)}</small>
								<p>{event.summary}</p>
							</li>
						))}
					</ul>
				) : (
					!episodes.loading && <p className="sheet-empty">{p.noEpisodes}</p>
				)}
			</section>
			<section className="sheet-section">
				<h4>{p.historyTitle}</h4>
				<DataStatus loading={sessions.loading && !sessions.items.length} error={sessions.error} />
				{sessions.items.length ? (
					<ul className="history-list">
						{sessions.items.map((s) => (
							<li key={s.session_id}>
								<div>
									<strong>{formatDateTime(s.started_at)}</strong>
									<small>
										{t.common.channelLabels[s.channel ?? ""] ?? s.channel} · {p.turns(s.turn_count)}
										{s.outcome ? ` · ${t.common.outcomes[s.outcome] ?? s.outcome}` : ""}
									</small>
									{s.last_message_preview && <p>{s.last_message_preview}</p>}
								</div>
								<StatusTag label={sessionLabel(s)} />
							</li>
						))}
					</ul>
				) : (
					!sessions.loading && <p className="sheet-empty">{p.noHistory}</p>
				)}
			</section>
			<div className="sheet-columns">
				<section className="sheet-section">
					<h4>{p.ordersTitle}</h4>
					{orders.items.length ? (
						<ul className="history-list">
							{orders.items.slice(0, 4).map((order) => (
								<li key={order.order_id}>
									<div>
										<strong>
											{order.order_id} · {fmtVND(order.total_vnd)}
										</strong>
										<small>
											{order.order_date ?? "—"} · {order.status ?? "—"}
										</small>
									</div>
								</li>
							))}
						</ul>
					) : (
						!orders.loading && <p className="sheet-empty">{p.noOrders}</p>
					)}
				</section>
				<section className="sheet-section">
					<h4>{p.callbacksTitle}</h4>
					{callbacks.items.length ? (
						<ul className="history-list">
							{callbacks.items.slice(0, 4).map((cb) => (
								<li key={cb.callback_id}>
									<div>
										<strong>{formatDateTime(cb.scheduled_at)}</strong>
										<small>{cb.status ?? "—"}</small>
									</div>
								</li>
							))}
						</ul>
					) : (
						!callbacks.loading && <p className="sheet-empty">{p.noCallbacks}</p>
					)}
				</section>
			</div>
		</div>
	);
}
