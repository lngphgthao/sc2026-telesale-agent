"use client";

import { useEffect, type ReactNode } from "react";
import summary from "@/features/chat/data/eval-summary.json";
import { useI18n } from "@/lib/i18n/provider";

type EvalCopy = ReturnType<typeof useI18n>["t"]["workspace"]["evaluation"];

function Stat({
	label,
	value,
	note,
	delay,
}: {
	label: string;
	value: ReactNode;
	note: string;
	delay: number;
}) {
	return (
		<div className="eval-stat" style={{ ["--i" as string]: delay }}>
			<div className="sub">{label}</div>
			<strong>{value}</strong>
			<small>{note}</small>
			<i
				className="ring"
				style={{ ["--v" as string]: 0, ["--rc" as string]: "var(--sunk)" }}
				aria-hidden
			/>
		</div>
	);
}

/** Cột so sánh baseline. Cột chưa có số giữ chiều cao 0, không vẽ phần trăm giả. */
function BaselineChart({
	columns,
}: {
	columns: {
		key: string;
		sub: string;
		baseline: number | null;
		system: number | null;
	}[];
}) {
	useEffect(() => {
		const reduce = window.matchMedia(
			"(prefers-reduced-motion: reduce)",
		).matches;
		const apply = () => {
			document.querySelectorAll<HTMLElement>(".cmp-bar").forEach((bar) => {
				bar.style.height = `${bar.dataset.h ?? 0}%`;
			});
		};
		if (reduce) {
			apply();
			return;
		}
		const frame = requestAnimationFrame(() => requestAnimationFrame(apply));
		return () => cancelAnimationFrame(frame);
	}, [columns]);
	return (
		<div className="cmp">
			{columns.map((column) => (
				<div className="cmp-col" key={column.key}>
					<div className="cmp-bars">
						<div className="cmp-bar base" data-h={column.baseline ?? 0}>
							<b>{column.baseline == null ? "—" : `${column.baseline}%`}</b>
						</div>
						<div className="cmp-bar mem" data-h={column.system ?? 0}>
							<b>{column.system == null ? "—" : `${column.system}%`}</b>
						</div>
					</div>
					<div className="cmp-label">
						{column.key}
						<small>{column.sub}</small>
					</div>
				</div>
			))}
		</div>
	);
}

/** Một ô số; `value` null là chưa đo, không điền số giả. */
function cell(copy: EvalCopy, index: number, label: string, note: string, value: string | null) {
	return (
		<Stat key={label} delay={index} label={label} value={value ?? copy.unavailable} note={note} />
	);
}

