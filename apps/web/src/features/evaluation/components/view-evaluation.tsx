"use client";

import summary from "@/features/evaluation/data/eval-summary.json";
import { DataStatus, LIST_MAX_AGE_MS, useApiResource } from "@/lib/api/api-data";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import type { SessionStats } from "@/types/api";

type Copy = ReturnType<typeof useI18n>["t"]["workspace"]["evaluation"];

/** A target from the brief: "≤ 5%" is { op: "max", value: 5 }. */
type Target = { op: "min" | "max"; value: number };

type Metric = {
	key: string;
	label: string;
	note: string;
	/** null = not measured yet. Never filled with a placeholder number. */
	value: number | null;
	unit: "%" | "ms";
	target?: Target;
	/** Right end of the gauge. */
	max: number;
};

const meets = (value: number, target: Target) =>
	target.op === "max" ? value <= target.value : value >= target.value;

const format = (value: number, unit: Metric["unit"], copy: Copy) =>
	unit === "ms" ? copy.ms(Math.round(value)) : `${Math.round(value * 10) / 10}%`;

/**
 * One metric with its target from the brief drawn on a gauge. Unmeasured metrics keep the gauge
 * (dashed) so the target stays visible, and say "not measured" instead of showing a number.
 */
function MetricTile({ metric, copy, hero = false }: { metric: Metric; copy: Copy; hero?: boolean }) {
	const { value, target, max, unit } = metric;
	const measured = value != null;
	const ok = measured && target ? meets(value, target) : null;
	const at = (n: number) => `${Math.min(100, Math.max(0, (n / max) * 100))}%`;
	return (
		<div
			className={`flex flex-col gap-3 rounded-[20px] border p-4 ${
				hero
					? "border-cham-600/40 bg-[color-mix(in_srgb,var(--cham-600)_7%,var(--panel))]"
					: "border-line bg-panel"
			}`}
		>
			<div className="flex items-start justify-between gap-3">
				<div className="min-w-0">
					<h3 className="m-0 text-sm font-semibold text-ink">{metric.label}</h3>
					<p className="m-0 mt-0.5 text-xs text-muted">{metric.note}</p>
				</div>
				{target && (
					<span className="shrink-0 rounded-full border border-line px-2 py-0.5 text-[11.5px] font-semibold text-body">
						{copy.target} {target.op === "max" ? "≤" : "≥"} {format(target.value, unit, copy)}
					</span>
				)}
			</div>
			<div className="flex items-end gap-2">
				{measured ? (
					<b className={`font-display leading-none font-semibold tabular-nums text-ink ${hero ? "text-[40px]" : "text-[28px]"}`}>
						{format(value, unit, copy)}
					</b>
				) : (
					<span className={`font-display leading-none font-semibold text-faint ${hero ? "text-[28px]" : "text-xl"}`}>
						{copy.unavailable}
					</span>
				)}
				{ok != null && (
					<span
						className={`mb-0.5 inline-flex items-center gap-1 text-xs font-semibold [&_.ico]:size-3.5 ${ok ? "text-(--ngoc-ink)" : "text-(--red-ink)"}`}
					>
						<Icon name={ok ? "check" : "alert"} />
						{ok ? copy.meetsTarget : copy.missesTarget}
					</span>
				)}
			</div>
			<div className="relative mt-auto h-5" aria-hidden="true">
				<span
					className={`absolute inset-x-0 top-2 h-1 rounded-full ${measured ? "bg-sunk" : "border-t border-dashed border-line-strong"}`}
				/>
				{measured && (
					<span
						className="absolute top-2 left-0 h-1 rounded-full"
						style={{
							width: at(value),
							background: ok === false ? "var(--red-ink)" : ok ? "var(--ngoc-ink)" : "var(--link)",
						}}
					/>
				)}
				{target && (
					<span className="absolute top-0 h-5 w-0.5 rounded-full bg-ink/60" style={{ left: at(target.value) }} />
				)}
			</div>
		</div>
	);
}

