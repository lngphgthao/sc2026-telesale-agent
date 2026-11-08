"use client";
import { useEffect, useRef, useState } from "react";
import {
	CHANNEL_LABELS,
	DataStatus,
	postSessionEnd,
	formatDateTime,
	initials,
	useApiPage,
	useApiResource,
} from "@/lib/api-data";
import type { IdentityStatus, SessionResponse, TurnItem } from "@/types/api";
import { channelIcon, customerName, sessionLabel } from "./inbox";
import { MessageMarkdown } from "./message-markdown";
import { useWorkspace } from "./workspace-provider";

const LIVE_POLL_MS = 3000;
const NOT_CONNECTED = "Agent-side actions are not connected yet";

export const IDENTITY_TAGS: Record<IdentityStatus, { cls: string; text: string }> = {
	resolved: { cls: "green", text: "Identity verified" },
	ambiguous: { cls: "amber", text: "Identity unconfirmed" },
	not_found: { cls: "", text: "New customer" },
	needs_input: { cls: "amber", text: "Identity needed" },
};

export function Conversation() {
	const w = useWorkspace();
	const id = w.activeSessionId;
	const base = id ? `/api/sessions/${encodeURIComponent(id)}` : null;
	const [ended, setEnded] = useState(false);
	const pollMs = ended ? undefined : LIVE_POLL_MS;
	const session = useApiResource<SessionResponse>(base, pollMs);
	const turns = useApiPage<TurnItem>(
		base ? `${base}/turns?limit=100` : null,
		pollMs,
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
				<div className="empty">Select an interaction from the inbox.</div>
			</section>
		);
	}
	const s = session.data;
	const label = s
		? sessionLabel({
				status: s.status,
				outcome: s.outcome ?? null,
				has_handoff: turns.items.some((t) => t.is_handoff),
			})
		: null;
	const icon = channelIcon(s?.channel ?? null);
	const name = s ? customerName(s) : id;
	const identity = s?.identity_status ? IDENTITY_TAGS[s.identity_status] : null;

	const end = async () => {
		if (!window.confirm("Kết thúc phiên và lưu bộ nhớ?")) return;
		setEnding(true);
		try {
			const result = await postSessionEnd(id, {
				customerId: s?.customer?.customer_id ?? null,
				metadata: null,
			});
			w.showToast(
				result.status === "failed"
					? `Chưa lưu được phiên${result.persistence_warning ? `: ${result.persistence_warning}` : "."}`
					: result.status === "empty_session"
						? "Phiên chưa có tin nhắn."
						: `Đã lưu phiên · ${result.working_events} sự kiện.`,
			);
			w.refresh();
		} catch (e) {
			w.showToast(
				e instanceof Error ? e.message : "Không kết thúc được phiên.",
			);
		} finally {
			setEnding(false);
		}
	};

	const showDetails = () =>
		w.openModal({
			title: "Interaction details",
			confirmText: "Close",
			body: (
				<>
					<div className="kv" style={{ marginBottom: 16 }}>
						<div>
							<label>Session ID</label>
							<strong>{id}</strong>
						</div>
						<div>
							<label>Channel</label>
							<strong>{CHANNEL_LABELS[s?.channel ?? ""] ?? s?.channel ?? "—"}</strong>
						</div>
						<div>
							<label>Customer profile</label>
							<strong>{s?.customer?.customer_id ?? "—"}</strong>
						</div>
						<div>
							<label>Call date</label>
							<strong>{s?.call_date ?? "—"}</strong>
						</div>
						<div>
							<label>Started</label>
							<strong>{formatDateTime(s?.started_at)}</strong>
						</div>
						<div>
							<label>Outcome</label>
							<strong>{s?.outcome ?? "—"}</strong>
						</div>
					</div>
					<p className="sub">
						Customer profile and runtime session are distinct records; a returning
						customer gets a new session.
					</p>
				</>
			),
		});

	return (
		<section className="card conversation">
			<div className="conversation-head">
				<div className="customer-title">
					<div className={`channel-icon ${icon.cls}`}>{icon.mark}</div>
					<div style={{ minWidth: 0 }}>
						<h2>{name}</h2>
						<p>
							{CHANNEL_LABELS[s?.channel ?? ""] ?? s?.channel ?? "—"} · Session {id}
						</p>
					</div>
				</div>
				<div className="head-actions">
					<select aria-label="Interaction status" value={label ?? "Open"} disabled title={NOT_CONNECTED}>
						<option>Open</option>
						<option>Pending</option>
						<option>Resolved</option>
						<option>Handoff</option>
					</select>
					<button className="iconbtn" type="button" title="Interaction details" onClick={showDetails}>
						···
					</button>
					{s && s.status !== "ended" && (
						<button className="btn small" type="button" onClick={() => void end()} disabled={ending}>
							{ending ? "Đang lưu…" : "End session"}
						</button>
					)}
				</div>
			</div>
			<div className="context-strip">
				<span>
					Started <strong style={{ color: "var(--ink)" }}>{formatDateTime(s?.started_at)}</strong>
				</span>
				{s?.outcome && <span className="tag blue">Outcome {s.outcome}</span>}
				{identity && <span className={`tag ${identity.cls}`}>{identity.text}</span>}
			</div>
			<div className="transcript" ref={transcriptRef} aria-live="polite">
				<div className="date-divider">
					{s?.call_date ?? "—"} · {id}
				</div>
				<DataStatus
					loading={session.loading || turns.loading}
					error={session.error || turns.error}
					empty={!turns.items.length}
				/>
				{turns.items.map((t) => (
					<div key={t.turn_id}>
						{t.customer_text && (
							<div className="msg customer">
								<div className="mini-avatar">{initials(s?.customer?.name)}</div>
								<div className="bubble">
									{t.customer_text}
									<span className="msg-time">{formatDateTime(t.created_at)}</span>
								</div>
							</div>
						)}
						{t.agent_text && (
							<div className="msg agent">
								<div className="bubble">
									<MessageMarkdown text={t.agent_text} />
									<span className="msg-time">
										AI · lượt {t.turn_number}
										{t.latency.total_ms != null ? ` · ${t.latency.total_ms} ms` : ""}
									</span>
								</div>
								<div className="mini-avatar me">AI</div>
							</div>
						)}
						{t.is_handoff && <div className="msg-note">ⓘ Chuyển máy cho nhân viên · lượt {t.turn_number}</div>}
					</div>
				))}
			</div>
			<div className="composer">
				<div className="suggestion">
					<div className="suggestion-head">
						<strong>
							✧ Suggested next action{" "}
							<span style={{ fontWeight: 500, color: "#929bb4" }}>· Call Brief</span>
						</strong>
						<button className="mini-link" type="button" disabled title={NOT_CONNECTED}>
							Use reply ↗
						</button>
					</div>
					<p>{s?.call_brief?.suggested_next_action || "Chưa có gợi ý từ Call Brief cho phiên này."}</p>
				</div>
				<textarea placeholder="Agent replies are not connected yet" disabled aria-label="Reply to the customer" />
				<div className="composer-bottom">
					<small>↳ The AI agent answers customers directly; human replies are not wired to the backend.</small>
					<div className="composer-actions">
						<button className="btn small" type="button" disabled title={NOT_CONNECTED}>
							Clear
						</button>
						<button className="btn primary small" type="button" disabled title={NOT_CONNECTED}>
							Send message ↗
						</button>
					</div>
				</div>
			</div>
		</section>
	);
}
