"use client";
import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { LanguageToggle, useI18n } from "@/lib/i18n/provider";
import { Icon, ThemeIcons } from "@/lib/icons";
import { toggleTheme } from "@/lib/theme";
import { useKbdLabel } from "./sidebar";
import { useWorkspace } from "./workspace-provider";

export function Topbar({ onOpenPalette }: { onOpenPalette: () => void }) {
	const { t } = useI18n();
	const copy = t.workspace.topbar;
	const { view, openModal } = useWorkspace();
	const router = useRouter();
	const kbd = useKbdLabel();
	return (
		<header className="topbar">
			<div className="breadcrumb">
				Vectoriis <strong>/ {t.workspace.titles[view]}</strong>
			</div>
			<button
				className="cmdk-trigger"
				type="button"
				aria-label={copy.searchAria}
				onClick={onOpenPalette}
			>
				<Icon name="search" />
				<span>{copy.searchHint}</span>
				<kbd>{kbd}</kbd>
			</button>
			<div className="top-actions">
				<span className="demo-pill">{copy.pill}</span>
				<LanguageToggle />
				<button
					className="iconbtn"
					id="themeToggle"
					type="button"
					aria-label={t.common.switchTheme}
					title={t.common.switchTheme}
					onClick={toggleTheme}
				>
					<ThemeIcons />
				</button>
				<button
					className="btn small"
					type="button"
					onClick={() => router.push("/")}
				>
					{copy.logout}
				</button>
			</div>
		</header>
	);
}

export function Overlays() {
	const { t } = useI18n();
	const { toast, dismissToast, modal, closeModal } = useWorkspace();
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
						className={modal.wide ? "modal wide" : "modal"}
						role="dialog"
						aria-modal="true"
						aria-label={modal.title}
					>
						<div className="modal-head">
							<h2>{modal.title}</h2>
							<button
								className="iconbtn"
								type="button"
								aria-label={t.common.close}
								onClick={closeModal}
							>
								×
							</button>
						</div>
						<div className="modal-body">{modal.body}</div>
						<div className="modal-foot">
							{modal.onConfirm ? (
								<>
									<button className="btn" type="button" onClick={closeModal}>
										{t.common.cancel}
									</button>
									<button
										className={modal.danger ? "btn danger" : "btn primary"}
										type="button"
										onClick={() => {
											closeModal();
											modal.onConfirm?.();
										}}
									>
										{modal.confirmText ?? t.common.close}
									</button>
								</>
							) : (
								<button
									className="btn primary"
									type="button"
									onClick={closeModal}
								>
									{modal.confirmText ?? t.common.close}
								</button>
							)}
						</div>
					</div>
				</div>
			)}
			{toast && (
				<div
					className={toast.error ? "toast is-error" : "toast"}
					role={toast.error ? "alert" : "status"}
				>
					<span>{toast.message}</span>
					<button
						type="button"
						className="toast-close"
						aria-label={t.common.close}
						onClick={dismissToast}
					>
						×
					</button>
				</div>
			)}
		</>
	);
}