/** p50 and p95 of one latency on a shared track, with the p95 target from the brief. */
function LatencyTrack({
	label,
	note,
	p50,
	p95,
	target,
	copy,
}: {
	label: string;
	note: string;
	p50: number | null | undefined;
	p95: number | null | undefined;
	target: number;
	copy: Copy;
}) {
	const max = Math.max(target * 1.5, p95 ?? 0, p50 ?? 0);
	const at = (n: number) => `${(n / max) * 100}%`;
	const ok = p95 != null ? p95 <= target : null;
	return (
		<div className="rounded-[20px] border border-line bg-panel p-4">
			<div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
				<h3 className="m-0 text-sm font-semibold text-ink">{label}</h3>
				<span className="text-xs text-muted">{note}</span>
			</div>
			<div className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
				<span>
					<span className="text-muted">p50 </span>
					<b className="tabular-nums text-ink">{p50 != null ? copy.ms(p50) : copy.unavailable}</b>
				</span>
				<span>
					<span className="text-muted">p95 </span>
					<b className="tabular-nums text-ink">{p95 != null ? copy.ms(p95) : copy.unavailable}</b>
				</span>
				{ok != null && (
					<span
						className={`inline-flex items-center gap-1 text-xs font-semibold [&_.ico]:size-3.5 ${ok ? "text-(--ngoc-ink)" : "text-(--red-ink)"}`}
					>
						<Icon name={ok ? "check" : "alert"} />
						{ok ? copy.meetsTarget : copy.missesTarget}
					</span>
				)}
			</div>
			<div className="relative mt-4 h-7" aria-hidden="true">
				<span className="absolute inset-x-0 top-3 h-1.5 rounded-full bg-sunk" />
				<span
					className="absolute top-3 h-1.5 rounded-full bg-[color-mix(in_srgb,var(--ngoc)_28%,transparent)]"
					style={{ left: 0, width: at(target) }}
				/>
				{p50 != null && (
					<span
						className="absolute top-2 size-3.5 -translate-x-1/2 rounded-full border-2 border-link bg-panel"
						style={{ left: at(p50) }}
					/>
				)}
				{p95 != null && (
					<span
						className={`absolute top-2 size-3.5 -translate-x-1/2 rounded-full ${ok ? "bg-link" : "bg-(--red-ink)"}`}
						style={{ left: at(p95) }}
					/>
				)}
				<span className="absolute top-0 h-7 w-0.5 bg-ink/60" style={{ left: at(target) }} />
				<span
					className="absolute -bottom-4 -translate-x-1/2 text-[11px] whitespace-nowrap text-muted"
					style={{ left: at(target) }}
				>
					p95 ≤ {copy.ms(target)}
				</span>
			</div>
		</div>
	);
}

function Group({
	title,
	sub,
	children,
	aside,
}: {
	title: string;
	sub: string;
	children: React.ReactNode;
	aside?: React.ReactNode;
}) {
	return (
		<section className="mb-6">
			<div className="mb-3 flex flex-wrap items-end justify-between gap-2">
				<div>
					<h2 className="m-0 font-display text-lg font-semibold text-ink">{title}</h2>
					<p className="sub m-0 mt-0.5 text-[13px]">{sub}</p>
				</div>
				{aside}
			</div>
			{children}
		</section>
	);
}

/**
 * Metrics grouped as the brief asks (C.2, C.4, appendix A). Only measured numbers are shown;
 * everything else keeps its target visible and reads "not measured".
 */
