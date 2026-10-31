"use client";
import { DataStatus, CHANNEL_LABELS, fmtVND, formatDateTime, initials, useApiPage, useApiResource } from "@/lib/api-data";
import type { Callback, CallBriefSummary, CustomerResponse, MemoryEvent, Order, SessionResponse } from "@/types/api";
import { useWorkspace } from "./workspace-provider";

const LAYER_LABELS: Record<MemoryEvent["layer"], string> = {
	working: "Lượt",
	profile: "Hồ sơ",
	episodic: "Tóm tắt phiên",
	system: "Hệ thống",
};

export function Timeline({
	items,
}: {
	items: { title: string; detail: string; time: string; id: string }[];
}) {
	return (
		<div className="relative pl-4">
			<span className="absolute bottom-2 left-1 top-2 w-px bg-[#e2e7f0]" />
			{items.map((h) => (
				<div key={h.id} className="relative pb-4 pl-2">
					<span className="absolute -left-[13px] top-1 h-[7px] w-[7px] rounded-full bg-[#9caaf2]" />
					<strong className="block text-[10px]">{h.title}</strong>
					<p className="mt-1 text-[10px] text-[#6f7a8c]">{h.detail}</p>
					<small className="mt-1 block text-[9px] text-[#a0a8b4]">{h.time}</small>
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

function CallBrief({ brief }: { brief: CallBriefSummary | null | undefined }) {
	if (!brief) return <p className="mt-1.5 text-[11px] text-[#6b7788]">Chưa có Call Brief cho phiên này.</p>;
	return (
		<div className="mt-1.5 space-y-1.5 rounded-[11px] border bg-[#fbfcff] p-3 text-[11px] text-[#4b586b]">
			<p>
				{brief.has_history ? "Khách quay lại" : "Chưa có lịch sử"}
				{typeof brief.latency_ms === "number" ? ` · ${brief.latency_ms} ms` : ""}
			</p>
			{brief.current_need && <p>Nhu cầu: {brief.current_need}</p>}
			{brief.recent_sessions.map((item, index) => (
				<p key={`${item.date}-${index}`}>
					{item.date.slice(0, 10)}: {item.summary}
					{item.outcome ? ` (${item.outcome})` : ""}
				</p>
			))}
			{brief.stale_warnings?.map((warning) => (
				<p key={warning} className="text-[#a56809]">Lưu ý: {warning}</p>
			))}
			{brief.open_blockers.map((blocker) => (
				<p key={blocker} className="text-[#a56809]">Cần xác nhận lại: {blocker}</p>
			))}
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

	return (
		<aside className="flex flex-col overflow-hidden rounded-2xl bg-white">
			<div className="flex items-center justify-between border-b px-4 py-4">
				<div>
					<h2 className="text-[15px] font-semibold">Customer context</h2>
				</div>
				{customerId && (
					<button
						type="button"
						onClick={() => {
							w.setCustomerSearch(customerId);
							w.setView("customers");
						}}
						className="rounded-lg border px-2 py-1.5 text-[11px] font-semibold"
					>
						View profile ↗
					</button>
				)}
			</div>
			<div className="flex border-b px-3">
				{(["overview", "journey", "case"] as const).map((t) => (
					<button
						key={t}
						type="button"
						onClick={() => w.setContextTab(t)}
						className={`border-b-2 px-2.5 py-2.5 text-[11px] font-bold ${w.contextTab === t ? "border-[#3859d7] text-[#3859d7]" : "border-transparent text-[#7a8494]"}`}
					>
						{t === "overview" ? "Overview" : t === "journey" ? "Memory timeline" : "Orders & callbacks"}
					</button>
				))}
			</div>
			<div className="max-h-[690px] overflow-auto p-4">
				{!w.activeSessionId && <p className="text-[11px] text-[#6b7788]">No interaction selected.</p>}
				{w.activeSessionId && !session.loading && !customerId && (
					<div>
						<p className="mb-3 text-[11px] text-[#6b7788]">Khách chưa được nhận diện trong phiên này.</p>
						<strong className="text-[11px]">Call Brief</strong>
						<CallBrief brief={session.data?.call_brief} />
					</div>
				)}
				{customerId && (
					<>
						<DataStatus loading={customer.loading} error={customer.error} />
						{c && (
							<div className="mb-4 flex items-center gap-2.5">
								<div className="grid h-[42px] w-[42px] place-items-center rounded-full bg-[#e6eaff] font-bold text-[#334ab5]">
									{initials(c.name)}
								</div>
								<div>
									<strong className="block text-[13px]">
										{[c.honorific, c.name].filter(Boolean).join(" ") || c.customer_id}
									</strong>
									<small className="text-[10px] text-[#6b7788]">
										{c.customer_id}
										{c.region ? ` · ${c.region}` : ""}
									</small>
								</div>
							</div>
						)}
						{w.contextTab === "overview" && (
							<div>
								<strong className="text-[11px]">Call Brief</strong>
								<CallBrief brief={session.data?.call_brief} />
								<div className="mt-4 grid grid-cols-2 gap-3 text-[11px]">
									<div>
										<label className="text-[10px] text-[#8a94a4]">Phone</label>
										<strong className="block">{c?.phone_masked ?? "—"}</strong>
									</div>
									<div>
										<label className="text-[10px] text-[#8a94a4]">Linked channels</label>
										<strong className="block">
											{c?.linked_channels.map((ch) => CHANNEL_LABELS[ch] ?? ch).join(", ") || "—"}
										</strong>
									</div>
								</div>
								{c && c.profile_facts.length > 0 && (
									<div className="mt-4">
										<strong className="text-[11px]">Profile memory</strong>
										<ul className="mt-1.5 space-y-1 text-[11px] text-[#4b586b]">
											{c.profile_facts.map((fact) => (
												<li key={fact.key}>
													{fact.key}: {JSON.stringify(fact.value)}
												</li>
											))}
										</ul>
									</div>
								)}
								<div className="mt-4">
									<strong className="text-[11px]">Recent memory</strong>
								</div>
								<div className="mt-2">
									<Timeline items={journey.slice(0, 3)} />
								</div>
							</div>
						)}
						{w.contextTab === "journey" && (
							<>
								<DataStatus loading={memory.loading} error={memory.error} empty={!journey.length} />
								<Timeline items={journey} />
							</>
						)}
						{w.contextTab === "case" && (
							<div className="space-y-4 text-[11px] text-[#4b586b]">
								<div>
									<strong>Orders</strong>
									<DataStatus loading={orders.loading} error={orders.error} empty={!orders.items.length} />
									{orders.items.map((order) => (
										<div key={order.order_id} className="mt-2 rounded-[10px] border p-2.5">
											<strong>{order.order_id}</strong> · {order.status ?? "—"} · {order.order_date ?? "—"}
											<p className="mt-1">{fmtVND(order.total_vnd)}</p>
											<ul className="mt-1 list-disc pl-4">
												{order.items.map((item) => (
													<li key={`${item.sku}-${item.variant_sku ?? ""}`}>
														{item.name ?? item.sku} × {item.quantity}
													</li>
												))}
											</ul>
										</div>
									))}
								</div>
								<div>
									<strong>Callbacks</strong>
									<DataStatus loading={callbacks.loading} error={callbacks.error} empty={!callbacks.items.length} />
									{callbacks.items.map((cb) => (
										<p key={cb.callback_id} className="mt-2">
											{formatDateTime(cb.scheduled_at)} · {cb.status ?? "—"}
										</p>
									))}
								</div>
							</div>
						)}
					</>
				)}
			</div>
		</aside>
	);
}
