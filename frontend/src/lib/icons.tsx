/** Sprite SVG. Render ``<IconSprite />`` một lần, rồi dùng ``<Icon name="…" />``. */
export type IconName =
	| "workspace"
	| "user"
	| "box"
	| "tag"
	| "doc"
	| "chart"
	| "spark"
	| "inbox"
	| "clock"
	| "handoff"
	| "check"
	| "alert"
	| "layers"
	| "loop"
	| "target"
	| "archive"
	| "arrow"
	| "phone"
	| "mic"
	| "search"
	| "chevron"
	| "moon"
	| "sun"
	| "plus"
	| "logout"
	| "info"
	| "thumbUp"
	| "thumbDown"
	| "chat"
	| "lock"
	| "close"
	| "minus"
	| "expand"
	| "send"
	| "thread"
	| "truck";

export function Icon({
	name,
	className = "ico",
}: {
	name: IconName;
	className?: string;
}) {
	return (
		<svg className={className} aria-hidden="true">
			<use href={`#i-${name}`} />
		</svg>
	);
}

/** Vectoriis mark. The icon's opaque pixels take the theme gradient; the leaf stays transparent. */
export function BrandMark() {
	return <div className="brand-mark" />;
}

/** Moon/sun pair; aurora.css shows the right one for the current theme via the button id. */
export function ThemeIcons() {
	return (
		<>
			<Icon name="moon" className="ico moon" />
			<Icon name="sun" className="ico sun" />
		</>
	);
}

