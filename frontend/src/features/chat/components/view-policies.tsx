"use client";
import { useState, type ReactNode } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { KnowledgeGapCard } from "./knowledge-gap-card";
import {
	CATALOG_MAX_AGE_MS,
	DataStatus,
	Kpis,
	LoadMore,
	SkeletonCards,
	daysBetween,
	useApiPage,
	useApiResource,
} from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/lib/icons";
import type { PolicyDetail, PolicyItem } from "@/types/api";

type Sort = "effective-desc" | "effective-asc" | "title-asc";

/** ``## [DT-01] Thời hạn đổi trả`` → mã mục + tiêu đề. */
const SECTION_RE = /^##\s+\[([^\]]+)\]\s*(.+)$/gm;
const HEADING_RE = /^\[([^\]]+)\]\s*(.*)$/;

function sectionId(code: string) {
	return `policy-sec-${code.replace(/[^\w-]/g, "")}`;
}

/** Bỏ tiêu đề ``#`` (đã là tiêu đề modal) và ghi chú gán nhãn RAG (``chunk_id``/Recall@k) không dành cho người đọc. */
function readableBody(content: string) {
	return content
		.replace(/^#\s.*$/m, "")
		.split(/\n{2,}/)
		.filter((block) => !/chunk_id|Recall@k/.test(block))
		.join("\n\n")
		.trim();
}

function textOf(children: ReactNode): string | null {
	if (typeof children === "string") return children;
	if (Array.isArray(children) && children.every((c) => typeof c === "string"))
		return children.join("");
	return null;
}

const DOC_COMPONENTS: Components = {
	h2: ({ node: _node, children, ...props }) => {
		const match = HEADING_RE.exec(textOf(children) ?? "");
		if (!match) return <h2 {...props}>{children}</h2>;
		return (
			<h2 {...props} id={sectionId(match[1])}>
				<span className="policy-code">{match[1]}</span>
				{match[2]}
			</h2>
		);
	},
	a: ({ node: _node, ...props }) => (
		<a {...props} target="_blank" rel="noopener noreferrer" />
	),
	table: ({ node: _node, ...props }) => (
		<div className="policy-table">
			<table {...props} />
		</div>
	),
};

function PolicyDocument({ content }: { content: string }) {
	const { t } = useI18n();
	const copy = t.policies.detail;
	const sections = [...content.matchAll(SECTION_RE)].map((m) => ({
		code: m[1],
		title: m[2],
	}));
	return (
		<>
			{sections.length > 1 && (
				<nav className="policy-toc" aria-label={copy.contents}>
					<div className="policy-toc-head">
						<strong>{copy.contents}</strong>
						<span>{copy.sections(sections.length)}</span>
					</div>
					<div className="policy-toc-list">
						{sections.map((s) => (
							<button
								key={s.code}
								type="button"
								title={s.title}
								onClick={() =>
									document
										.getElementById(sectionId(s.code))
										?.scrollIntoView({ behavior: "smooth", block: "start" })
								}
							>
								<span className="policy-code">{s.code}</span>
								{s.title}
							</button>
						))}
					</div>
				</nav>
			)}
			{copy.contentLanguage && (
				<p className="source-note">{copy.contentLanguage}</p>
			)}
			<article className="policy-doc" lang="vi">
				<ReactMarkdown remarkPlugins={[remarkGfm]} components={DOC_COMPONENTS}>
					{readableBody(content)}
				</ReactMarkdown>
			</article>
		</>
	);
}

function PolicyContent({ policyId }: { policyId: string }) {
	const { t } = useI18n();
	const copy = t.policies;
	const detail = useApiResource<PolicyDetail>(
		`/api/policies/${encodeURIComponent(policyId)}`,
	);
	const p = detail.data;
	const archived = p?.status === "expired";
	return (
		<>
			<DataStatus loading={detail.loading} error={detail.error} />
			{p && (
				<>
					<div className="policy-badges" style={{ margin: "0 0 14px" }}>
						<span className={archived ? "tag amber" : "tag green"}>
							{archived ? copy.detail.archived : copy.detail.current}
						</span>
						<span className="tag">{p.policy_id}</span>
						<span className="tag">{copy.visibility[p.visibility]}</span>
					</div>
					{archived && (
						<div className="policy-archive-note" style={{ marginBottom: 14 }}>
							{copy.detail.archiveNote}
						</div>
					)}
					<div className="catalog-detail">
						<div className="detail-block">
							<label>{copy.effectiveFrom}</label>
							<strong>{p.effective_from ?? "—"}</strong>
						</div>
						<div className="detail-block">
							<label>{copy.effectiveUntil}</label>
							<strong>{p.effective_to ?? copy.now}</strong>
						</div>
						<div className="detail-block full">
							<label>{copy.detail.text}</label>
							<PolicyDocument content={p.content} />
						</div>
						<div className="detail-block full">
							<label>{copy.detail.history}</label>
							<div className="policy-version-list">
								{p.versions.length ? (
									p.versions.map((v) => (
										<div className="policy-version-item" key={v.effective_from}>
											<div>
												<strong>
													{v.effective_from} →{" "}
													{v.effective_to ?? copy.detail.nowShort}
												</strong>
												<small>
													{v.effective_to
														? copy.detail.superseded
														: copy.detail.inEffect}
												</small>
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
			? a.title.localeCompare(b.title, "vi") || date(b).localeCompare(date(a))
			: sort === "effective-asc"
				? date(a).localeCompare(date(b))
				: date(b).localeCompare(date(a)),
	);
}

export function PoliciesView() {
	const { t } = useI18n();
	const copy = t.policies;
	const w = useWorkspace();
	const [q, setQ] = useState("");
	const [sort, setSort] = useState<Sort>("effective-desc");
	const data = useApiPage<PolicyItem>(
		"/api/policies?limit=100",
		undefined,
		CATALOG_MAX_AGE_MS,
	);
	const matches = sortPolicies(
		data.items.filter((p) =>
			[p.policy_id, p.title].join(" ").toLowerCase().includes(q.toLowerCase()),
		),
		sort,
	);
	const forCustomers = matches.filter(
		(p) => p.status === "current" && p.visibility === "customer",
	);
	const forAgents = matches.filter(
		(p) => p.status === "current" && p.visibility === "agent",
	);
	const arc = matches.filter((p) => p.status === "expired");
	const card = (p: PolicyItem) => {
		const archived = p.status === "expired";
		const days = archived
			? daysBetween(p.effective_from, p.effective_to)
			: null;
		return (
			<article
				className={
					archived
						? "catalog-card policy-card archived"
						: "catalog-card policy-card"
				}
				key={p.policy_id}
			>
				<div className="policy-title-row">
					<div className="policy-icon">
						<Icon name={archived ? "archive" : "doc"} />
					</div>
					<div style={{ minWidth: 0, flex: 1 }}>
						<h2>{p.title}</h2>
						<div className="policy-id">{p.policy_id}</div>
						<div className="policy-badges">
							<span className={archived ? "tag amber" : "tag green"}>
								{archived ? copy.tagArchived : copy.tagCurrent}
							</span>
							<span className={p.visibility === "agent" ? "tag blue" : "tag"}>
								{copy.visibility[p.visibility]}
							</span>
						</div>
					</div>
				</div>
				<p className="policy-audience">{copy.audience[p.visibility]}</p>
				<div className="policy-meta">
					<div>
						<label>{copy.effectiveFrom}</label>
						<strong>{p.effective_from ?? "—"}</strong>
					</div>
					<div>
						<label>{copy.effectiveUntil}</label>
						<strong>{p.effective_to ?? copy.now}</strong>
					</div>
				</div>
				{archived && (
					<div className="policy-archive-note">{copy.archiveNoteCard}</div>
				)}
				<div className="card-foot">
					<small style={{ color: "var(--muted)" }}>
						{archived ? copy.footArchived : copy.footCurrent}
					</small>
					<button
						className="btn small"
						type="button"
						onClick={() =>
							w.openModal({
								title: p.title,
								confirmText: t.common.close,
								body: <PolicyContent policyId={p.policy_id} />,
							})
						}
					>
						{archived ? copy.viewArchived : copy.view}
					</button>
				</div>
			</article>
		);
	};
	return (
		<>
			<div className="page-head">
				<div>
					<h1>{copy.title}</h1>
					<p className="sub">{copy.sub}</p>
				</div>
				<span className="demo-pill">{copy.pill}</span>
			</div>
			<Kpis
				items={[
					{
						label: copy.kpiCurrent,
						value: data.items.filter((p) => p.status === "current").length,
						note: copy.kpiCurrentNote,
						icon: "check",
					},
					{
						label: copy.kpiArchived,
						value: data.items.filter((p) => p.status === "expired").length,
						note: copy.kpiArchivedNote,
						icon: "archive",
					},
					{
						label: copy.kpiCustomer,
						value: data.items.filter((p) => p.visibility === "customer").length,
						note: copy.kpiCustomerNote,
						icon: "user",
					},
					{
						label: copy.kpiAgent,
						value: data.items.filter((p) => p.visibility === "agent").length,
						note: copy.kpiAgentNote,
						icon: "layers",
					},
				]}
			/>
			<div className="catalog-toolbar policy-toolbar">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => setQ(e.target.value)}
						placeholder={copy.search}
						aria-label={copy.searchAria}
					/>
				</div>
				<select
					className="catalog-select"
					value={sort}
					onChange={(e) => setSort(e.target.value as Sort)}
					aria-label={copy.sortAria}
				>
					<option value="effective-desc">{copy.sortNewest}</option>
					<option value="effective-asc">{copy.sortOldest}</option>
					<option value="title-asc">{copy.sortTitle}</option>
				</select>
			</div>
			<DataStatus loading={false} error={data.error} />
			{data.loading && !data.items.length && <SkeletonCards count={3} />}
			<div
				className="policy-section-head catalog-section-head"
				data-section="active"
			>
				<div>
					<h2>{copy.customerHead}</h2>
					<p className="sub">{copy.customerHeadSub}</p>
				</div>
				<span className="tag green">
					{copy.currentCount(forCustomers.length)}
				</span>
			</div>
			<div className="customer-grid">
				{forCustomers.map(card)}
				{!data.loading && !forCustomers.length && (
					<div className="empty">{copy.noCurrent}</div>
				)}
			</div>
			<div
				className="policy-section-head catalog-section-head"
				data-section="agent"
			>
				<div>
					<h2>{copy.agentHead}</h2>
					<p className="sub">{copy.agentHeadSub}</p>
				</div>
				<span className="tag blue">{copy.currentCount(forAgents.length)}</span>
			</div>
			<div className="customer-grid">
				{forAgents.map(card)}
				<KnowledgeGapCard />
				{!data.loading && !forAgents.length && (
					<div className="empty">{copy.noAgent}</div>
				)}
			</div>
			<div
				className="policy-section-head archive-head catalog-section-head"
				data-section="expired"
			>
				<div>
					<h2>{copy.archivedHead}</h2>
					<p className="sub">{copy.archivedHeadSub}</p>
				</div>
				<span className="tag amber">{copy.archivedCount(arc.length)}</span>
			</div>
			<div className="customer-grid">
				{arc.map(card)}
				{!data.loading && !arc.length && (
					<div className="empty">{copy.noArchived}</div>
				)}
			</div>
			<LoadMore
				hasMore={data.hasMore}
				loading={data.loading}
				onClick={() => void data.loadMore()}
			/>
		</>
	);
}
