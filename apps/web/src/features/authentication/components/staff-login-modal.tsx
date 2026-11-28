"use client";

import { useActionState, useEffect, useRef } from "react";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import { signIn } from "../actions";

/** Staff sign-in as a modal over the storefront; success redirects to `next` (the staff overview by default). */
export function StaffLoginModal({
	open,
	next,
	onClose,
}: {
	open: boolean;
	next: string;
	onClose: () => void;
}) {
	const { t } = useI18n();
	const copy = t.staffLogin;
	const [error, action, pending] = useActionState(signIn, null);
	const dialogRef = useRef<HTMLDialogElement>(null);

	useEffect(() => {
		const dialog = dialogRef.current;
		if (!dialog) return;
		if (open && !dialog.open) dialog.showModal();
		if (!open && dialog.open) dialog.close();
	}, [open]);

	return (
		<dialog
			ref={dialogRef}
			aria-labelledby="staff-login-title"
			onClose={onClose}
			onClick={(event) => {
				// A click on the backdrop lands on the dialog element itself.
				if (event.target === event.currentTarget) onClose();
			}}
			className="m-auto w-[min(420px,calc(100vw-32px))] rounded-card border border-edge bg-solid p-0 text-ink shadow-lift backdrop:bg-[rgba(10,14,50,0.42)]"
		>
			<form action={action} className="grid gap-4 p-7 max-[520px]:p-5">
				<input type="hidden" name="next" value={next} />
				<header className="flex items-start gap-3">
					<span className="grid size-11 flex-none place-items-center rounded-[14px] bg-[image:var(--grad)] text-white shadow-glow [&_.ico]:size-5">
						<Icon name="lock" />
					</span>
					<div className="min-w-0">
						<h2
							id="staff-login-title"
							className="m-0 font-display text-[22px] leading-tight font-semibold tracking-[-0.025em]"
						>
							{copy.title}
						</h2>
						<p className="m-0 mt-1 text-[13.5px] text-muted">{copy.subtitle}</p>
					</div>
					<button
						type="button"
						className="iconbtn ml-auto size-9 flex-none [&_.ico]:size-[18px]"
						aria-label={t.common.close}
						title={t.common.close}
						onClick={onClose}
					>
						<Icon name="close" />
					</button>
				</header>
				<div className="grid gap-1.5">
					<label
						htmlFor="staff-username"
						className="text-[12.5px] font-semibold"
					>
						{copy.username}
					</label>
					<input
						id="staff-username"
						name="username"
						type="text"
						autoComplete="username"
						autoCapitalize="none"
						spellCheck={false}
						required
						placeholder={copy.usernamePlaceholder}
						className="h-[46px] rounded-[14px] border border-line-strong bg-hov px-3.5 text-[15px] focus:border-cham-800 focus:bg-pop"
					/>
				</div>
				<div className="grid gap-1.5">
					<label
						htmlFor="staff-password"
						className="text-[12.5px] font-semibold"
					>
						{copy.password}
					</label>
					<input
						id="staff-password"
						name="password"
						type="password"
						autoComplete="current-password"
						required
						placeholder={copy.passwordPlaceholder}
						className="h-[46px] rounded-[14px] border border-line-strong bg-hov px-3.5 text-[15px] focus:border-cham-800 focus:bg-pop"
					/>
				</div>
				{error && (
					<p
						role="alert"
						className="m-0 min-h-5 text-[12.5px] font-medium text-red-ink"
					>
						{copy.errors[error]}
					</p>
				)}
				<button
					className="btn primary pt-3 h-12 w-full justify-center text-[15px]"
					type="submit"
					disabled={pending}
				>
					{pending ? copy.signingIn : copy.submit}
				</button>
				<p className="m-0 text-center text-xs text-muted">{copy.note}</p>
			</form>
		</dialog>
	);
}
