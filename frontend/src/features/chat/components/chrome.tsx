"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { Icon, ThemeIcons } from "@/lib/icons";
import { toggleTheme } from "@/lib/theme";
import { useKbdLabel } from "./sidebar";
import { useWorkspace } from "./workspace-provider";

const TITLES = {
	workspace: "Workspace",
	customers: "Customers",
	products: "Products",
	promotions: "Promotions",
	policies: "Store policies",
} as const;

export function Topbar({ onOpenPalette }: { onOpenPalette: () => void }) {
	const { view, openModal } = useWorkspace();
	const router = useRouter();
	const kbd = useKbdLabel();
	return (
		<header className="topbar">
			<div className="breadcrumb">
				SC2026 <strong>/ {TITLES[view]}</strong>
			</div>
			<button
				className="cmdk-trigger"
				type="button"
				aria-label="Search pages and customers"
				onClick={onOpenPalette}
			>
				<Icon name="search" />
				<span>Search or jump to…</span>
				<kbd>{kbd}</kbd>
			</button>
			<div className="top-actions">
				<span className="demo-pill">Live data · PII masked</span>
				<button
					className="iconbtn"
					id="themeToggle"
					type="button"
					aria-label="Switch theme"
					title="Switch theme"
					onClick={toggleTheme}
				>
					<ThemeIcons />
				</button>
				<button
					className="iconbtn"
					type="button"
					title="About this workspace"
					onClick={() =>
						openModal({
							title: "About this workspace",
							confirmText: "Got it",
							body: (
								<p style={{ lineHeight: 1.7 }}>
									Sessions, customers, products, promotions and policies come
									from the SC2026 backend. Phone numbers are masked. Agent-side
									actions such as replying or changing status are not connected
									yet and are shown disabled.
								</p>
							),
						})
					}
				>
					?
				</button>
				<button
					className="btn small"
					type="button"
					onClick={() => router.push("/")}
				>
					Log out
				</button>
				<div
					className="avatar"
					style={{
						width: 34,
						height: 34,
						fontSize: 12,
						background: "var(--cham-800)",
						color: "#fff",
					}}
				>
					<Icon name="user" />
				</div>
			</div>
		</header>
	);
}

export function Overlays() {
	const { toast, modal, closeModal } = useWorkspace();
	useEffect(() => {
		if (!modal) return;
		const onKey = (e: KeyboardEvent) => e.key === "Escape" && closeModal();
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, [modal, closeModal]);
	return (
		<>
			{modal && (
				<div
					className="modal-backdrop"
					onClick={(e) => {
						if (e.target === e.currentTarget) closeModal();
					}}
				>
					<div
						className="modal"
						role="dialog"
						aria-modal="true"
						aria-label={modal.title}
					>
						<div className="modal-head">
							<h2>{modal.title}</h2>
							<button
								className="iconbtn"
								type="button"
								aria-label="Close"
								onClick={closeModal}
							>
								×
							</button>
						</div>
						<div className="modal-body">{modal.body}</div>
						<div className="modal-foot">
							<button className="btn" type="button" onClick={closeModal}>
								Cancel
							</button>
							<button
								className="btn primary"
								type="button"
								onClick={closeModal}
							>
								{modal.confirmText ?? "Close"}
							</button>
						</div>
					</div>
				</div>
			)}
			{toast && (
				<div className="toast" role="status">
					{toast}
				</div>
			)}
		</>
	);
}
