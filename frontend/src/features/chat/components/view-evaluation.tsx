"use client";

import { useEffect, useState, type ReactNode } from "react";
import { DataStatus, LIST_MAX_AGE_MS, useApiResource } from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { SessionStats } from "@/types/api";

type EvalCopy = ReturnType<typeof useI18n>["t"]["workspace"]["evaluation"];

function useAnimatedNumber(value: number | null) {
	const [shown, setShown] = useState(value);
	useEffect(() => {
		if (value == null) {
			setShown(null);
			return;
		}
		const reduce = window.matchMedia(
			"(prefers-reduced-motion: reduce)",
		).matches;
		if (reduce) {
			setShown(value);
			return;
		}
		const start = performance.now();
		let frame = 0;
		const tick = (now: number) => {
			const k = Math.min(1, (now - start) / 900);
			const eased = 1 - (1 - k) ** 3;
			setShown(k >= 1 ? value : value * eased);
			if (k < 1) frame = requestAnimationFrame(tick);
		};
		frame = requestAnimationFrame(tick);
		return () => cancelAnimationFrame(frame);
	}, [value]);
	return shown;
}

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

function Milliseconds({
	value,
	format,
}: {
	value: number | null;
	format: (n: number) => string;
}) {
	const shown = useAnimatedNumber(value);
	if (shown == null) return "—";
	return format(Math.round(shown));
}

function Calls({
	value,
	format,
}: {
	value: number | null;
	format: (n: number) => string;
}) {
	const shown = useAnimatedNumber(value);
	if (shown == null || value == null) return "—";
	const settled = Math.abs(shown - value) < 0.05 ? value : shown;
	return format(Number(settled.toFixed(2)));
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

function gap(copy: EvalCopy, index: number, label: string, note: string) {
	return (
		<Stat
			key={label}
			delay={index}
			label={label}
			value={copy.unavailable}
			note={note}
		/>
	);
}

/** Dashboard chỉ số trong đề. Độ trễ và Calls-to-Close lấy từ phiên đã lưu. */
export function EvaluationView() {
	const { t } = useI18n();
	const copy = t.workspace.evaluation;
	const stats = useApiResource<SessionStats>(
		"/api/sessions/stats",
		undefined,
		LIST_MAX_AGE_MS,
	);
	const latency = stats.data?.latency;
	const calls = stats.data?.calls_to_close;
	const quality = [
		[copy.rqr, copy.rqrNote],
		[copy.ccr, copy.ccrNote],
		[copy.tsr, copy.tsrNote],
		[copy.hr, copy.hrNote],
		[copy.hrPrice, copy.hrPriceNote],
		[copy.wer, copy.werNote],
		[copy.cer, copy.cerNote],
		[copy.entityPhone, copy.entityPhoneNote],
		[copy.entityMoney, copy.entityMoneyNote],
	] as const;
	const extra = [
		[copy.toolAccuracy, copy.toolNote],
		[copy.recall3, copy.recall3Note],
		[copy.recall5, copy.recall5Note],
		[copy.cost, copy.costNote],
		[copy.agreement, copy.agreementNote],
		[copy.ttfaP95, copy.ttfaNote],
		[copy.brief, copy.briefNote],
	] as const;
	return (
		<>
			<div className="page-head">
				<div>
					<h1>{t.workspace.titles.evaluation}</h1>
				</div>
			</div>
			<div className="banner" role="note">
				{copy.notice}
			</div>
			<DataStatus loading={stats.loading && !stats.data} error={stats.error} />

			<section className="eval-section">
				<h2>{copy.m1Title}</h2>
				<p className="eval-lede">{copy.m1Sub}</p>
				<div className="eval-grid">
					{quality.map(([label, note], index) => gap(copy, index, label, note))}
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
						{ key: "RQR", sub: copy.cmpRqr, baseline: null, system: null },
						{ key: "CCR", sub: copy.cmpCcr, baseline: null, system: null },
						{ key: "TSR", sub: copy.cmpTsr, baseline: null, system: null },
						{ key: "HR", sub: copy.cmpHr, baseline: null, system: null },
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
				<p className="eval-lede eval-compare-note">{copy.baselineEmpty}</p>
				<div className="eval-grid eval-grid-pair">
					<Stat
						delay={0}
						label={copy.rqrDrop}
						value={copy.unavailable}
						note={copy.rqrDropNote}
					/>
					<Stat
						delay={1}
						label={copy.turns}
						value={copy.unavailable}
						note={copy.turnsNote}
					/>
				</div>
			</section>

			<section className="eval-section">
				<h2>{copy.performanceTitle}</h2>
				<div className="eval-grid">
					<Stat
						delay={0}
						label={copy.ttftP50}
						value={
							<Milliseconds
								value={latency?.ttft_p50_ms ?? null}
								format={copy.ms}
							/>
						}
						note={copy.ttftNote(latency?.ttft_samples ?? 0)}
					/>
					<Stat
						delay={1}
						label={copy.ttftP95}
						value={
							<Milliseconds
								value={latency?.ttft_p95_ms ?? null}
								format={copy.ms}
							/>
						}
						note={copy.ttftNote(latency?.ttft_samples ?? 0)}
					/>
					<Stat
						delay={2}
						label={copy.totalP50}
						value={
							<Milliseconds value={latency?.p50_ms ?? null} format={copy.ms} />
						}
						note={copy.totalNote(latency?.samples ?? 0)}
					/>
					<Stat
						delay={3}
						label={copy.totalP95}
						value={
							<Milliseconds value={latency?.p95_ms ?? null} format={copy.ms} />
						}
						note={copy.totalNote(latency?.samples ?? 0)}
					/>
				</div>
			</section>

			<section className="eval-section">
				<h2>{copy.m2Title}</h2>
				<div className="eval-grid">
					<Stat
						delay={0}
						label={copy.callsToClose}
						value={
							<Calls value={calls?.average ?? null} format={copy.callsValue} />
						}
						note={copy.callsNote(calls?.customers ?? 0)}
					/>
					{extra.map(([label, note], index) =>
						gap(copy, index + 1, label, note),
					)}
				</div>
			</section>
		</>
	);
}
