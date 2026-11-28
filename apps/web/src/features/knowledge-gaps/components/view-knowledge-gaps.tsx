"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useI18n } from "@/lib/i18n/provider";
import { Icon, type IconName } from "@/components/ui/icons";

type Status = "open" | "approved" | "applied" | "verified" | "rejected";
type Decision = "approve" | "reject" | "open" | "apply";
type Gap = {
	id: string;
	question: string;
	topic: string;
	kind: string;
	status: Status;
	updated_at: string;
	sources: string[];
	observation_count: number;
	can_publish: boolean;
};
type GapDetail = Gap & {
	review: {
		reviewer: string;
		answer: string;
		source: string;
		reason: string;
	} | null;
	history: { at: string; actor: string; action: string }[];
	observations: {
		at?: string;
		source: string;
		reply: string;
		session_ref?: string;
		turn_ref?: string;
		question?: string;
		call_context?: {
			customer_ref?: string | null;
			channel?: string | null;
			turn_number?: number;
			scenario_id?: string;
			run_id?: string;
			config?: string;
			call?: string;
			turn?: number;
		};
		lookups?: { name?: string; args?: object; result?: unknown }[];
	}[];
};

const labels = {
	vi: {
		title: "Câu hỏi chưa giải đáp",
		view: "Xem và xử lý",
		search: "Tìm theo câu hỏi hoặc mã gap",
		noResults: "Không có mục phù hợp.",
		loading: "Đang tải…",
		back: "Về danh sách",
		reviewTitle: "Xử lý câu hỏi",
		reviewHint:
			"Điền câu trả lời đã xác nhận, nguồn và cụm từ kiểm thử, rồi bấm Duyệt.",
		answer: "Câu trả lời đã xác nhận",
		source: "Nguồn xác nhận",
		checks: "Cụm từ cần có trong câu trả lời kiểm thử (mỗi dòng một cụm)",
		reason: "Lý do xử lý (không bắt buộc)",
		approve: "Duyệt",
		reject: "Từ chối",
		reopen: "Mở lại",
		apply: "Thử áp dụng lại",
		failed: "Chưa áp dụng được. Bạn có thể thử lại.",
		error: "Không thực hiện được yêu cầu.",
		ineligible:
			"Mục này chỉ để kỹ thuật xem: lỗi tra cứu, lỗi công cụ hoặc giá, tồn kho. Không bổ sung được vào kho kiến thức.",
		evidence: "Các lượt ghi nhận",
		history: "Lịch sử xử lý",
		lookup: "Kết quả tra cứu",
		callInfo: "Thông tin cuộc gọi",
		caller: "Mã khách ẩn danh",
		unknownCaller: "Chưa có thông tin khách",
		session: "Mã phiên",
		turn: "Lượt hội thoại",
		channel: "Kênh liên hệ",
		scenario: "Kịch bản",
		run: "Lần chạy Eval",
		config: "Cấu hình",
		call: "Cuộc gọi",
		customerQuestion: "Khách đã hỏi",
		reply: "Trợ lý đã trả lời",
		lookupEmpty: "Lượt này chưa có kết quả tra cứu.",
		select: "Chọn một câu hỏi để xem chi tiết.",
		lookupStatus: {
			success: "Tra cứu thành công",
			error: "Tra cứu gặp lỗi",
			unavailable: "Chưa có kết quả",
		},
		query: "Câu hỏi đã tra",
		order: "Mã đơn hàng",
		sku: "Mã sản phẩm",
		lookupDate: "Ngày tra cứu",
		effective: "Ngày dùng để chọn chính sách",
		version: "Phiên bản chính sách",
		sourceLabel: "Nguồn tra cứu",
		policyIndex: "Chỉ mục tài liệu chính sách",
		sections: "Các mục tài liệu trả về",
		yes: "Có",
		no: "Không",
		days: "ngày",
		months: "tháng",
		topics: {
			faq: "Câu hỏi thường gặp",
			returns: "Đổi trả",
			warranty: "Bảo hành",
			delivery: "Giao hàng",
			promotions: "Khuyến mãi",
			spec_appliance: "Thông số gia dụng",
			spec_fashion: "Thông tin thời trang",
			holiday: "Lịch nghỉ",
			order: "Đơn hàng",
			stock: "Tồn kho",
			price: "Giá sản phẩm",
		},
		facts: {
			return_days: "Thời hạn đổi trả",
			exchange_fee_vnd: "Phí đổi hàng",
			old_policy_superseded: "Đã thay thế chính sách cũ",
			warranty_months: "Thời hạn bảo hành",
			final_price_vnd: "Giá sau ưu đãi",
			list_price_vnd: "Giá niêm yết",
			in_stock: "Còn hàng",
			quantity: "Số lượng",
			shipping_fee_vnd: "Phí giao hàng",
			total_vnd: "Tổng thanh toán",
		},
		conversation: "Hội thoại",
		evaluation_execution: "Eval",
		reviewer: "Người duyệt",
		status: {
			open: "Chờ xử lý",
			approved: "Chờ áp dụng",
			applied: "Đã áp dụng",
			verified: "Đã xác minh",
			rejected: "Đã từ chối",
			technical: "Lỗi tra cứu/kỹ thuật",
		},
		kind: {
			missing_knowledge: "Thiếu kiến thức",
			retrieval_review: "Cần rà kết quả tra cứu",
			lookup_missing: "Thiếu bước tra cứu",
			technical_error: "Lỗi công cụ",
		},
		actions: {
			created: "Ghi nhận",
			approve: "Duyệt",
			applied: "Áp dụng",
			reject: "Từ chối",
			open: "Mở lại",
			verified: "Xác minh",
		},
	},
	en: {
		title: "Unanswered questions",
		view: "Review questions",
		search: "Search by question or gap ID",
		noResults: "No matching questions.",
		loading: "Loading…",
		back: "Back to list",
		reviewTitle: "Review question",
		reviewHint:
			"Enter the confirmed answer, source, and test phrases, then select Approve.",
		answer: "Confirmed answer",
		source: "Verification source",
		checks: "Required test phrases (one per line)",
		reason: "Reason (optional)",
		approve: "Approve",
		reject: "Reject",
		reopen: "Reopen",
		apply: "Retry applying",
		failed: "Could not apply the change. You can retry.",
		error: "The request could not be completed.",
		ineligible:
			"For engineers only: a lookup or tool problem, or a price or stock question. It cannot become knowledge.",
		evidence: "Observations",
		history: "Review history",
		lookup: "Lookup result",
		callInfo: "Call information",
		caller: "Anonymous customer reference",
		unknownCaller: "Customer information unavailable",
		session: "Session ID",
		turn: "Conversation turn",
		channel: "Contact channel",
		scenario: "Scenario",
		run: "Evaluation run",
		config: "Configuration",
		call: "Call",
		customerQuestion: "Customer question",
		reply: "Assistant reply",
		lookupEmpty: "No lookup result for this turn.",
		select: "Select a question to view its details.",
		lookupStatus: {
			success: "Lookup succeeded",
			error: "Lookup failed",
			unavailable: "No result",
		},
		query: "Lookup question",
		order: "Order ID",
		sku: "Product code",
		lookupDate: "Lookup date",
		effective: "Policy selection date",
		version: "Policy version",
		sourceLabel: "Lookup source",
		policyIndex: "Policy document index",
		sections: "Document sections returned",
		yes: "Yes",
		no: "No",
		days: "days",
		months: "months",
		topics: {
			faq: "Frequently asked questions",
			returns: "Returns and exchanges",
			warranty: "Warranty",
			delivery: "Delivery",
			promotions: "Promotions",
			spec_appliance: "Appliance specifications",
			spec_fashion: "Fashion specifications",
			holiday: "Holidays",
			order: "Orders",
			stock: "Inventory",
			price: "Product price",
		},
		facts: {
			return_days: "Return window",
			exchange_fee_vnd: "Exchange fee",
			old_policy_superseded: "Previous policy superseded",
			warranty_months: "Warranty period",
			final_price_vnd: "Discounted price",
			list_price_vnd: "List price",
			in_stock: "In stock",
			quantity: "Quantity",
			shipping_fee_vnd: "Shipping fee",
			total_vnd: "Order total",
		},
		conversation: "Conversation",
		evaluation_execution: "Eval",
		reviewer: "Reviewer",
		status: {
			open: "Pending review",
			approved: "Pending application",
			applied: "Applied",
			verified: "Verified",
			rejected: "Rejected",
			technical: "Lookup/technical issues",
		},
		kind: {
			missing_knowledge: "Missing knowledge",
			retrieval_review: "Review retrieval",
			lookup_missing: "Missing lookup",
			technical_error: "Tool error",
		},
		actions: {
			created: "Recorded",
			approve: "Approved",
			applied: "Applied",
			reject: "Rejected",
			open: "Reopened",
			verified: "Verified",
		},
	},
};

