"use client";
import { useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { DataStatus, Kpis, LoadMore, useApiPage, useApiResource } from "@/lib/api-data";
import { Icon } from "@/lib/icons";
import type { PolicyDetail, PolicyItem } from "@/types/api";

type Sort = "effective-desc" | "effective-asc" | "title-asc";

const VISIBILITY_LABELS: Record<PolicyItem["visibility"], string> = {
	agent: "Agent only",
	customer: "Customer-facing",
	expired: "Historical",
};

function PolicyContent({ policyId }: { policyId: string }) {
	const detail = useApiResource<PolicyDetail>(`/api/policies/${encodeURIComponent(policyId)}`);
	const p = detail.data;
	const archived = p?.status === "expired";
	return (
		<>
			<DataStatus loading={detail.loading} error={detail.error} />
			{p && (
				<>
					<div className="policy-badges" style={{ margin: "0 0 14px" }}>
						<span className={archived ? "tag amber" : "tag green"}>
							{archived ? "Archived version · read-only" : "Current version"}
						</span>
						<span className="tag">{p.policy_id}</span>
						<span className="tag">{VISIBILITY_LABELS[p.visibility]}</span>
					</div>
					{archived && (
						<div className="policy-archive-note" style={{ marginBottom: 14 }}>
							Historical lookup only, for orders placed before the change. Do not use this version to
							answer a new customer request.
						</div>
					)}
					<div className="catalog-detail">
						<div className="detail-block">
							<label>Effective from</label>
							<strong>{p.effective_from ?? "—"}</strong>
						</div>
						<div className="detail-block">
							<label>Effective until</label>
							<strong>{p.effective_to ?? "Now"}</strong>
						</div>
						<div className="detail-block full">
							<label>Policy text</label>
							<div className="policy-text">{p.content}</div>
						</div>
						<div className="detail-block full">
							<label>Version history for this policy</label>
							<div className="policy-version-list">
								{p.versions.length ? (
									p.versions.map((v) => (
										<div className="policy-version-item" key={v.effective_from}>
											<div>
												<strong>
													{v.effective_from} → {v.effective_to ?? "nay"}
												</strong>
												<small>{v.effective_to ? "Superseded" : "In effect"}</small>
											</div>
										</div>
									))
								) : (
									<strong>—</strong>
								)}
							</div>
						</div>
					</div>
				</>
			)}
		</>
	);
}

function sortPolicies(items: PolicyItem[], sort: Sort) {
	const date = (p: PolicyItem) => p.effective_from ?? "";
	return [...items].sort((a, b) =>
		sort === "title-asc"
			? a.title.localeCompare(b.title) || date(b).localeCompare(date(a))
			: sort === "effective-asc"
				? date(a).localeCompare(date(b))
				: date(b).localeCompare(date(a)),
	);
}

export function PoliciesView() {
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const [sort, setSort] = useState<Sort>("effective-desc");
	const data = useApiPage<PolicyItem>("/api/policies?limit=100");
	const matches = sortPolicies(
		data.items.filter((p) => [p.policy_id, p.title].join(" ").toLowerCase().includes(q.toLowerCase())),
		sort,
	);
	const cur = matches.filter((p) => p.status === "current");
	const arc = matches.filter((p) => p.status === "expired");
	const card = (p: PolicyItem) => {
		const archived = p.status === "expired";
		return (
			<article className={archived ? "catalog-card policy-card archived" : "catalog-card policy-card"} key={p.policy_id}>
				<div className="policy-title-row">
					<div className="policy-icon">
						<Icon name={archived ? "archive" : "doc"} />
					</div>
					<div style={{ minWidth: 0, flex: 1 }}>
						<h2>{p.title}</h2>
						<div className="policy-id">{p.policy_id}</div>
						<div className="policy-badges">
							<span className={archived ? "tag amber" : "tag green"}>
								{archived ? "Archived / read-only" : "Current / effective"}
							</span>
							<span className="tag">{VISIBILITY_LABELS[p.visibility]}</span>
						</div>
					</div>
				</div>
				<div className="policy-meta">
					<div>
						<label>Effective from</label>
						<strong>{p.effective_from ?? "—"}</strong>
					</div>
					<div>
						<label>Effective until</label>
						<strong>{p.effective_to ?? "Now"}</strong>
					</div>
				</div>
				{archived && (
					<div className="policy-archive-note">
						Historical record for orders before the change. Do not use as the current rule.
					</div>
				)}
				<div className="card-foot">
					<small style={{ color: "var(--muted)" }}>{archived ? "Historical lookup" : "Current reference"}</small>
					<button
						className="btn small"
						type="button"
						onClick={() =>
							w.openModal({
								title: p.title,
								confirmText: "Close",
								body: <PolicyContent policyId={p.policy_id} />,
							})
						}
					>
						{archived ? "View archived version ↗" : "View policy ↗"}
					</button>
				</div>
			</article>
		);
	};
	return (
		<>
			<div className="page-head">
				<div>
					<h1>Store policies</h1>
					<p className="sub">
						A versioned policy library. Current rules are separated from expired versions; internal
						documents are never shown.
					</p>
				</div>
				<span className="demo-pill">Live policy library</span>
			</div>
			<Kpis
				items={[
					{ label: "Current policies", value: data.items.filter((p) => p.status === "current").length, note: "Use for new customer answers", icon: "check" },
					{ label: "Archived versions", value: data.items.filter((p) => p.status === "expired").length, note: "Kept for historical lookup", icon: "archive" },
					{ label: "Customer-facing", value: data.items.filter((p) => p.visibility === "customer").length, note: "Can be quoted to customers", icon: "user" },
					{ label: "Agent only", value: data.items.filter((p) => p.visibility === "agent").length, note: "Guidance for agents", icon: "layers" },
				]}
			/>
			<div className="catalog-toolbar policy-toolbar">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder="Search policy title or ID…"
						aria-label="Search policies"
					/>
				</div>
				<select className="catalog-select" value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Sort">
					<option value="effective-desc">Newest effective first</option>
					<option value="effective-asc">Oldest effective first</option>
					<option value="title-asc">Policy title A–Z</option>
				</select>
			</div>
			<DataStatus loading={data.loading && !data.items.length} error={data.error} />
			<div className="policy-section-head">
				<div>
					<h2>Current policies</h2>
					<p className="sub">Use these versions for new customer interactions.</p>
				</div>
				<span className="tag green">{cur.length} current</span>
			</div>
			<div className="customer-grid">
				{cur.map(card)}
				{!data.loading && !cur.length && <div className="empty">No current policies match this search.</div>}
			</div>
			<div className="policy-section-head archive-head">
				<div>
					<h2>Archived policy versions</h2>
					<p className="sub">Read-only history for disputes and checking which rule applied to an earlier order.</p>
				</div>
				<span className="tag amber">{arc.length} archived</span>
			</div>
			<div className="customer-grid">
				{arc.map(card)}
				{!data.loading && !arc.length && <div className="empty">No archived versions match this search.</div>}
			</div>
			<LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
		</>
	);
}
