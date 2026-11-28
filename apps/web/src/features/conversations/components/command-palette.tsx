"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { fetchJson, personName, prefetchUrls, VIEW_PREFETCH_URLS } from "@/lib/api/api-data";
import { useI18n } from "@/lib/i18n/provider";
import { Icon, type IconName } from "@/components/ui/icons";
import { toggleTheme } from "@/lib/theme";
import type { CustomerListItem, Page } from "@/types/api";
import { NAV } from "./sidebar";
import { useWorkspace, type ViewKey } from "./workspace-provider";

type Item = {
	group: string;
	icon: IconName;
	label: string;
	hint: string;
	run: () => void;
	prefetch?: () => void;
};

function useCustomerMatches(query: string) {
	const [items, setItems] = useState<CustomerListItem[]>([]);
	useEffect(() => {
		let active = true;
		const timer = window.setTimeout(() => {
			const q = query.trim();
			fetchJson<Page<CustomerListItem>>(
				`/api/customers?limit=6${q ? `&query=${encodeURIComponent(q)}` : ""}`,
			)
				.then((page) => active && setItems(page.data))
				.catch(() => active && setItems([]));
		}, 200);
		return () => {
			active = false;
			window.clearTimeout(timer);
		};
	}, [query]);
	return items;
}

export function CommandPalette({
	onClose,
	collapsed,
	onToggleSidebar,
}: {
	onClose: () => void;
	collapsed: boolean;
	onToggleSidebar: () => void;
}) {
	const w = useWorkspace();
	const { t, locale, setLocale } = useI18n();
	const copy = t.workspace.palette;
	const router = useRouter();
	const [query, setQuery] = useState("");
	const [selected, setSelected] = useState(0);
	const inputRef = useRef<HTMLInputElement>(null);
	const customers = useCustomerMatches(query);

	useEffect(() => {
		const previous = document.activeElement as HTMLElement | null;
		inputRef.current?.focus();
		return () => previous?.focus?.();
	}, []);

	const dark = typeof document !== "undefined" && document.documentElement.dataset.theme === "dark";
	const goTo = (key: ViewKey) => {
		prefetchUrls(VIEW_PREFETCH_URLS[key] ?? []);
		w.setView(key);
	};
	const all: Item[] = [
		...NAV.map(({ key, icon }) => ({
			group: copy.groupGoTo,
			icon,
			label: t.workspace.titles[key],
			hint: copy.hintPage,
			run: () => goTo(key),
			prefetch: () => prefetchUrls(VIEW_PREFETCH_URLS[key] ?? []),
		})),
		...customers.map((c) => ({
			group: copy.groupCustomers,
			icon: "user" as const,
			label: personName(c),
			hint: `${c.customer_id} · ${copy.sessions(c.session_count)}`,
			run: () => {
				w.setCustomerFilter(c.customer_id);
				w.setActiveSessionId(null);
				w.setContextTab("journey");
				w.setView("workspace");
			},
		})),
		{
			group: copy.groupActions,
			icon: "chevron",
			label: collapsed ? copy.expandSidebar : copy.collapseSidebar,
			hint: copy.hintLayout,
			run: onToggleSidebar,
		},
		{
			group: copy.groupActions,
			icon: dark ? "sun" : "moon",
			label: dark ? copy.lightTheme : copy.darkTheme,
			hint: copy.hintAppearance,
			run: toggleTheme,
		},
		{
			group: copy.groupActions,
			icon: "layers",
			label: copy.switchLanguage,
			hint: copy.hintLanguage,
			run: () => setLocale(locale === "vi" ? "en" : "vi"),
		},
		{ group: copy.groupActions, icon: "logout", label: copy.logout, hint: copy.hintAccount, run: () => router.push("/") },
	];
	// Customers are already filtered by the API; pages and actions filter locally.
	const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
	const items = all.filter(
		(it) =>
			it.group === copy.groupCustomers ||
			words.every((word) => `${it.label} ${it.hint} ${it.group}`.toLowerCase().includes(word)),
	);
	const current = Math.min(selected, Math.max(0, items.length - 1));

	const run = (index: number) => {
		const item = items[index];
		if (!item) return;
		onClose();
		item.run();
	};

	return (
		<div
			className="cmdk"
			onClick={(e) => {
				if (e.target === e.currentTarget) onClose();
			}}
		>
			<div className="cmdk-box" role="dialog" aria-modal="true" aria-label={copy.aria}>
				<div className="cmdk-input">
					<Icon name="search" />
					<input
						ref={inputRef}
						type="text"
						placeholder={copy.placeholder}
						autoComplete="off"
						role="combobox"
						aria-label={copy.placeholder}
						aria-autocomplete="list"
						aria-expanded="true"
						aria-controls="cmdkList"
						aria-activedescendant={items.length ? `cmdk-${current}` : undefined}
						value={query}
						onChange={(e) => {
							setQuery(e.target.value);
							setSelected(0);
						}}
						onKeyDown={(e) => {
							if (e.key === "ArrowDown") {
								e.preventDefault();
								setSelected(Math.min(items.length - 1, current + 1));
							} else if (e.key === "ArrowUp") {
								e.preventDefault();
								setSelected(Math.max(0, current - 1));
							} else if (e.key === "Enter") {
								e.preventDefault();
								run(current);
							} else if (e.key === "Escape") {
								onClose();
							}
						}}
					/>
					<kbd>Esc</kbd>
				</div>
				<ul className="cmdk-list" id="cmdkList" role="listbox">
					{!items.length && (
						<li className="cmdk-empty">{copy.empty}</li>
					)}
					{items.map((it, i) => (
						<FragmentWithGroup key={`${it.group}-${it.label}-${i}`} show={it.group !== items[i - 1]?.group} group={it.group}>
							<li
								className="cmdk-item"
								role="option"
								id={`cmdk-${i}`}
								aria-selected={i === current}
								onClick={() => run(i)}
								onPointerMove={() => {
									if (i !== current) setSelected(i);
									items[i]?.prefetch?.();
								}}
							>
								<span className="cmdk-ico">
									<Icon name={it.icon} />
								</span>
								<div>
									<strong>{it.label}</strong>
								</div>
								<em>{it.hint}</em>
							</li>
						</FragmentWithGroup>
					))}
				</ul>
				<div className="cmdk-foot">
					<span>
						<kbd>↑</kbd>
						<kbd>↓</kbd> {copy.move}
					</span>
					<span>
						<kbd>Enter</kbd> {copy.open}
					</span>
				</div>
			</div>
		</div>
	);
}

function FragmentWithGroup({ show, group, children }: { show: boolean; group: string; children: React.ReactNode }) {
	return (
		<>
			{show && (
				<li className="cmdk-group" role="presentation">
					{group}
				</li>
			)}
			{children}
		</>
	);
}
