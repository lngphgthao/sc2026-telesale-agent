"use client";

import { useEffect, useRef, type ReactNode } from "react";
import { LanguageToggle, useI18n } from "@/lib/i18n/provider";
import { BRAND_TAGLINE, BrandMark, BrandWordmark, ThemeIcons } from "@/components/ui/icons";
import { toggleTheme } from "@/lib/theme";

// Ends at x=620 so the tail stays under the last card (its right edge is ~650 in viewBox units).
const THREAD_PATH =
	"M21 24 C 110 24, 120 142, 189 142 S 290 260, 350 260 S 520 320, 620 320";

function PortalArt() {
	const { t } = useI18n();
	const [first, second, third] = t.portal.threadCards;
	return (
		<div className="portal-art">
			<div className="portal-brand">
				<BrandMark />
				<div>
					<BrandWordmark />
					<small lang="en">{BRAND_TAGLINE}</small>
				</div>
			</div>
			<div className="portal-hero">
				<p className="portal-headline">
					{t.portal.headline}
				</p>
				<p className="portal-lede">{t.portal.lede}</p>
			</div>
			<div className="thread-scene" aria-hidden="true">
				<svg viewBox="0 0 700 360" aria-hidden="true">
					<defs>
						<linearGradient id="threadGrad" x1="0" y1="0" x2="1" y2="0">
							<stop offset="0" stopColor="#ff5fa2" />
							<stop offset=".5" stopColor="#8a5bff" />
							<stop offset="1" stopColor="#2db7ff" />
						</linearGradient>
						<mask
							id="threadMask"
							maskUnits="userSpaceOnUse"
							x="-20"
							y="-20"
							width="740"
							height="400"
						>
							<path className="thread-reveal" pathLength={1} d={THREAD_PATH} />
						</mask>
					</defs>
					<path
						className="thread-line"
						mask="url(#threadMask)"
						d={THREAD_PATH}
					/>
					<circle className="thread-node" cx="21" cy="24" r="9" />
					<circle className="thread-node" cx="189" cy="142" r="9" />
					<circle className="thread-node" cx="350" cy="260" r="9" />
				</svg>
				<div className="thread-card c1">
					<b>
						<i />
						{first.meta}
					</b>
					<span>{first.text}</span>
				</div>
				<div className="thread-card c2">
					<b>
						<i />
						{second.meta}
					</b>
					<span>{second.text}</span>
				</div>
				<div className="thread-card c3">
					<b>
						<i />
						{third.meta}
					</b>
					<span>{third.text}</span>
					<em>{t.portal.briefReady}</em>
				</div>
			</div>
		</div>
	);
}

function PortalShapes() {
	return (
		<div className="portal-shapes" aria-hidden="true">
			<div
				className="shape s-disc"
				style={{ "--d": 16 } as React.CSSProperties}
			>
				<i />
			</div>
			<div className="shape s-rib" style={{ "--d": 30 } as React.CSSProperties}>
				<i />
			</div>
			<div
				className="shape s-arch"
				style={{ "--d": 24 } as React.CSSProperties}
			>
				<i>
					<svg viewBox="0 0 220 154">
						<defs>
							<linearGradient id="archG" x1="0" y1="0" x2="1" y2="1">
								<stop offset="0" stopColor="#8fd0ff" />
								<stop offset=".55" stopColor="#3f7bff" />
								<stop offset="1" stopColor="#2447e8" />
							</linearGradient>
						</defs>
						<path
							d="M0 154V110C0 49 49 0 110 0s110 49 110 110v44h-62v-44c0-26-22-48-48-48s-48 22-48 48v44z"
							fill="url(#archG)"
						/>
						<path
							d="M14 112C14 56 56 14 110 14"
							fill="none"
							stroke="rgba(255,255,255,.7)"
							strokeWidth="5"
							strokeLinecap="round"
						/>
					</svg>
				</i>
			</div>
			<div
				className="shape s-sphere"
				style={{ "--d": 46 } as React.CSSProperties}
			>
				<i />
			</div>
			<div
				className="shape s-badge"
				style={{ "--d": 38 } as React.CSSProperties}
			>
				<i />
			</div>
		</div>
	);
}

export function PortalFrame({
	title,
	subtitle,
	children,
	footnote,
}: {
	title: string;
	subtitle: string;
	children: ReactNode;
	footnote?: ReactNode;
}) {
	const { t } = useI18n();
	const portalRef = useRef<HTMLElement>(null);
	useEffect(() => {
		const el = portalRef.current;
		if (!el || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
		const onMove = (e: PointerEvent) => {
			el.style.setProperty("--px", String((e.clientX / innerWidth - 0.5) * 2));
			el.style.setProperty("--py", String((e.clientY / innerHeight - 0.5) * 2));
		};
		el.addEventListener("pointermove", onMove);
		return () => el.removeEventListener("pointermove", onMove);
	}, []);
	return (
		<section
			className="account-portal"
			ref={portalRef}
			aria-label={t.portal.aria}
		>
			<PortalShapes />
			<div className="portal-card">
				<PortalArt />
				<div className="portal-panel">
					<LanguageToggle className="portal-lang" />
					<button
						className="iconbtn portal-theme"
						id="portalTheme"
						type="button"
						aria-label={t.common.switchTheme}
						title={t.common.switchTheme}
						onClick={toggleTheme}
					>
						<ThemeIcons />
					</button>
					<div className="login-step active">
						<div className="portal-intro">
							<h1>{title}</h1>
							<p className="sub">{subtitle}</p>
						</div>
						{children}
						{footnote}
					</div>
				</div>
			</div>
		</section>
	);
}