type Copy = (typeof labels)[keyof typeof labels];
const filters = ["open", "applied", "rejected", "technical"] as const;
const isApplied = (status: Status) =>
	status === "applied" || status === "verified";
const isPending = (status: Status) =>
	status === "open" || status === "approved";
const filterFor = (gap: Gap) =>
	gap.status === "rejected" ? "rejected" : isApplied(gap.status) ? "applied"
		: gap.status === "open" && !gap.can_publish ? "technical" : "open";

async function api<T>(path = "", body?: object): Promise<T> {
	const response = await fetch("/api/knowledge-gaps" + path, {
		method: body ? "POST" : "GET",
		headers: body ? { "Content-Type": "application/json" } : undefined,
		body: body ? JSON.stringify(body) : undefined,
		cache: "no-store",
	});
	const value = await response.json();
	if (!response.ok) throw new Error(value.error?.message);
	return value as T;
}

/** Staff page: questions the assistant could not answer, and their review. */
export function KnowledgeGapsView() {
	const { locale, t } = useI18n();
	const copy = labels[locale];
	const detailPanel = useRef<HTMLElement>(null);
	const [gaps, setGaps] = useState<Gap[] | null>(null);
	const [filter, setFilter] = useState<(typeof filters)[number]>("open");
	const [query, setQuery] = useState("");
	const [detail, setDetail] = useState<GapDetail | null>(null);
	const [busy, setBusy] = useState(false);
	const [error, setError] = useState("");
	const [notice, setNotice] = useState("");
	const sourceName = (source: string) =>
		source === "evaluation_execution"
			? copy.evaluation_execution
			: copy.conversation;
	const selectedId = detail?.id;

	useLayoutEffect(() => {
		if (detailPanel.current) {
			detailPanel.current.scrollTop = 0;
			if (selectedId) detailPanel.current.focus({ preventScroll: true });
		}
	}, [selectedId, filter]);

	async function run(action: () => Promise<void>) {
		setBusy(true);
		setError("");
		setNotice("");
		try {
			await action();
		} catch (error) {
			setError(
				error instanceof Error && error.message ? error.message : copy.error,
			);
		} finally {
			setBusy(false);
		}
	}

	async function loadList() {
		setGaps((await api<{ data: Gap[] }>()).data);
	}

	function submit(decision: Decision, form?: FormData) {
		if (!detail) return;
		void run(async () => {
			const { gap, apply_error } = await api<{
				gap: GapDetail;
				apply_error: boolean;
			}>(`/${detail.id}/review`, {
				decision,
				expected_updated_at: detail.updated_at,
				answer: form?.get("answer") ?? "",
				source: form?.get("source") ?? "",
				reason: form?.get("reason") ?? "",
				required_phrases: String(form?.get("checks") ?? "")
					.split(/\r?\n/)
					.map((line) => line.trim())
					.filter(Boolean),
			});
			setDetail(gap);
			setGaps(
				(items) =>
					items?.map((item) => (item.id === gap.id ? gap : item)) ?? [gap],
			);
			setFilter(filterFor(gap));
			setNotice(apply_error ? copy.failed : copy.status[gap.status]);
		});
	}

	useEffect(() => {
		void run(loadList);
		// eslint-disable-next-line react-hooks/exhaustive-deps -- load once on mount
	}, []);

	const counts = {
		open: gaps?.filter((gap) => filterFor(gap) === "open").length,
		applied: gaps?.filter((gap) => isApplied(gap.status)).length,
		rejected: gaps?.filter((gap) => gap.status === "rejected").length,
		technical: gaps?.filter((gap) => filterFor(gap) === "technical").length,
	};
	const FILTER_ICON: Record<(typeof filters)[number], IconName> = {
		open: "alert",
		applied: "check",
		rejected: "archive",
		technical: "alert",
	};

	const matching = (gaps ?? []).filter(
		(gap) =>
			filterFor(gap) === filter &&
			`${gap.id} ${gap.question}`
				.toLocaleLowerCase(locale)
				.includes(query.trim().toLocaleLowerCase(locale)),
	);

	return (
		<>
			<div className="page-head">
				<div>
					<h1>{t.workspace.titles["knowledge-gaps"]}</h1>
				</div>
			</div>
			<div
				className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-4"
				role="group"
				aria-label={copy.title}
			>
				{filters.map((status) => (
					<button
						key={status}
						type="button"
						aria-pressed={filter === status}
						disabled={busy}
						onClick={() => {
							setFilter(status);
							setDetail(null);
							setNotice("");
							setError("");
						}}
						className={`card flex items-center gap-3 p-4 text-left transition-shadow ${filter === status ? "ring-2 ring-cham-600/50" : "hover:shadow-lift"}`}
					>
						<span
							className="grid size-10 place-items-center rounded-full bg-sunk text-link [&_.ico]:size-5"
							aria-hidden="true"
						>
							<Icon name={FILTER_ICON[status]} />
						</span>
						<span className="min-w-0 flex-1">
							<span className="block text-[13px] font-semibold text-muted">
								{copy.status[status]}
							</span>
							<b className="font-display text-2xl font-semibold tabular-nums text-ink">
								{counts[status] ?? "—"}
							</b>
						</span>
					</button>
				))}
			</div>
			<section
				className="card flex h-[max(560px,calc(100dvh-330px))] flex-col overflow-hidden"
				aria-label={copy.title}
			>
				<div className="flex min-h-0 flex-1 flex-col overflow-hidden p-5 [&>p]:m-0 [&>p]:mb-2" aria-busy={busy}>
					{error && (
						<p role="alert" className="text-red-ink">
							{error}
						</p>
					)}
					{notice && <p role="status">{notice}</p>}
					{busy && <p role="status">{copy.loading}</p>}
					<div
						className="grid min-h-0 flex-1 grid-cols-[minmax(235px,2fr)_minmax(0,3fr)] grid-rows-[minmax(0,1fr)] gap-[18px] max-[680px]:grid-cols-[minmax(0,1fr)]"
					>
						<section className={`min-w-0 overflow-y-auto pe-1 [overflow-anchor:none] overscroll-contain ${detail ? "max-[680px]:hidden" : ""}`}>
							<div className="field">
								<input
									className="search"
									value={query}
									onChange={(event) => setQuery(event.target.value)}
									placeholder={copy.search}
									aria-label={copy.search}
								/>
							</div>
							{gaps && matching.length === 0 && (
								<p className="sub">{copy.noResults}</p>
							)}
							{matching.map((gap) => (
								<button
									type="button"
									className="my-2 grid w-full gap-[5px] rounded-[12px] border border-line bg-transparent p-3 text-start text-inherit [overflow-wrap:anywhere] hover:border-link aria-pressed:border-link [&_span]:text-[0.83rem] [&_span]:text-muted"
									aria-pressed={detail?.id === gap.id}
									disabled={busy}
									key={gap.id}
									onClick={() =>
										void run(async () =>
											setDetail(await api<GapDetail>(`/${gap.id}`)),
										)
									}
								>
									<strong>{gap.question}</strong>
									<span>
										{gap.id} · {copy.status[gap.status]}
									</span>
									<span>
										{copy.kind[gap.kind as keyof Copy["kind"]] ?? gap.kind} ·{" "}
										{gap.sources.map(sourceName).join(", ")} ·{" "}
										{gap.observation_count}
									</span>
								</button>
							))}
						</section>
						<section
							className={`min-w-0 overflow-y-auto rounded-[14px] border bg-panel p-3.5 [overflow-anchor:none] [overflow-wrap:anywhere] overscroll-contain focus:outline-none max-[680px]:border-0 max-[680px]:p-0 [&_h3]:my-2 ${detail ? "border-line" : "border-transparent max-[680px]:hidden"}`}
							ref={detailPanel}
							tabIndex={-1}
							aria-label={detail?.question ?? copy.title}
						>
							{detail ? (
								<>
									<button
										type="button"
										className="btn small hidden max-[680px]:inline-flex"
										disabled={busy}
										onClick={() => setDetail(null)}
									>
										{copy.back}
									</button>
									<GapReview
										key={detail.id + detail.updated_at}
										detail={detail}
										copy={copy}
										locale={locale}
										busy={busy}
										submit={submit}
										sourceName={sourceName}
									/>
								</>
							) : (
								<p className="sub my-1">{copy.select}</p>
							)}
						</section>
					</div>
				</div>
			</section>
		</>
	);
}

