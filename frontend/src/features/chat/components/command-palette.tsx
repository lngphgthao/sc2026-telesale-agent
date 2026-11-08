"use client";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { fetchJson } from "@/lib/api-data";
import { Icon, type IconName } from "@/lib/icons";
import { toggleTheme } from "@/lib/theme";
import type { CustomerListItem, Page } from "@/types/api";
import { NAV } from "./sidebar";
import { useWorkspace } from "./workspace-provider";

type Item = { group: string; icon: IconName; label: string; hint: string; run: () => void };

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
	const all: Item[] = [
		...NAV.map(({ key, label, icon }) => ({
			group: "Go to",
			icon,
			label: key === "policies" ? "Store policies" : label,
			hint: "Page",
			run: () => w.setView(key),
		})),
		...customers.map((c) => ({
			group: "Customers",
			icon: "user" as const,
			label: [c.honorific, c.name].filter(Boolean).join(" ") || c.customer_id,
			hint: `${c.customer_id} · ${c.session_count} sessions`,
			run: () => {
				w.setCustomerFilter(c.customer_id);
				w.setActiveSessionId(null);
				w.setContextTab("journey");
				w.setView("workspace");
			},
		})),
		{
			group: "Actions",
			icon: "chevron",
			label: `${collapsed ? "Expand" : "Collapse"} sidebar`,
			hint: "Layout",
			run: onToggleSidebar,
		},
		{
			group: "Actions",
			icon: dark ? "sun" : "moon",
			label: dark ? "Switch to light theme" : "Switch to dark theme",
			hint: "Appearance",
			run: toggleTheme,
		},
		{ group: "Actions", icon: "logout", label: "Log out", hint: "Account", run: () => router.push("/") },
	];
	// Customers are already filtered by the API; pages and actions filter locally.
	const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
	const items = all.filter(
		(it) =>
			it.group === "Customers" ||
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
			<div className="cmdk-box" role="dialog" aria-modal="true" aria-label="Command palette">
				<div className="cmdk-input">
					<Icon name="search" />
					<input
						ref={inputRef}
						type="text"
						placeholder="Search pages, customers, actions…"
						autoComplete="off"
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
						<li className="cmdk-empty">No matches. Try a customer name or a page.</li>
					)}
					{items.map((it, i) => (
						<FragmentWithGroup key={`${it.group}-${it.label}-${i}`} show={it.group !== items[i - 1]?.group} group={it.group}>
							<li
								className="cmdk-item"
								role="option"
								id={`cmdk-${i}`}
								aria-selected={i === current}
								onClick={() => run(i)}
								onPointerMove={() => i !== current && setSelected(i)}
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
						<kbd>↓</kbd> to move
					</span>
					<span>
						<kbd>Enter</kbd> to open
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
