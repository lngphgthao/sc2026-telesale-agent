"use client";

import Link from "next/link";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/lib/icons";
import { PortalFrame } from "./portal-frame";

export function AccountChooser() {
	const { t } = useI18n();
	const options = [
		{
			href: "/workspace",
			title: t.portal.staffTitle,
			body: t.portal.staffBody,
			action: t.portal.staffAction,
			icon: "workspace" as const,
			tone: "staff" as const,
		},
		{
			href: "/customer/guest",
			title: t.portal.guestTitle,
			body: t.portal.guestBody,
			action: t.portal.guestAction,
			icon: "spark" as const,
			tone: "guest" as const,
		},
		{
			href: "/customer/login",
			title: t.portal.customerTitle,
			body: t.portal.customerBody,
			action: t.portal.customerAction,
			icon: "user" as const,
			tone: "customer" as const,
		},
	];
	return (
		<PortalFrame
			title={t.portal.chooserTitle}
			subtitle={t.portal.chooserSubtitle}
			footnote={<p className="sub portal-foot">{t.portal.chooserFoot}</p>}
		>
			<div className="account-options">
				{options.map((option) => (
					<article
						key={option.href}
						className={`account-option ${option.tone}`}
						onPointerMove={(e) => {
							const r = e.currentTarget.getBoundingClientRect();
							e.currentTarget.style.setProperty("--mx", `${e.clientX - r.left}px`);
							e.currentTarget.style.setProperty("--my", `${e.clientY - r.top}px`);
						}}
					>
						<div className="account-icon">
							<Icon name={option.icon} />
						</div>
						<h2>{option.title}</h2>
						<p>{option.body}</p>
						<Link
							href={option.href}
							className={option.tone === "staff" ? "btn primary" : "btn"}
						>
							{option.action}
							<Icon name="arrow" />
						</Link>
					</article>
				))}
			</div>
		</PortalFrame>
	);
}