export function EvaluationView() {
	const { t, locale } = useI18n();
	const copy = t.workspace.evaluation;
	const number = (value: number, digits = 1) => new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(value);
	const percent = (value: number) => number(value) + "%";
	const stats = useApiResource<SessionStats>("/api/sessions/stats", undefined, LIST_MAX_AGE_MS);
	const latency = stats.data?.latency;
	const calls = stats.data?.calls_to_close;

	const m1: Metric[] = [
		{ key: "ccr", label: copy.ccr, note: copy.ccrNote, value: summary.system.ccr, unit: "%", max: 100 },
		{ key: "tsr", label: copy.tsr, note: copy.tsrNote, value: summary.system.tsr, unit: "%", max: 100, target: { op: "min", value: 70 } },
		{ key: "hr", label: copy.hr, note: copy.hrNote, value: summary.system.hr, unit: "%", max: 20 },
		{ key: "hrPrice", label: copy.hrPrice, note: copy.hrPriceNote, value: summary.system.hr_price, unit: "%", max: 20, target: { op: "max", value: 5 } },
	];
	const rqr: Metric = { key: "rqr", label: copy.rqr, note: copy.rqrNote, value: summary.system.rqr, unit: "%", max: 100 };
	const rqrDrop: Metric = {
		key: "rqrDrop", label: copy.rqrDrop, note: copy.rqrDropNote, value: summary.rqr_relative_reduction, unit: "%", max: 100,
		target: { op: "min", value: 40 },
	};
	const asr: Metric[] = [
		{ key: "wer", label: copy.wer, note: copy.werNote, value: null, unit: "%", max: 40 },
		{ key: "cer", label: copy.cer, note: copy.cerNote, value: null, unit: "%", max: 40 },
		{ key: "entityPhone", label: copy.entityPhone, note: copy.entityPhoneNote, value: null, unit: "%", max: 100 },
		{ key: "entityMoney", label: copy.entityMoney, note: copy.entityMoneyNote, value: null, unit: "%", max: 100 },
	];
	const voice: Metric[] = [
		{ key: "brief", label: copy.brief, note: copy.briefNote, value: summary.latency_ms.call_brief_p95, unit: "ms", max: 7500, target: { op: "max", value: 5000 } },
		{ key: "ttfa", label: copy.ttfaP95, note: copy.ttfaNote, value: null, unit: "ms", max: 4000, target: { op: "max", value: 2500 } },
	];
	const m2: Metric[] = [
		{ key: "tool", label: copy.toolAccuracy, note: copy.toolValueNote(percent(summary.tool_calls.precision), percent(summary.tool_calls.recall), summary.tool_calls.labeled_turns, summary.tool_calls.total_turns), value: summary.tool_calls.f1, unit: "%", max: 100 },
		{ key: "recall3", label: copy.recall3, note: copy.ragOldNote(summary.rag.questions, summary.rag.measured_on), value: summary.rag.recall_at_3, unit: "%", max: 100 },
		{ key: "recall5", label: copy.recall5, note: copy.ragOldNote(summary.rag.questions, summary.rag.measured_on), value: summary.rag.recall_at_5, unit: "%", max: 100 },
		{ key: "agreement", label: copy.agreement, note: copy.agreementNote, value: null, unit: "%", max: 100 },
	];
	const all = [rqr, rqrDrop, ...m1, ...asr, ...voice, ...m2];
	// Coverage counts offline metrics; live statistics are separate below.
	const evalLatencies = [summary.latency_ms.ttft_p95, summary.latency_ms.answer_p95, summary.latency_ms.total_p95];
	const measured = all.filter((m) => m.value != null).length + evalLatencies.filter((v) => v != null).length + 3;
	const total = all.length + evalLatencies.length + 3;
	const baselineRows: [string, number | null, number, boolean][] = [
		[copy.rqr, summary.baseline.rqr, summary.system.rqr, true],
		[copy.ccr, summary.baseline.ccr, summary.system.ccr, true],
		[copy.tsr, summary.baseline.tsr, summary.system.tsr, true],
		[copy.hr, summary.baseline.hr, summary.system.hr, true],
		[copy.hrPrice, summary.baseline.hr_price, summary.system.hr_price, true],
		[copy.turns, null, summary.turns_per_call, false],
	];

	return (
		<>
			<div className="page-head">
				<div>
					<h1>{t.workspace.titles.evaluation}</h1>
					<p className="sub mt-1">{copy.notice}</p>
				</div>
			</div>
			<p className="sub mb-4">{copy.source(summary.run, summary.date, summary.scenarios, summary.turns)}</p>
			<div className="card mb-6 flex flex-wrap items-center gap-x-6 gap-y-3 p-4">
				<div>
					<span className="block text-[13px] font-semibold text-muted">{copy.measuredTitle}</span>
					<b className="font-display text-2xl font-semibold tabular-nums text-ink">
						{measured}/{total}
					</b>
				</div>
				<div className="min-w-[200px] flex-1">
					<div className="flex h-2.5 gap-0.5 overflow-hidden rounded-full bg-sunk" aria-hidden="true">
						<span className="h-full rounded-full bg-link" style={{ width: `${(measured / total) * 100}%` }} />
					</div>
					<p className="m-0 mt-1.5 text-xs text-muted">{copy.measuredNote}</p>
				</div>
			</div>

			<Group title={copy.m1Title} sub={copy.m1Sub}>
				<div className="grid grid-cols-1 gap-3 lg:grid-cols-[1.4fr_1fr_1fr]">
					<div className="grid gap-3 lg:row-span-2">
						<MetricTile metric={rqr} copy={copy} hero />
						<MetricTile metric={rqrDrop} copy={copy} />
					</div>
					{m1.map((metric) => (
						<MetricTile key={metric.key} metric={metric} copy={copy} />
					))}
				</div>
			</Group>

			<Group title={copy.baselineTitle} sub={copy.baselineSub}>
				<div className="card overflow-x-auto">
					<table className="w-full min-w-[520px] text-left text-sm">
						<thead>
							<tr className="text-xs text-muted">
								<th className="px-4 py-2.5 font-semibold">{copy.metricColumn}</th>
								<th className="px-4 py-2.5 font-semibold">{copy.noMemory}</th>
								<th className="px-4 py-2.5 font-semibold">{copy.withMemory}</th>
								<th className="px-4 py-2.5 font-semibold">{copy.diffColumn}</th>
							</tr>
						</thead>
						<tbody>
							{baselineRows.map(([label, baseline, system, percentage]) => (
								<tr key={label} className="border-t border-line">
									<th className="px-4 py-2.5 font-medium text-ink">{label}</th>
									<td className="px-4 py-2.5 tabular-nums">{baseline == null ? "—" : percentage ? percent(baseline) : number(baseline, 2)}</td>
									<td className="px-4 py-2.5 tabular-nums">{percentage ? percent(system) : number(system, 2)}</td>
									<td className="px-4 py-2.5 tabular-nums">{baseline == null ? "—" : (system - baseline > 0 ? "+" : "") + number(system - baseline) + (percentage ? " pp" : "")}</td>
								</tr>
							))}
						</tbody>
					</table>
					<p className="m-0 border-t border-line px-4 py-3 text-xs text-muted">
						{copy.lowerBetter}.
					</p>
				</div>
			</Group>

			<Group title={copy.asrTitle} sub={copy.asrSub}>
				<div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-4">
					{asr.map((metric) => (
						<MetricTile key={metric.key} metric={metric} copy={copy} />
					))}
				</div>
			</Group>

			<Group title={copy.performanceTitle} sub={copy.performanceSub}>
				<div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
					<LatencyTrack
						label={copy.ttft}
						note={copy.ttftNote(summary.customer_turns)}
						p50={summary.latency_ms.ttft_p50}
						p95={summary.latency_ms.ttft_p95}
						target={3000}
						copy={copy}
					/>
					<LatencyTrack
						label={copy.total}
						note={copy.totalNote(summary.customer_turns)}
						p50={summary.latency_ms.total_p50}
						p95={summary.latency_ms.total_p95}
						target={8000}
						copy={copy}
					/>
					<LatencyTrack label={copy.answerP95} note={copy.answerNote} p50={summary.latency_ms.answer_p50} p95={summary.latency_ms.answer_p95} target={8000} copy={copy} />
					{voice.map((metric) => (
						<MetricTile key={metric.key} metric={metric} copy={copy} />
					))}
				</div>
			</Group>

			<Group title={copy.m2Title} sub={copy.m2Sub}>
				<div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
					<div className="flex flex-col gap-3 rounded-[20px] border border-line bg-panel p-4">
						<div>
							<h3 className="m-0 text-sm font-semibold text-ink">{copy.callsToClose}</h3>
							<p className="m-0 mt-0.5 text-xs text-muted">{copy.callsNote(summary.closed)}</p>
						</div>
						{summary.calls_to_close != null ? (
							<b className="font-display text-[28px] leading-none font-semibold tabular-nums text-ink">
								{copy.callsValue(summary.calls_to_close)}
							</b>
						) : (
							<span className="font-display text-xl leading-none font-semibold text-faint">{copy.unavailable}</span>
						)}
					</div>
					{m2.map((metric) => (
						<MetricTile key={metric.key} metric={metric} copy={copy} />
					))}
					<div className="flex flex-col gap-3 rounded-[20px] border border-line bg-panel p-4">
						<div>
							<h3 className="m-0 text-sm font-semibold text-ink">{copy.cost}</h3>
							<p className="m-0 mt-0.5 text-xs text-muted">{copy.costValueNote(number(summary.cost_per_call_usd.off_peak, 4))}</p>
						</div>
						<b className="font-display text-[28px] leading-none font-semibold tabular-nums text-ink">${number(summary.cost_per_call_usd.peak, 4)}</b>
					</div>
				</div>
			</Group>
			<Group title={copy.liveTitle} sub={copy.liveNote}>
				<DataStatus loading={stats.loading && !stats.data} error={stats.error} />
				<div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
					<LatencyTrack label={copy.ttft} note={copy.ttftNote(latency?.ttft_samples ?? 0)} p50={latency?.ttft_p50_ms} p95={latency?.ttft_p95_ms} target={3000} copy={copy} />
					<LatencyTrack label={copy.total} note={copy.totalNote(latency?.samples ?? 0)} p50={latency?.p50_ms} p95={latency?.p95_ms} target={8000} copy={copy} />
					<div className="rounded-[20px] border border-line bg-panel p-4">
						<h3 className="m-0 text-sm font-semibold text-ink">{copy.callsToClose}</h3>
						<p className="mt-1 text-xs text-muted">{copy.callsNote(calls?.customers ?? 0)}</p>
						<b className="font-display text-2xl tabular-nums text-ink">{calls?.average != null ? copy.callsValue(calls.average) : copy.unavailable}</b>
					</div>
				</div>
			</Group>
		</>
	);
}