export function IconSprite() {
	return (
		<svg
			width="0"
			height="0"
			style={{ position: "absolute" }}
			aria-hidden="true"
			focusable="false"
		>
			<defs>
				<symbol id="i-workspace" viewBox="0 0 24 24">
					<rect x="3" y="3" width="7" height="9" rx="2" />
					<rect x="14" y="3" width="7" height="5" rx="2" />
					<rect x="14" y="12" width="7" height="9" rx="2" />
					<rect x="3" y="16" width="7" height="5" rx="2" />
				</symbol>
				<symbol id="i-user" viewBox="0 0 24 24">
					<circle cx="12" cy="8" r="4" />
					<path d="M4 21c0-4.2 3.6-7 8-7s8 2.8 8 7" />
				</symbol>
				<symbol id="i-box" viewBox="0 0 24 24">
					<path d="M21 8 12 3 3 8v8l9 5 9-5V8Z" />
					<path d="m3 8 9 5 9-5M12 13v8" />
				</symbol>
				<symbol id="i-tag" viewBox="0 0 24 24">
					<path d="M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8Z" />
					<circle cx="7.6" cy="7.6" r="1.3" />
				</symbol>
				<symbol id="i-doc" viewBox="0 0 24 24">
					<path d="M6 3h8l5 5v13H6z" />
					<path d="M14 3v5h5M9 13h7M9 17h5" />
				</symbol>
				<symbol id="i-chart" viewBox="0 0 24 24">
					<path d="M5 20v-6M12 20V5M19 20v-10" />
				</symbol>
				<symbol id="i-spark" viewBox="0 0 24 24">
					<path d="M11 3l1.9 5.1L18 10l-5.100 1.900L11 17l-1.900-5.100L4 10l5.100-1.900z" />
					<path d="M19 15v5M16.500 17.500h5" />
				</symbol>
				<symbol id="i-inbox" viewBox="0 0 24 24">
					<path d="M3 13h5l1.500 3h5L16 13h5" />
					<path d="M5.500 5h13L21 13v6H3v-6z" />
				</symbol>
				<symbol id="i-clock" viewBox="0 0 24 24">
					<circle cx="12" cy="12" r="9" />
					<path d="M12 7v5l3 2" />
				</symbol>
				<symbol id="i-handoff" viewBox="0 0 24 24">
					<path d="M4 8h13M13 4l4 4-4 4M20 16H7M11 12l-4 4 4 4" />
				</symbol>
				<symbol id="i-check" viewBox="0 0 24 24">
					<path d="m5 12.500 4.500 4.500L19 7.500" />
				</symbol>
				<symbol id="i-alert" viewBox="0 0 24 24">
					<path d="M12 4 2.500 20h19z" />
					<path d="M12 10v4.500M12 17.500v.1" />
				</symbol>
				<symbol id="i-layers" viewBox="0 0 24 24">
					<path d="m12 3 9 5-9 5-9-5z" />
					<path d="m3 13 9 5 9-5" />
				</symbol>
				<symbol id="i-loop" viewBox="0 0 24 24">
					<path d="M20 11a8 8 0 0 0-14.500-4.500L4 8M4 4v4h4M4 13a8 8 0 0 0 14.500 4.500L20 16M20 20v-4h-4" />
				</symbol>
				<symbol id="i-target" viewBox="0 0 24 24">
					<circle cx="12" cy="12" r="9" />
					<circle cx="12" cy="12" r="4.500" />
					<circle cx="12" cy="12" r=".6" />
				</symbol>
				<symbol id="i-archive" viewBox="0 0 24 24">
					<rect x="3" y="4" width="18" height="5" rx="1.500" />
					<path d="M5 9v10h14V9M10 13h4" />
				</symbol>
				<symbol id="i-arrow" viewBox="0 0 24 24">
					<path d="M5 12h14M13 6l6 6-6 6" />
				</symbol>
				<symbol id="i-phone" viewBox="0 0 24 24">
					<path d="M5 4h4l2 5-2.500 1.500a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2Z" />
				</symbol>
				<symbol id="i-mic" viewBox="0 0 24 24">
					<rect x="9" y="2" width="6" height="12" rx="3" />
					<path d="M5 11a7 7 0 0 0 14 0M12 18v4M8 22h8" />
				</symbol>
				<symbol id="i-thumbUp" viewBox="0 0 24 24">
					<path d="M7 11v10H4a1 1 0 0 1-1-1v-8a1 1 0 0 1 1-1h3Zm0 0 4.2-7.2A2 2 0 0 1 13 2.8V7h5.4a2 2 0 0 1 1.95 2.45l-1.2 7A2 2 0 0 1 17.2 18H7" />
				</symbol>
				<symbol id="i-thumbDown" viewBox="0 0 24 24">
					<path d="M17 13V3h3a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1h-3Zm0 0-4.2 7.2A2 2 0 0 1 11 21.2V17H5.6a2 2 0 0 1-1.95-2.45l1.2-7A2 2 0 0 1 6.8 6H17" />
				</symbol>
				<symbol id="i-search" viewBox="0 0 24 24">
					<circle cx="11" cy="11" r="7" />
					<path d="m20 20-3.500-3.500" />
				</symbol>
				<symbol id="i-chevron" viewBox="0 0 24 24">
					<path d="m15 5-7 7 7 7" />
				</symbol>
				<symbol id="i-moon" viewBox="0 0 24 24">
					<path d="M20 14.500A8 8 0 0 1 9.500 4 8 8 0 1 0 20 14.500Z" />
				</symbol>
				<symbol id="i-sun" viewBox="0 0 24 24">
					<circle cx="12" cy="12" r="4" />
					<path d="M12 2v2M12 20v2M4.900 4.900l1.400 1.400M17.700 17.700l1.400 1.400M2 12h2M20 12h2M4.900 19.100l1.400-1.400M17.700 6.300l1.400-1.400" />
				</symbol>
				<symbol id="i-plus" viewBox="0 0 24 24">
					<path d="M12 5v14M5 12h14" />
				</symbol>
				<symbol id="i-logout" viewBox="0 0 24 24">
					<path d="M9 4H5v16h4M16 8l4 4-4 4M20 12H9" />
				</symbol>
				<symbol id="i-chat" viewBox="0 0 24 24">
					<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z" />
				</symbol>
				<symbol id="i-lock" viewBox="0 0 24 24">
					<rect x="5" y="11" width="14" height="10" rx="3" />
					<path d="M8 11V8a4 4 0 0 1 8 0v3" />
				</symbol>
				<symbol id="i-close" viewBox="0 0 24 24">
					<path d="M6 6l12 12M18 6 6 18" />
				</symbol>
				<symbol id="i-minus" viewBox="0 0 24 24">
					<path d="M6 12h12" />
				</symbol>
				<symbol id="i-expand" viewBox="0 0 24 24">
					<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7" />
				</symbol>
				<symbol id="i-send" viewBox="0 0 24 24">
					<path d="M4 12 20 4l-6 16-3-7-7-1z" />
				</symbol>
				<symbol id="i-thread" viewBox="0 0 24 24">
					<path d="M4 18c4 0 4-12 8-12s4 12 8 12" />
				</symbol>
				<symbol id="i-truck" viewBox="0 0 24 24">
					<path d="M3 6h11v10H3zM14 10h4l3 3v3h-7" />
					<circle cx="7" cy="18" r="2" />
					<circle cx="17" cy="18" r="2" />
				</symbol>
				<symbol id="i-info" viewBox="0 0 24 24">
					<circle cx="12" cy="12" r="9" />
					<path d="M12 11v5.5M12 7.6v.1" />
				</symbol>
			</defs>
		</svg>
	);
}
