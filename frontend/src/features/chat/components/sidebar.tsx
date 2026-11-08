"use client";
import { useEffect, useState } from "react";
import { BrandMark, Icon, type IconName } from "@/lib/icons";
import { useWorkspace, type ViewKey } from "./workspace-provider";

export function useKbdLabel() {
	const [label, setLabel] = useState("Ctrl K");
	useEffect(() => {
		if (/Mac|iPhone|iPad/.test(navigator.userAgent)) setLabel("⌘ K");
	}, []);
	return label;
}

export const NAV: { key: ViewKey; label: string; icon: IconName }[] = [
	{ key: "workspace", label: "Workspace", icon: "workspace" },
	{ key: "customers", label: "Customers", icon: "user" },
	{ key: "products", label: "Products", icon: "box" },
	{ key: "promotions", label: "Promotions", icon: "tag" },
	{ key: "policies", label: "Policies", icon: "doc" },
];

export function Sidebar({
	collapsed,
	onToggle,
}: {
	collapsed: boolean;
	onToggle: () => void;
}) {
	const { view, setView } = useWorkspace();
	const kbd = useKbdLabel();
	return (
		<aside className="sidebar">
			<button
				className="side-toggle"
				type="button"
				onClick={onToggle}
				aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
				aria-expanded={!collapsed}
			>
				<svg aria-hidden="true">
					<use href="#i-chevron" />
				</svg>
			</button>
			<div className="brand">
				<BrandMark />
				<div className="brand-text">
					SC2026<small>Agent workspace</small>
				</div>
			</div>
			<div>
				<div className="nav-label">Workspace</div>
				<nav className="nav" aria-label="Workspace">
					{NAV.map(({ key, label, icon }) => (
						<button
							key={key}
							type="button"
							className={view === key ? "active" : undefined}
							aria-current={view === key ? "page" : undefined}
							data-tip={label}
							onClick={() => setView(key)}
						>
							<Icon name={icon} />
							<span className="nav-text">{label}</span>
						</button>
					))}
				</nav>
			</div>
			<div className="tip-card">
				<strong>Jump anywhere</strong>Press <kbd>{kbd}</kbd> to search pages
				and customers.
			</div>
			<div className="sidebar-bottom">
				<div className="userrow">
					<div className="avatar">
						<Icon name="user" />
					</div>
					<div className="user-details">
						<strong>Support agent</strong>
						<small>Customer service</small>
					</div>
				</div>
				<p
					className="side-note"
					style={{ color: "#9aa1dd", fontSize: 12, marginTop: 12, lineHeight: 1.5 }}
				>
					Live backend data · phone numbers masked
				</p>
			</div>
		</aside>
	);
}
