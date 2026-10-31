"use client";
import { useEffect } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { Inbox } from "@/features/chat/components/inbox";
import { Conversation } from "@/features/chat/components/conversation";
import { ContextPanel } from "@/features/chat/components/context-panel";
import { useApiResource } from "@/lib/api-data";
import type { SessionStats } from "@/types/api";

export function WorkspaceView() {
	const w = useWorkspace();
	const stats = useApiResource<SessionStats>("/api/sessions/stats");
	const { reload } = stats;
	useEffect(() => {
		if (w.refreshKey) reload();
	}, [w.refreshKey, reload]);
	const s = stats.data;
	const count = (value: number | undefined) => (value === undefined ? "—" : String(value).padStart(2, "0"));
	const kpis = [
		{ l: "Open sessions", v: count(s?.active), s: "Not yet ended, all channels" },
		{ l: "Callbacks scheduled", v: count(s?.by_outcome.hen_goi_lai), s: "Ended with outcome hen_goi_lai" },
		{ l: "Handoffs", v: count(s?.handoff), s: "Transferred to a human agent" },
		{ l: "Ended sessions", v: count(s?.ended), s: "Finalized with memory saved" },
	];
	return (
		<div>
			<div className="mb-5 flex items-center justify-between gap-4">
				<div>
					<div className="text-[11px] font-extrabold uppercase tracking-wider text-[#3859d7] ">
						Customer operations
					</div>
					<h1 className="mt-1 text-[25px] font-bold tracking-tight">Workspace</h1>
					<p className="mt-1 text-[13px] text-[#6b7788]">
						Keep every conversation connected. Pick up where your customer left off.
					</p>
				</div>
			</div>
			{stats.error && (
				<p role="alert" className="mb-3 text-xs text-[#b42318]">
					Backend unavailable: {stats.error}
				</p>
			)}
			<div className="mb-5 grid grid-cols-4 gap-3 max-[850px]:grid-cols-2">
				{kpis.map((k) => (
					<div key={k.l} className="rounded-[14px] border bg-white px-4 py-4">
						<div className="flex justify-between text-xs text-[#6b7788]">{k.l}</div>
						<strong className="mt-2 block text-[25px]">{k.v}</strong>
						<small className="text-[11px] text-[#6b7788]">{k.s}</small>
					</div>
				))}
			</div>
			<div className="grid min-h-[650px] grid-cols-[0.82fr_1.48fr_0.9fr] items-stretch gap-3.5 max-[1250px]:grid-cols-2 max-[850px]:grid-cols-1">
				<Inbox />
				<Conversation />
				<div className="max-[1250px]:col-span-2 max-[850px]:col-span-1">
					<ContextPanel />
				</div>
			</div>
		</div>
	);
}
