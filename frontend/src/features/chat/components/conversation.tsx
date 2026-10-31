"use client";
import { useEffect, useState } from "react";
import {
	CHANNEL_LABELS,
	DataStatus,
	fetchJson,
	formatDateTime,
	useApiPage,
	useApiResource,
} from "@/lib/api-data";
import type { EndSessionResult, SessionResponse, TurnItem } from "@/types/api";
import { customerName, sessionLabel, stClass } from "./inbox";
import { MessageMarkdown } from "./message-markdown";
import { useWorkspace } from "./workspace-provider";

const LIVE_POLL_MS = 2000;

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

	if (!id) {
		return (
			<section className="grid min-h-[250px] place-items-center rounded-2xl border bg-white text-xs text-[#6b7788]">
				Select an interaction from the inbox.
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

	const end = async () => {
		if (!window.confirm("Kết thúc phiên và lưu bộ nhớ?")) return;
		setEnding(true);
		try {
			const result = await fetchJson<EndSessionResult>(
				`/api/sessions/${encodeURIComponent(id)}/end`,
				{
					method: "POST",
					headers: { "Content-Type": "application/json" },
					body: "{}",
				},
			);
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

	return (
		<section className="flex min-h-0 flex-col overflow-hidden rounded-2xl border bg-white">
			<div className="flex items-center justify-between gap-3 border-b px-5 py-4">
				<div className="min-w-0">
					<h2 className="text-[15px] font-semibold">
						{s ? customerName(s) : id}
					</h2>
					<p className="mt-1 text-[11px] text-[#6b7788]">
						{CHANNEL_LABELS[s?.channel ?? ""] ?? s?.channel ?? "—"} · {id} ·{" "}
						{formatDateTime(s?.started_at)}
					</p>
				</div>
				<div className="flex items-center gap-2">
					{label && (
						<span
							className={`rounded-md px-2 py-1 text-[10px] font-bold ${stClass(label)}`}
						>
							{label}
						</span>
					)}
					{s?.status !== "ended" && (
						<button
							type="button"
							onClick={() => void end()}
							disabled={ending || !s}
							className="rounded-lg border bg-white px-2 py-2 text-[11px] font-semibold disabled:opacity-40"
						>
							{ending ? "Đang lưu…" : "End session"}
						</button>
					)}
				</div>
			</div>
			{s?.outcome && (
				<div className="border-b bg-[#fbfcff] px-4 py-2.5 text-[11px]">
					Outcome <strong>{s.outcome}</strong>
				</div>
			)}
			<div className="min-h-[250px] flex-1 overflow-auto px-5 py-5">
				<DataStatus
					loading={session.loading || turns.loading}
					error={session.error || turns.error}
					empty={!turns.items.length}
				/>
				{turns.items.map((t) => (
					<div key={t.turn_id}>
						{t.customer_text && (
							<div className="mb-3 flex items-end gap-2">
								<div className="max-w-[82%] rounded-[13px] rounded-bl bg-[#f1f3f7] px-3 py-2.5 text-xs">
									{t.customer_text}
									<span className="mt-1 block text-[9px] opacity-70">
										{formatDateTime(t.created_at)}
									</span>
								</div>
							</div>
						)}
						{t.agent_text && (
							<div className="mb-3 flex items-end justify-end gap-2">
								<div className="max-w-[82%] rounded-[13px] rounded-br bg-[#405bd3] px-3 py-2.5 text-xs text-white">
									<MessageMarkdown text={t.agent_text} />
									<span className="mt-1 block text-[9px] opacity-70">
										AI · lượt {t.turn_number}
										{t.latency.total_ms != null
											? ` · ${t.latency.total_ms} ms`
											: ""}
										{t.is_handoff ? " · chuyển máy" : ""}
									</span>
								</div>
							</div>
						)}
					</div>
				))}
			</div>
			{s?.call_brief?.suggested_next_action && (
				<div className="border-t px-4 pb-4 pt-3">
					<div className="rounded-[10px] border bg-[#f7f8ff] px-3 py-2.5">
						<strong className="text-[11px] text-[#4357bc]">
							✧ Suggested next action · Call Brief
						</strong>
						<p className="mt-1 text-[11px] text-[#596579]">
							{s.call_brief.suggested_next_action}
						</p>
					</div>
				</div>
			)}
		</section>
	);
}
