"use client";
import { useEffect, useRef, useState } from "react";
import {
	DataStatus,
	LIST_MAX_AGE_MS,
	postSessionEnd,
	formatDateTime,
	avatarTone,
	initials,
	useApiPage,
	useApiResource,
} from "@/lib/api-data";
import { factLabel, isPublicFact } from "@/lib/facts";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/lib/icons";
import type { IdentityStatus, SessionResponse, TurnItem } from "@/types/api";
import { StatusTag, channelIcon, customerName, sessionLabel } from "./inbox";
import { MessageMarkdown } from "./message-markdown";
import { useWorkspace } from "./workspace-provider";

/** Live refresh: đủ nhanh cho inbox vận hành, tránh đúp request với ContextPanel. */
const LIVE_POLL_MS = 10000;

/** Class màu của nhãn danh tính; chữ nằm ở ``t.workspace.conversation.identity``. */
export const IDENTITY_TAG_CLASS: Record<IdentityStatus, string> = {
	resolved: "green",
	ambiguous: "amber",
	not_found: "",
	needs_input: "amber",
};

export function Conversation() {
	const { t } = useI18n();
	const copy = t.workspace.conversation;
	const w = useWorkspace();
	const id = w.activeSessionId;
	const base = id ? `/api/sessions/${encodeURIComponent(id)}` : null;
	const [ended, setEnded] = useState(false);
	const pollMs = ended ? undefined : LIVE_POLL_MS;
	const session = useApiResource<SessionResponse>(
		base,
		pollMs,
		LIST_MAX_AGE_MS,
	);
	const turns = useApiPage<TurnItem>(
		base ? `${base}/turns?limit=100` : null,
		pollMs,
		LIST_MAX_AGE_MS,
	);
	const sessionEnded = session.data?.status === "ended";
	useEffect(() => setEnded(sessionEnded), [sessionEnded]);
	const [ending, setEnding] = useState(false);
	const { reload: reloadSession } = session;
	const { reload: reloadTurns } = turns;
	useEffect(() => {
		if (w.refreshKey) {
			reloadSession();
			reloadTurns();
		}
	}, [w.refreshKey, reloadSession, reloadTurns]);
	const transcriptRef = useRef<HTMLDivElement>(null);
	const lastTurnId = turns.items.at(-1)?.turn_id;
	useEffect(() => {
		const el = transcriptRef.current;
		if (el) el.scrollTop = el.scrollHeight;
	}, [lastTurnId, id]);

	if (!id) {
		return (
			<section className="card conversation">
				<div className="empty">{copy.selectPrompt}</div>
			</section>
		);
	}
	const s = session.data;
	const label = s
		? sessionLabel({
				status: s.status,
				outcome: s.outcome ?? null,
				has_handoff: turns.items.some((turn) => turn.is_handoff),
			})
		: null;
	const brief = s?.call_brief ?? null;
	const alerts = commitmentAlerts(brief, copy);
	const icon = channelIcon(s?.channel ?? null);
	const name = s ? customerName(s, t.workspace.inbox.unknownCustomer) : id;
	const identity = s?.identity_status
		? {
				cls: IDENTITY_TAG_CLASS[s.identity_status],
				text: copy.identity[s.identity_status],
			}
		: null;
	const channelName =
		t.common.channelLabels[s?.channel ?? ""] ?? s?.channel ?? "—";
	const outcomeName = s?.outcome
		? (t.common.outcomes[s.outcome] ?? s.outcome)
		: null;

	const finishSession = async () => {
		setEnding(true);
		try {
			const result = await postSessionEnd(id, {
				customerId: s?.customer?.customer_id ?? null,
				metadata: null,
			});
			if (result.status === "failed") {
				w.showToast(copy.saveFailed(result.persistence_warning), {
					error: true,
				});
			} else if (result.status === "empty_session") {
				w.showToast(copy.emptySession);
			} else {
				const facts = result.profile_facts_written
					.filter(isPublicFact)
					.map((key) => factLabel(key, t.customer.advice));
				w.showToast(
					facts.length
						? `${copy.saved(result.working_events)} ${copy.remembered(facts.join(", "))}`
						: copy.saved(result.working_events),
				);
			}
			w.refresh();
		} catch (e) {
			w.showToast(e instanceof Error ? e.message : copy.endFailed, {
				error: true,
			});
		} finally {
			setEnding(false);
		}
	};
	const end = () =>
		w.openModal({
			title: copy.endSession,
			body: <p style={{ lineHeight: 1.6 }}>{copy.confirmEnd}</p>,
			confirmText: copy.endSession,
			danger: true,
			onConfirm: () => void finishSession(),
		});

	return (
		<section className="card conversation">
			<div className="conversation-head">
				<div className="customer-title">
					<div className={`channel-icon ${icon.cls}`}>{icon.mark}</div>
					<div style={{ minWidth: 0 }}>
						<h2 title={name}>{name}</h2>
						<p>
							{channelName} · {copy.session(id)}
						</p>
					</div>
				</div>
				<div className="head-actions">
					{label && <StatusTag label={label} />}
					{s && s.status !== "ended" && (
						<button
							className="btn small"
							type="button"
							onClick={() => void end()}
							disabled={ending}
						>
							{ending ? copy.saving : copy.endSession}
						</button>
					)}
					<button
						className="iconbtn info-toggle"
						type="button"
						title={w.contextOpen ? copy.hideContext : copy.showContext}
						aria-label={w.contextOpen ? copy.hideContext : copy.showContext}
						aria-pressed={w.contextOpen}
						onClick={w.toggleContext}
					>
						<Icon name="info" />
					</button>
				</div>
			</div>
			<div className="context-strip">
				<span>
					{copy.started}{" "}
					<strong style={{ color: "var(--ink)" }}>
						{formatDateTime(s?.started_at)}
					</strong>
				</span>
				{(outcomeName || identity) && (
					<div className="ml-auto flex flex-wrap items-center justify-end gap-2.5">
						{outcomeName && (
							<span className="tag blue">{copy.outcomeTag(outcomeName)}</span>
						)}
						{identity && (
							<span className={`tag ${identity.cls}`}>{identity.text}</span>
						)}
					</div>
				)}
			</div>
			{alerts.length > 0 && (
				<div className="commit-alert" role="alert">
					<strong>{copy.commitTitle}</strong>
					{alerts.map((alert) => (
						<p key={alert}>{alert}</p>
					))}
				</div>
			)}
			<div className="transcript" ref={transcriptRef} aria-live="polite">
				<div className="date-divider">
					{s?.call_date ?? "—"} · {id}
				</div>
				<DataStatus
					loading={session.loading || turns.loading}
					error={session.error || turns.error}
					empty={!turns.items.length}
				/>
				{turns.items.map((turn) => (
					<div key={turn.turn_id}>
						{turn.customer_text && (
							<div className="msg customer">
								<div
									className="mini-avatar"
									data-tone={avatarTone(s?.customer?.customer_id ?? id)}
								>
									{initials(s?.customer?.name)}
								</div>
								<div className="bubble">
									{turn.customer_text}
									<span className="msg-time">
										{formatDateTime(turn.created_at)}
									</span>
								</div>
							</div>
						)}
						{turn.agent_text && (
							<div className="msg agent">
								<div className="bubble">
									<MessageMarkdown text={turn.agent_text} />
									<span className="msg-time">
										{copy.aiTurn(turn.turn_number)}
										{turn.latency.total_ms != null
											? ` · ${turn.latency.total_ms} ms`
											: ""}
									</span>
								</div>
								<div className="mini-avatar me">AI</div>
							</div>
						)}
						{turn.is_handoff && (
							<div className="msg-note">
								{copy.handoffNote(turn.turn_number)}
							</div>
						)}
					</div>
				))}
			</div>
			<CopilotComposer
				key={id}
				suggestion={brief?.suggested_next_action ?? ""}
			/>
		</section>
	);
}

