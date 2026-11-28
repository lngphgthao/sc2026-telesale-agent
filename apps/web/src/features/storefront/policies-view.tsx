"use client";

import { Fragment, useEffect, useState } from "react";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import { POLICY_DOCS, type PolicyClause } from "./policies-content";
import { useOpenChat } from "./storefront-shell";

/** `**text**` → <strong>. */
function Emphasis({ text }: { text: string }) {
	return text.split("**").map((part, index) =>
		index % 2 ? <strong key={index} className="font-semibold text-ink">{part}</strong> : <Fragment key={index}>{part}</Fragment>,
	);
}

function ClauseBody({ clause }: { clause: PolicyClause }) {
	if ("body" in clause) {
		return (
			<p className="m-0 mb-4 max-w-[70ch] leading-relaxed text-body md:ml-[70px]">
				<Emphasis text={clause.body} />
			</p>
		);
	}
	return (
		<div className="mb-4 md:ml-[70px]">
			<table className="w-full border-collapse text-[13.5px]">
				<thead>
					<tr>
						{clause.table.head.map((cell) => (
							<th key={cell} className="border-b border-line px-2.5 py-2 text-left text-[12.5px] font-semibold text-muted">
								{cell}
							</th>
						))}
					</tr>
				</thead>
				<tbody>
					{clause.table.rows.map(([area, days]) => (
						<tr key={area}>
							<td className="border-b border-line px-2.5 py-2 text-body">{area}</td>
							<td className="border-b border-line px-2.5 py-2 font-semibold whitespace-nowrap text-ink tabular-nums">{days}</td>
						</tr>
					))}
				</tbody>
			</table>
			{clause.note && <p className="m-0 mt-2 text-[12.5px] text-muted">{clause.note}</p>}
		</div>
	);
}

/** Customer-facing policies: a contents rail, then each document with key figures and its clauses. */
export function PoliciesView() {
	const { locale, t } = useI18n();
	const copy = t.storefront.policies;
	const docs = POLICY_DOCS[locale];
	const openChat = useOpenChat();
	const [active, setActive] = useState(docs[0].id);

	useEffect(() => {
		const observer = new IntersectionObserver(
			(entries) => {
				const visible = entries.find((entry) => entry.isIntersecting);
				if (visible) setActive(visible.target.id);
			},
			{ rootMargin: "-30% 0px -60% 0px" },
		);
		docs.forEach((doc) => {
			const el = document.getElementById(doc.id);
			if (el) observer.observe(el);
		});
		return () => observer.disconnect();
	}, [docs]);

	return (
		<>
			<div className="pt-9 pb-2">
				<h1 className="m-0 font-display text-[clamp(32px,4vw,44px)] leading-[1.05] font-semibold tracking-[-0.04em] text-ink">
					{copy.title}
				</h1>
				<p className="m-0 mt-2.5 max-w-[62ch] text-[15.5px] text-body">{copy.lede}</p>
			</div>

			<div className="grid items-start gap-6 pt-[18px] lg:grid-cols-[260px_1fr]">
				<nav
					aria-label={copy.tocAria}
					className="flex gap-1 overflow-x-auto rounded-card border border-edge bg-panel p-2.5 shadow-glass lg:sticky lg:top-24 lg:flex-col"
				>
					{docs.map((doc) => (
						<a
							key={doc.id}
							href={`#${doc.id}`}
							aria-current={active === doc.id ? "true" : undefined}
							className={`flex h-11 flex-none items-center gap-2.5 rounded-[14px] px-3 font-medium whitespace-nowrap no-underline transition-colors ${
								active === doc.id ? "bg-pop text-ink shadow-glass" : "text-muted hover:bg-hov hover:text-ink"
							}`}
						>
							<span className="grid size-7 flex-none place-items-center rounded-[9px] bg-cham-50 text-link [&_.ico]:size-[15px]">
								<Icon name={doc.icon} />
							</span>
							{doc.title}
						</a>
					))}
					<div className="mt-2 hidden rounded-[18px] bg-sunk p-3.5 text-[13px] text-body lg:block">
						<b className="mb-2 block text-ink">{copy.helpTitle}</b>
						{copy.helpBody}
						<button type="button" className="btn small mt-2.5 h-9 w-full justify-center" onClick={() => openChat()}>
							{copy.helpAction}
						</button>
					</div>
				</nav>

				<div className="grid gap-[18px]">
					{docs.map((doc) => (
						<article
							key={doc.id}
							id={doc.id}
							className="scroll-mt-24 rounded-card border border-edge bg-panel px-7 py-[26px] shadow-glass max-md:p-5"
						>
							<header className="mb-2.5 flex flex-wrap items-start gap-3.5">
								<div>
									<h2 className="m-0 font-display text-2xl leading-tight font-semibold tracking-[-0.025em] text-ink">
										{doc.title}
									</h2>
									<div className="mt-1 text-xs text-faint">{doc.version}</div>
								</div>
								<button
									type="button"
									className="btn small ml-auto h-9 justify-center max-md:ml-0"
									onClick={() => openChat({ text: doc.ask })}
								>
									<Icon name="chat" />
									{copy.askAbout}
								</button>
							</header>
							<dl className="my-4 grid grid-cols-3 gap-2.5 max-md:gap-1.5">
								{doc.highlights.map(([value, label]) => (
									<div key={label} className="rounded-[18px] border border-edge bg-hov p-3.5 max-md:p-2.5">
										<dt className="sr-only">{label}</dt>
										<dd className="m-0 font-display text-[26px] leading-none font-semibold tracking-[-0.03em] text-ink tabular-nums max-md:text-lg">
											{value}
										</dd>
										<dd className="m-0 mt-1.5 text-[12.5px] text-muted max-md:text-[11.5px]" aria-hidden="true">
											{label}
										</dd>
									</div>
								))}
							</dl>
							{doc.clauses.map((clause, index) => (
								<details key={clause.code} className="group border-t border-line" open={index < 2}>
									<summary className="flex min-h-[52px] cursor-pointer list-none items-center gap-3 text-[14.5px] font-semibold text-ink [&::-webkit-details-marker]:hidden">
										<code className="min-w-[58px] rounded-full bg-sunk px-2 py-1 text-center font-sans text-[11.5px] font-semibold text-muted">
											{clause.code}
										</code>
										{clause.title}
										<span className="ml-auto -rotate-90 text-muted transition-transform group-open:rotate-90 [&_.ico]:size-4">
											<Icon name="chevron" />
										</span>
									</summary>
									<ClauseBody clause={clause} />
								</details>
							))}
						</article>
					))}
				</div>
			</div>
		</>
	);
}