/** Dashboard chỉ số trong đề. Số lấy từ `eval-summary.json`, sinh từ artifact của lần chạy eval. */
export function EvaluationView() {
	const { t, locale } = useI18n();
	const copy = t.workspace.evaluation;
	const number = (value: number, digits = 1) =>
		new Intl.NumberFormat(locale, { maximumFractionDigits: digits }).format(value);
	const percent = (value: number) => `${number(value)}%`;
	const { system, baseline, latency_ms: latency, rag } = summary;
	const quality = [
		[copy.rqr, copy.rqrNote, percent(system.rqr)],
		[copy.ccr, copy.ccrNote, percent(system.ccr)],
		[copy.tsr, copy.tsrNote, percent(system.tsr)],
		[copy.hr, copy.hrNote, percent(system.hr)],
		[copy.hrPrice, copy.hrPriceNote, percent(system.hr_price)],
		[copy.wer, copy.werNote, null],
		[copy.cer, copy.cerNote, null],
		[copy.entityPhone, copy.entityPhoneNote, null],
		[copy.entityMoney, copy.entityMoneyNote, null],
	] as const;
	const extra = [
		summary.tool_calls
			? [
					copy.toolAccuracy,
					copy.toolValueNote(
						percent(summary.tool_calls.precision),
						percent(summary.tool_calls.recall),
						summary.tool_calls.labeled_turns,
						summary.tool_calls.total_turns,
					),
					percent(summary.tool_calls.f1),
				]
			: [copy.toolAccuracy, copy.toolNote, null],
		[copy.recall3, copy.ragOldNote(rag.questions, rag.measured_on), percent(rag.recall_at_3)],
		[copy.recall5, copy.ragOldNote(rag.questions, rag.measured_on), percent(rag.recall_at_5)],
		[copy.cost, copy.costValueNote(number(summary.cost_per_call_usd.off_peak, 4)), `$${number(summary.cost_per_call_usd.peak, 4)}`],
		[copy.agreement, copy.agreementNote, null],
		[copy.ttfaP95, copy.ttfaNote, null],
		[copy.brief, copy.briefNote, latency.call_brief_p95 == null ? null : copy.ms(latency.call_brief_p95)],
	] as [string, string, string | null][];
	const performance = [
		[copy.ttftP50, copy.ttftNote(summary.customer_turns), latency.ttft_p50],
		[copy.ttftP95, copy.ttftNote(summary.customer_turns), latency.ttft_p95],
		[copy.answerP50, copy.answerNote, latency.answer_p50],
		[copy.answerP95, copy.answerNote, latency.answer_p95],
		[copy.totalP50, copy.totalNote(summary.customer_turns), latency.total_p50],
		[copy.totalP95, copy.totalNote(summary.customer_turns), latency.total_p95],
	] as const;
	return (
		<>
			<div className="page-head">
				<div>
					<h1>{t.workspace.titles.evaluation}</h1>
				</div>
			</div>
			<div className="banner" role="note">
				{copy.notice} {copy.source(summary.run, summary.date, summary.scenarios, summary.turns)}
			</div>

			<section className="eval-section">
				<h2>{copy.m1Title}</h2>
				<p className="eval-lede">{copy.m1Sub}</p>
				<div className="eval-grid">
					{quality.map(([label, note, value], index) => cell(copy, index, label, note, value))}
				</div>
			</section>

			<section className="card eval-compare">
				<div className="card-head">
					<div>
						<h2>{copy.baselineTitle}</h2>
						<div className="mutedline">{copy.baselineSub}</div>
					</div>
				</div>
				<BaselineChart
					columns={[
						{ key: "RQR", sub: copy.cmpRqr, baseline: baseline.rqr, system: system.rqr },
						{ key: "CCR", sub: copy.cmpCcr, baseline: baseline.ccr, system: system.ccr },
						{ key: "TSR", sub: copy.cmpTsr, baseline: baseline.tsr, system: system.tsr },
						{ key: "HR", sub: copy.cmpHr, baseline: baseline.hr_price, system: system.hr_price },
					]}
				/>
				<div className="cmp-legend">
					<span>
						<i style={{ background: "linear-gradient(#c6cdf0, #a3acdc)" }} />
						{copy.noMemory}
					</span>
					<span>
						<i style={{ background: "linear-gradient(#43e6bd, #4f6bff)" }} />
						{copy.withMemory}
					</span>
					<span>{copy.lowerBetter}</span>
				</div>
				<div className="eval-grid eval-grid-pair">
					{cell(copy, 0, copy.rqrDrop, copy.rqrDropNote, percent(summary.rqr_relative_reduction))}
					{cell(copy, 1, copy.turns, copy.turnsNote, number(summary.turns_per_call, 2))}
				</div>
			</section>

			<section className="eval-section">
				<h2>{copy.performanceTitle}</h2>
				<div className="eval-grid">
					{performance.map(([label, note, value], index) =>
						cell(copy, index, label, note, value == null ? null : copy.ms(value)),
					)}
				</div>
			</section>

			<section className="eval-section">
				<h2>{copy.m2Title}</h2>
				<div className="eval-grid">
					{cell(copy, 0, copy.callsToClose, copy.callsNote(summary.closed), copy.callsValue(summary.calls_to_close))}
					{extra.map(([label, note, value], index) => cell(copy, index + 1, label, note, value))}
				</div>
			</section>
		</>
	);
}