function GapReview({
	detail,
	copy,
	locale,
	busy,
	submit,
	sourceName,
}: {
	detail: GapDetail;
	copy: Copy;
	locale: "vi" | "en";
	busy: boolean;
	submit: (decision: Decision, form?: FormData) => void;
	sourceName: (source: string) => string;
}) {
	const published = isApplied(detail.status);
	const canApprove = detail.can_publish && detail.status === "open";
	const pending = isPending(detail.status);
	return (
		<>
			<p className="policy-id">
				{detail.id} ·{" "}
				{copy.topics[detail.topic as keyof Copy["topics"]] ?? detail.topic}
			</p>
			<h3>{detail.question}</h3>
			<span className={`tag ${published ? "green" : "blue"}`}>
				{copy.status[detail.status]}
			</span>
			{detail.review && (
				<div className="my-2 grid gap-[5px] rounded-[12px] border border-line p-3 [overflow-wrap:anywhere] [&_p]:whitespace-pre-wrap">
					<strong>
						{copy.reviewer}: {detail.review.reviewer}
					</strong>
					{detail.review.answer && <p>{detail.review.answer}</p>}
					{detail.review.source && (
						<p>
							{copy.source}: {detail.review.source}
						</p>
					)}
					{detail.review.reason && <p>{detail.review.reason}</p>}
				</div>
			)}
			<form
				className="mt-3.5 grid gap-3 [&_h4]:m-0"
				onSubmit={(event) => {
					event.preventDefault();
					const action = (
						event.nativeEvent as SubmitEvent
					).submitter?.getAttribute("value");
					if (action === "approve" || action === "reject" || action === "open")
						submit(action, new FormData(event.currentTarget));
				}}
			>
				{detail.status === "open" && !detail.can_publish ? <p className="sub">{copy.ineligible}</p> : <>
				<h4>{copy.reviewTitle}</h4>
				{canApprove && (
					<>
						<p className="sub">{copy.reviewHint}</p>
						<label className="field">
							{copy.answer}
							<textarea name="answer" required maxLength={4000} />
						</label>
						<label className="field">
							{copy.source}
							<input name="source" required maxLength={1000} />
						</label>
						<label className="field">
							{copy.checks}
							<textarea name="checks" required maxLength={3000} />
						</label>
					</>
				)}
				<label className="field">
					{copy.reason}
					<input name="reason" maxLength={1000} />
				</label>
				<div className="my-2.5 flex flex-wrap gap-2">
					{detail.status === "open" && (
						<button
							className="btn primary"
							type="submit"
							value="approve"
							disabled={busy || !canApprove}
						>
							{copy.approve}
						</button>
					)}
					{detail.status === "approved" && (
						<button
							className="btn primary"
							type="button"
							disabled={busy}
							onClick={() => submit("apply")}
						>
							{copy.apply}
						</button>
					)}
					{pending && (
						<button
							className="btn"
							type="submit"
							value="reject"
							formNoValidate
							disabled={busy}
						>
							{copy.reject}
						</button>
					)}
					{!pending && (
						<button className="btn" type="submit" value="open" disabled={busy}>
							{copy.reopen}
						</button>
					)}
				</div>
				</>}
			</form>
			<section className="mt-4 [&_h4]:m-0">
				<h4>
					{copy.evidence} ({detail.observations.length})
				</h4>
				{detail.observations.map((observation, index) => (
					<div className="my-2 grid gap-[5px] rounded-[12px] border border-line p-3 [overflow-wrap:anywhere] [&_p]:whitespace-pre-wrap" key={index}>
						<strong>
							{sourceName(observation.source)}{" "}
							{observation.at &&
								new Date(observation.at).toLocaleString(locale)}
						</strong>
						<h5>{copy.callInfo}</h5>
						<dl className="my-3 grid grid-cols-[repeat(auto-fit,minmax(132px,1fr))] gap-2 [&_dd]:m-0 [&_dd]:mt-0.5 [&_dd]:font-semibold [&_dt]:text-[.85rem] [&_dt]:text-muted">
							{[
								[
									copy.caller,
									observation.call_context?.customer_ref ?? copy.unknownCaller,
								],
								[copy.session, observation.session_ref],
								[
									copy.turn,
									observation.call_context?.turn_number ?? observation.turn_ref,
								],
								[copy.channel, observation.call_context?.channel],
								[copy.scenario, observation.call_context?.scenario_id],
								[copy.call, observation.call_context?.call],
								[copy.run, observation.call_context?.run_id],
								[copy.config, observation.call_context?.config],
							]
								.filter(
									([, value]) =>
										value !== undefined && value !== null && value !== "",
								)
								.map(([label, value]) => (
									<div key={label}>
										<dt>{label}</dt>
										<dd>{value}</dd>
									</div>
								))}
						</dl>
						{observation.question && (
							<>
								<span className="sub">{copy.customerQuestion}</span>
								<p>{observation.question}</p>
							</>
						)}
						<span className="sub">{copy.reply}</span>
						<p>{observation.reply}</p>
						{observation.lookups?.length ? (
							observation.lookups.map((lookup, i) => (
								<LookupResult
									key={i}
									lookup={lookup}
									copy={copy}
									locale={locale}
								/>
							))
						) : (
							<p className="sub">{copy.lookupEmpty}</p>
						)}
					</div>
				))}
			</section>
			<section className="mt-4 [&_h4]:m-0">
				<h4>
					{copy.history} ({detail.history.length})
				</h4>
				<ul>
					{detail.history.map((item, index) => (
						<li key={index}>
							{new Date(item.at).toLocaleString(locale)} · {item.actor} ·{" "}
							{copy.actions[item.action as keyof Copy["actions"]] ??
								item.action}
						</li>
					))}
				</ul>
			</section>
		</>
	);
}

