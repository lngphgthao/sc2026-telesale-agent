"use client";
import { DataStatus, CHANNEL_LABELS, fmtVND, formatDateTime, initials, useApiPage, useApiResource } from "@/lib/api-data";
import { Icon } from "@/lib/icons";
import type { Callback, CallBriefSummary, CustomerResponse, MemoryEvent, Order, SessionResponse } from "@/types/api";
import { IDENTITY_TAGS } from "./conversation";
import { useWorkspace, type ContextTab } from "./workspace-provider";

const LAYER_LABELS: Record<MemoryEvent["layer"], string> = {
	working: "Lượt",
	profile: "Hồ sơ",
	episodic: "Tóm tắt phiên",
	system: "Hệ thống",
};
const TABS: { key: ContextTab; label: string }[] = [
	{ key: "overview", label: "Overview" },
	{ key: "journey", label: "Memory timeline" },
	{ key: "case", label: "Orders & callbacks" },
];
const NOT_CONNECTED = "Memory edits are not connected yet";

type TimelineItem = { title: string; detail: string; time: string; id: string };

export function Timeline({ items }: { items: TimelineItem[] }) {
	return (
		<div className="timeline">
			{items.map((h) => (
				<div className="timeline-item" key={h.id}>
					<strong>{h.title}</strong>
					<p>{h.detail}</p>
					<small>{h.time}</small>
				</div>
			))}
		</div>
	);
}

function memoryDetail(event: MemoryEvent) {
	if (event.kind === "fact_set" || event.kind === "fact_superseded") {
		const previous = event.kind === "fact_superseded" ? ` (trước: ${JSON.stringify(event.previous_value)})` : "";
		return `${event.key} = ${JSON.stringify(event.value)}${previous}`;
	}
	return event.summary;
}

function factText(value: unknown) {
	return typeof value === "string" ? value : JSON.stringify(value);
}

function CallBrief({ brief, chips }: { brief: CallBriefSummary | null | undefined; chips: string[] }) {
	if (!brief) return <p className="sub" style={{ fontSize: 12 }}>Chưa có Call Brief cho phiên này.</p>;
	return (
		<div className="brief call-brief">
			<div className="brief-label">
				{brief.has_history ? "Khách quay lại" : "Chưa có lịch sử"}
				{typeof brief.latency_ms === "number" ? ` · ${brief.latency_ms} ms` : ""}
			</div>
			<p>{brief.current_need ? `Nhu cầu: ${brief.current_need}` : "Chưa có nhu cầu mới trong phiên này."}</p>
			{brief.recent_sessions.map((item, index) => (
				<p key={`${item.date}-${index}`} style={{ marginTop: 6 }}>
					{item.date.slice(0, 10)}: {item.summary}
					{item.outcome ? ` (${item.outcome})` : ""}
				</p>
			))}
			{brief.stale_warnings?.map((warning) => (
				<p key={warning} style={{ marginTop: 6 }}>⚠ Lưu ý: {warning}</p>
			))}
			{brief.open_blockers.map((blocker) => (
				<p key={blocker} style={{ marginTop: 6 }}>⚠ Cần xác nhận lại: {blocker}</p>
			))}
			{chips.length > 0 && (
				<div className="mem-chips">
					{chips.map((chip) => (
						<span key={chip}>{chip}</span>
					))}
				</div>
			)}
		</div>
	);
}