const REVERIFY_WARNING =
	"Historical prices, stock, promotions, and policies must be re-verified before advising.";

/** Cảnh báo lấy từ Call Brief thật: ưu đãi đã hết hạn, hoặc giá/chính sách cũ chưa được kiểm lại. */
function commitmentAlerts(
	brief: SessionResponse["call_brief"],
	copy: {
		promoExpired: (code: string, sku: string) => string;
		reverify: string;
	},
) {
	if (!brief) return [];
	const alerts = (brief.products_advised ?? [])
		.filter((item) => item.promo_code && item.promo_still_active === false)
		.map((item) => copy.promoExpired(item.promo_code as string, item.sku));
	if ((brief.stale_warnings ?? []).includes(REVERIFY_WARNING))
		alerts.push(copy.reverify);
	return alerts;
}

/**
 * Copilot cho nhân viên. Câu gợi ý lấy từ Call Brief; soạn thảo chỉ sao chép, chưa gửi ra kênh khách.
 */
function CopilotComposer({ suggestion }: { suggestion: string }) {
	const { t } = useI18n();
	const copy = t.workspace.conversation;
	const w = useWorkspace();
	const [draft, setDraft] = useState("");
	const copyDraft = async () => {
		try {
			await navigator.clipboard.writeText(draft);
			w.showToast(copy.copied);
		} catch {
			w.showToast(copy.copyFailed, { error: true });
		}
	};
	return (
		<div className="composer">
			<div className="suggestion">
				<div className="suggestion-head">
					<strong>
						{copy.suggested}{" "}
						<span className="font-medium text-faint">· {t.common.callBrief}</span>
					</strong>
					{suggestion && (
						<button
							className="mini-link"
							type="button"
							onClick={() => setDraft(suggestion)}
						>
							{copy.useReply}
						</button>
					)}
				</div>
				<p>{suggestion || copy.noSuggestion}</p>
			</div>
			<textarea
				value={draft}
				onChange={(e) => setDraft(e.target.value)}
				placeholder={copy.replyPlaceholder}
				aria-label={copy.replyAria}
			/>
			<div className="composer-bottom">
				<small>{copy.composerNote}</small>
				<div className="composer-actions">
					<button
						className="btn small"
						type="button"
						disabled={!draft}
						onClick={() => setDraft("")}
					>
						{copy.clear}
					</button>
					<button
						className="btn primary small"
						type="button"
						disabled={!draft.trim()}
						onClick={() => void copyDraft()}
					>
						{copy.copyReply}
					</button>
				</div>
			</div>
		</div>
	);
}