function asRecord(value: unknown): Record<string, unknown> {
	return value && typeof value === "object" && !Array.isArray(value)
		? (value as Record<string, unknown>)
		: {};
}

function LookupResult({
	lookup,
	copy,
	locale,
}: {
	lookup: NonNullable<GapDetail["observations"][number]["lookups"]>[number];
	copy: Copy;
	locale: "vi" | "en";
}) {
	const args = asRecord(lookup.args);
	const result = asRecord(lookup.result);
	const topic = result.topic ?? args.topic;
	const topicLabel =
		typeof topic === "string"
			? (copy.topics[topic as keyof Copy["topics"]] ?? topic)
			: "";
	const error = result.error;
	const status =
		error ||
		["error", "blocked", "invalid_input", "system_error"].includes(
			String(result.status),
		)
			? "error"
			: result.status === "success" ||
				  (Object.keys(result).length > 0 && !result.status)
				? "success"
				: "unavailable";
	const facts = { ...result, ...asRecord(result.facts) };
	const sections = Array.isArray(result.sections)
		? result.sections.map(asRecord)
		: [];
	const version = result.version ?? facts.policy_version;
	const source =
		result.source === "qdrant:policies" ? copy.policyIndex : result.source;
	const metadata = [
		[copy.query, args.query],
		[copy.order, result.order_id ?? args.order_id],
		[copy.sku, args.sku ?? result.sku],
		[copy.lookupDate, args.on],
		[copy.effective, result.effective_on],
		[copy.version, version],
		[copy.sourceLabel, source],
	].filter(
		(row): row is [string, string] =>
			typeof row[1] === "string" && row[1].trim().length > 0,
	);
	const highlights = Object.entries(copy.facts).flatMap(([key, label]) => {
		const value = facts[key];
		if (typeof value === "boolean")
			return [[label, value ? copy.yes : copy.no]];
		if (typeof value !== "number") return [];
		const suffix = key.endsWith("_days")
			? copy.days
			: key.endsWith("_months")
				? copy.months
				: "";
		const formatted = key.endsWith("_vnd")
			? new Intl.NumberFormat(locale, {
					style: "currency",
					currency: "VND",
				}).format(value)
			: [new Intl.NumberFormat(locale).format(value), suffix]
					.filter(Boolean)
					.join(" ");
		return [[label, formatted]];
	});

	return (
		<div className="my-1.5 rounded-[10px] border border-line bg-panel p-3">
			<div className="flex flex-wrap items-start justify-between gap-2">
				<strong>
					{topicLabel ? `${copy.lookup} · ${topicLabel}` : copy.lookup}
				</strong>
				<span className={`tag ${status === "success" ? "green" : "amber"}`}>
					{copy.lookupStatus[status]}
				</span>
			</div>
			{typeof error === "string" && <p className="text-red-ink">{error}</p>}
			{highlights.length > 0 && (
				<dl className="my-3 grid grid-cols-[repeat(auto-fit,minmax(132px,1fr))] gap-2 [&_dd]:m-0 [&_dd]:mt-0.5 [&_dd]:font-semibold [&_dt]:text-[.85rem] [&_dt]:text-muted [&>div]:rounded-[8px] [&>div]:border [&>div]:border-line [&>div]:p-2">
					{highlights.map(([label, value]) => (
						<div key={label}>
							<dt>{label}</dt>
							<dd>{value}</dd>
						</div>
					))}
				</dl>
			)}
			{metadata.length > 0 && (
				<dl className="my-3 grid grid-cols-[repeat(auto-fit,minmax(132px,1fr))] gap-2 [&_dd]:m-0 [&_dd]:mt-0.5 [&_dd]:font-semibold [&_dt]:text-[.85rem] [&_dt]:text-muted">
					{metadata.map(([label, value]) => (
						<div key={label}>
							<dt>{label}</dt>
							<dd>{value}</dd>
						</div>
					))}
				</dl>
			)}
			{sections.length > 0 && (
				<section className="[&_article]:overflow-x-auto [&_article]:border-t [&_article]:border-line [&_article]:py-2 [&_article>:first-child]:mt-0 [&_h5]:mt-3 [&_h5]:mb-1.5" aria-label={copy.sections}>
					<h5>
						{copy.sections} ({sections.length})
					</h5>
					{sections.map((section, index) => (
						<article key={index}>
							{typeof section.id === "string" && (
								<span className="policy-id">{section.id}</span>
							)}
							<ReactMarkdown remarkPlugins={[remarkGfm]}>
								{[section.title, section.text]
									.filter(
										(part): part is string =>
											typeof part === "string" && !!part.trim(),
									)
									.join("\n\n")}
							</ReactMarkdown>
						</article>
					))}
				</section>
			)}
		</div>
	);
}
