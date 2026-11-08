"use client";
import { useEffect, useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { CHANNEL_LABELS, DataStatus, LoadMore, formatDateTime, initials, useApiPage } from "@/lib/api-data";
import type { CustomerListItem } from "@/types/api";

export function CustomersView() {
	const w = useWorkspace();
	const [q, setQ] = useState(w.customerSearch);
	const [query, setQuery] = useState(w.customerSearch);
	useEffect(() => {
		const timer = window.setTimeout(() => setQuery(q.trim()), 250);
		return () => window.clearTimeout(timer);
	}, [q]);
	const data = useApiPage<CustomerListItem>(
		`/api/customers?limit=12${query ? `&query=${encodeURIComponent(query)}` : ""}`,
	);
	return (
		<>
			<div className="page-head">
				<div>
					<h1>Customers</h1>
					<p className="sub">Customer profiles from the CRM. Phone numbers are masked.</p>
				</div>
				<button className="btn" type="button" onClick={() => w.setView("workspace")}>
					← Back to workspace
				</button>
			</div>
			<div className="card" style={{ marginBottom: 15, padding: 12 }}>
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => {
							setQ(e.target.value);
							w.setCustomerSearch(e.target.value);
						}}
						placeholder="Search customer name, ID, or phone digits…"
						aria-label="Search customers"
					/>
				</div>
			</div>
			<DataStatus loading={data.loading && !data.items.length} error={data.error} />
			<div className="customer-grid">
				{!data.loading && !data.error && !data.items.length && <div className="empty">No customers found.</div>}
				{data.items.map((c) => (
					<div className="customer-card" key={c.customer_id}>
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
						<p>{c.phone_masked ?? "No phone"}</p>
						<div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 13 }}>
							{c.linked_channels.map((ch) => (
								<span className="tag blue" key={ch}>
									{CHANNEL_LABELS[ch] ?? ch}
								</span>
							))}
							<span className="tag">{c.session_count} sessions</span>
						</div>
						<div className="card-foot">
							<small style={{ color: "var(--muted)" }}>Latest: {formatDateTime(c.last_session_at)}</small>
							<button
								className="btn small"
								type="button"
								disabled={!c.session_count}
								onClick={() => {
									w.setCustomerFilter(c.customer_id);
									w.setActiveSessionId(null);
									w.setContextTab("journey");
									w.setView("workspace");
								}}
							>
								Open workspace ↗
							</button>
						</div>
					</div>
				))}
			</div>
			<LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
		</>
	);
}
