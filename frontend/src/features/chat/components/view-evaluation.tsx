"use client";

import { DataStatus, LIST_MAX_AGE_MS, useApiResource } from "@/lib/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { SessionStats } from "@/types/api";

/** Bảng chỉ số. Ô chưa đo ghi "Chưa đo", không vẽ biểu đồ rỗng. */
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
	const blank = copy.unavailable;
	const ms = (value: number | null | undefined, note: string) => ({
		value: value == null ? blank : copy.ms(value),
		note,
	});
	const rows: { label: string; value: string; note: string }[] = [
		{ label: copy.rqr, value: blank, note: copy.rqrNote },
		{ label: copy.ccr, value: blank, note: copy.ccrNote },
		{ label: copy.tsr, value: blank, note: copy.tsrNote },
		{ label: copy.hr, value: blank, note: copy.hrNote },
		{ label: copy.hrPrice, value: blank, note: copy.hrPriceNote },
		{ label: copy.wer, value: blank, note: copy.werNote },
		{ label: copy.cer, value: blank, note: copy.cerNote },
		{ label: copy.entityPhone, value: blank, note: copy.entityPhoneNote },
		{ label: copy.entityMoney, value: blank, note: copy.entityMoneyNote },
		{
			label: copy.ttftP50,
			...ms(latency?.ttft_p50_ms, copy.ttftNote(latency?.ttft_samples ?? 0)),
		},
		{
			label: copy.ttftP95,
			...ms(latency?.ttft_p95_ms, copy.ttftNote(latency?.ttft_samples ?? 0)),
		},
		{
			label: copy.totalP50,
			...ms(latency?.p50_ms, copy.totalNote(latency?.samples ?? 0)),
		},
		{
			label: copy.totalP95,
			...ms(latency?.p95_ms, copy.totalNote(latency?.samples ?? 0)),
		},
		{
			label: copy.callsToClose,
			value: calls?.average == null ? blank : copy.callsValue(calls.average),
			note: copy.callsNote(calls?.customers ?? 0),
		},
		{ label: copy.toolAccuracy, value: blank, note: copy.toolNote },
		{ label: copy.recall3, value: blank, note: copy.recall3Note },
		{ label: copy.recall5, value: blank, note: copy.recall5Note },
		{ label: copy.cost, value: blank, note: copy.costNote },
		{ label: copy.agreement, value: blank, note: copy.agreementNote },
		{ label: copy.ttfaP95, value: blank, note: copy.ttfaNote },
		{ label: copy.brief, value: blank, note: copy.briefNote },
		{ label: copy.rqrDrop, value: blank, note: copy.rqrDropNote },
		{ label: copy.turns, value: blank, note: copy.turnsNote },
	];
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
			<section className="card overflow-x-auto">
				<table className="w-full text-left text-sm">
					<tbody>
						{rows.map((row) => (
							<tr key={row.label} className="border-t border-line">
								<th className="px-4 py-2 font-medium text-ink">{row.label}</th>
								<td className="px-4 py-2 whitespace-nowrap text-muted">
									{row.value}
								</td>
								<td className="px-4 py-2 text-faint">{row.note}</td>
							</tr>
						))}
					</tbody>
				</table>
				<p className="px-4 py-3 text-sm text-muted">{copy.baselineEmpty}</p>
			</section>
		</>
	);
}