export function ContextPanel() {
	const w = useWorkspace();
	const session = useApiResource<SessionResponse>(
		w.activeSessionId ? `/api/sessions/${encodeURIComponent(w.activeSessionId)}` : null,
	);
	const customerId = session.data?.customer?.customer_id ?? null;
	const base = customerId ? `/api/customers/${encodeURIComponent(customerId)}` : null;
	const customer = useApiResource<CustomerResponse>(base);
	const memory = useApiPage<MemoryEvent>(base && w.contextTab !== "case" ? `${base}/memory-events?limit=50` : null);
	const orders = useApiPage<Order>(base && w.contextTab === "case" ? `${base}/orders` : null);
	const callbacks = useApiPage<Callback>(base && w.contextTab === "case" ? `${base}/callbacks` : null);
	const c = customer.data;
	const journey = memory.items.map((event) => ({
		id: event.event_id,
		title: `${LAYER_LABELS[event.layer]}${event.turn_number ? ` · lượt ${event.turn_number}` : ""}`,
		detail: memoryDetail(event),
		time: formatDateTime(event.occurred_at),
	}));
	const identity = session.data?.identity_status ? IDENTITY_TAGS[session.data.identity_status] : null;
	const verified = session.data?.identity_status === "resolved";
	const chips = (c?.profile_facts ?? []).slice(0, 4).map((fact) => `${fact.key} · ${factText(fact.value)}`);

	return (
		<aside className="card context-card">
			<div className="card-head">
				<div>
					<h2>Customer context</h2>
					<div className="mutedline">The essentials, at a glance</div>
				</div>
				{customerId && (
					<button
						className="btn small"
						type="button"
						onClick={() => {
							w.setCustomerSearch(customerId);
							w.setView("customers");
						}}
					>
						View profile ↗
					</button>
				)}
			</div>
			<div className="context-tabs">
				{TABS.map((t) => (
					<button
						key={t.key}
						type="button"
						className={w.contextTab === t.key ? "active" : undefined}
						onClick={() => w.setContextTab(t.key)}
					>
						{t.label}
					</button>
				))}
			</div>
			<div className="context-body">
				{!w.activeSessionId && <div className="empty">No interaction selected.</div>}
				{w.activeSessionId && !session.loading && !customerId && (
					<>
						<div className="identity-box unverified">
							<div className="identity-title">
								<span>! {identity?.text ?? "Customer not identified"}</span>
								<span style={{ fontSize: 10 }}>Restricted</span>
							</div>
							<p>Khách chưa được nhận diện trong phiên này. Chỉ hiển thị Call Brief.</p>
						</div>
						<div className="section-title">
							<strong>Call Brief</strong>
						</div>
						<CallBrief brief={session.data?.call_brief} chips={[]} />
					</>
				)}
				{customerId && (
					<>
						<DataStatus loading={customer.loading} error={customer.error} />
						{w.contextTab === "overview" && (
							<>
								{c && (
									<div className="profile-top">
										<div className="avatar">{initials(c.name)}</div>
										<div>
											<strong>{[c.honorific, c.name].filter(Boolean).join(" ") || c.customer_id}</strong>
											<small>
												{c.customer_id}
												{c.region ? ` · ${c.region}` : ""}
											</small>
										</div>
									</div>
								)}
								<div className={verified ? "identity-box" : "identity-box unverified"}>
									<div className="identity-title">
										<span>{verified ? "✓" : "!"} {identity?.text ?? "Identity unknown"}</span>
										<span style={{ fontSize: 10 }}>{verified ? "Confirmed" : "Restricted"}</span>
									</div>
									<p>
										{verified
											? "Danh tính đã khớp hồ sơ. Chỉ dùng ngữ cảnh liên quan tới yêu cầu."
											: "Chưa xác nhận danh tính; trợ lý không nạp bộ nhớ của hồ sơ khác."}
									</p>
								</div>
								<div className="section-title">
									<strong>Call Brief</strong>
									<span className="tag blue">Live</span>
								</div>
								<CallBrief brief={session.data?.call_brief} chips={chips} />
								<div className="section-title">
									<strong>Customer details</strong>
									<button type="button" disabled title={NOT_CONNECTED}>
										Propose memory edit
									</button>
								</div>
								<div className="kv">
									<div>
										<label>Phone</label>
										<strong>{c?.phone_masked ?? "—"}</strong>
									</div>
									<div>
										<label>Customer ID</label>
										<strong>{customerId}</strong>
									</div>
									<div>
										<label>Region</label>
										<strong>{c?.region ?? "—"}</strong>
									</div>
									<div>
										<label>Linked channels</label>
										<strong>{c?.linked_channels.map((ch) => CHANNEL_LABELS[ch] ?? ch).join(", ") || "—"}</strong>
									</div>
								</div>
								<div className="section-title">
									<strong>Recent memory</strong>
									<button type="button" onClick={() => w.setContextTab("journey")}>
										View timeline ↗
									</button>
								</div>
								<DataStatus loading={memory.loading} error={memory.error} empty={!journey.length} />
								<Timeline items={journey.slice(0, 3)} />
							</>
						)}
						{w.contextTab === "journey" && (
							<>
								<div className="section-title" style={{ marginTop: 0 }}>
									<strong>Memory timeline</strong>
									<span className="tag">{journey.length} events</span>
								</div>
								<p className="sub" style={{ fontSize: 10, marginBottom: 15 }}>
									Mỗi sự kiện bộ nhớ ghi lại điều gì được lưu và lúc nào; transcript các phiên không bị gộp.
								</p>
								<DataStatus loading={memory.loading} error={memory.error} empty={!journey.length} />
								<Timeline items={journey} />
							</>
						)}
						{w.contextTab === "case" && (
							<>
								<div className="section-title" style={{ marginTop: 0 }}>
									<strong>Orders</strong>
									<span className="tag">{orders.items.length}</span>
								</div>
								<DataStatus loading={orders.loading} error={orders.error} empty={!orders.items.length} />
								{orders.items.map((order) => (
									<div className="case" key={order.order_id} style={{ marginBottom: 10 }}>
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
												<small key={`${item.sku}-${item.variant_sku ?? ""}`} style={{ marginTop: 4 }}>
													{item.name ?? item.sku} × {item.quantity}
												</small>
											))}
										</div>
									</div>
								))}
								<div className="section-title">
									<strong>Callbacks</strong>
									<span className="tag">{callbacks.items.length}</span>
								</div>
								<DataStatus loading={callbacks.loading} error={callbacks.error} empty={!callbacks.items.length} />
								{callbacks.items.map((cb) => (
									<div className="case" key={cb.callback_id} style={{ marginBottom: 10 }}>
										<div className="case-icon">
											<Icon name="clock" />
										</div>
										<div>
											<strong>{formatDateTime(cb.scheduled_at)}</strong>
											<small>
												{cb.status ?? "—"}
												{cb.source_session_id ? ` · ${cb.source_session_id}` : ""}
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
