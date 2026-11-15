"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import { useI18n } from "@/lib/i18n/provider";
import { BrandMark, Icon, type IconName } from "@/lib/icons";
import { useWorkspace, type ViewKey } from "./workspace-provider";

export function useKbdLabel() {
	const [label, setLabel] = useState("Ctrl K");
	useEffect(() => {
		if (/Mac|iPhone|iPad/.test(navigator.userAgent)) setLabel("⌘ K");
	}, []);
	return label;
}

/** Nhãn hiển thị lấy từ ``t.workspace.nav[key]``. */
export const NAV: { key: ViewKey; icon: IconName }[] = [
	{ key: "workspace", icon: "workspace" },
	{ key: "customers", icon: "user" },
	{ key: "products", icon: "box" },
	{ key: "promotions", icon: "tag" },
	{ key: "policies", icon: "doc" },
];

export function Sidebar({
	collapsed,
	onToggle,
}: {
	collapsed: boolean;
	onToggle: () => void;
}) {
	const { t } = useI18n();
	const copy = t.workspace.sidebar;
	const { view, setView } = useWorkspace();
	const kbd = useKbdLabel();
	return (
		<aside className="sidebar">
			<button
				className="side-toggle"
				type="button"
				onClick={onToggle}
				aria-label={collapsed ? copy.expand : copy.collapse}
				aria-expanded={!collapsed}
			>
				<svg aria-hidden="true">
					<use href="#i-chevron" />
				</svg>
			</button>
			<Link
				href="/workspace"
				className="brand"
				aria-label={copy.home}
				title={copy.home}
			>
				<BrandMark />
				<div className="brand-text">
					Vectoriis<small>{copy.brandSub}</small>
				</div>
			</Link>
			<div className="side-main">
				<div className="nav-label">{copy.navLabel}</div>
				<nav className="nav" aria-label={copy.navLabel}>
					{NAV.map(({ key, icon }) => {
						const label = t.workspace.nav[key];
						return (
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
						);
					})}
				</nav>
			</div>
			<div className="tip-card">
				<strong>{copy.tipTitle}</strong>
				{copy.tipBefore} <kbd>{kbd}</kbd> {copy.tipAfter}
			</div>
			<div className="sidebar-bottom">
				<div className="userrow">
					<div className="avatar">
						<Icon name="user" />
					</div>
					<div className="user-details">
						<strong>{copy.userName}</strong>
						<small>{copy.userRole}</small>
					</div>
				</div>
				<p
					className="side-note"
					style={{
						color: "#9aa1dd",
						fontSize: 12,
						marginTop: 12,
						lineHeight: 1.5,
					}}
				>
					{copy.note}
				</p>
			</div>
		</aside>
	);
}
