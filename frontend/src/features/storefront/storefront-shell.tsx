"use client";

import {
	createContext,
	useCallback,
	useContext,
	useEffect,
	useState,
} from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { loadCustomerSession } from "@/features/portal/session";
import type {
	CustomerChannel,
	LoginCustomerChannel,
} from "@/features/portal/types";
import { LanguageToggle, useI18n } from "@/lib/i18n/provider";
import { BrandMark, Icon, ThemeIcons } from "@/lib/icons";
import { toggleTheme } from "@/lib/theme";
import { StaffLoginModal } from "@/features/staff/components/staff-login-modal";
import { CHANNEL_BADGE } from "./channel-badge";

/**
 * The chat window carries the chat stream, the markdown renderer and the catalog fetch, so it is
 * not part of the first load: its code is fetched when a visitor first touches the contact dock
 * (or opens the chat) and mounted the first time the chat opens.
 */
const loadChatDrawer = () =>
	import("./chat-drawer").then((module) => module.ChatDrawer);
const ChatDrawer = dynamic(loadChatDrawer, { ssr: false });

/** What a page asks the chat window to open with: a channel, a product, or a ready question. */
export type ChatRequest = {
	channel?: CustomerChannel;
	sku?: string;
	text?: string;
};
type Pending = ChatRequest & { nonce: number };

const ChatContext = createContext<(request?: ChatRequest) => void>(
	() => undefined,
);

/** Opens the storefront chat window from anywhere on a storefront page. */
export function useOpenChat() {
	return useContext(ChatContext);
}

const NAV = [
	{ href: "/", key: "home" },
	{ href: "/products", key: "products" },
	{ href: "/policies", key: "policies" },
] as const;

/**
 * Header, footer, contact dock and chat window shared by the public storefront pages.
 * `staffSignedIn` comes from the server layout: signed-in staff go straight to the workspace.
 */
export function StorefrontShell({
	children,
	staffSignedIn,
}: {
	children: React.ReactNode;
	staffSignedIn: boolean;
}) {
	const { t } = useI18n();
	const copy = t.storefront;
	const pathname = usePathname();
	const [open, setOpen] = useState(false);
	const [chatMounted, setChatMounted] = useState(false);
	const [request, setRequest] = useState<Pending | null>(null);
	const [unread, setUnread] = useState(0);
	const [hasSession, setHasSession] = useState(false);
	const [staffLogin, setStaffLogin] = useState<{ next: string } | null>(null);

	// Whether a chat is already running in this tab (the window itself is not mounted to tell us).
	useEffect(() => setHasSession(Boolean(loadCustomerSession())), []);

	// A staff page reached without a session lands here as /?signin=staff&next=…; open the sign-in.
	useEffect(() => {
		const url = new URL(window.location.href);
		if (url.searchParams.get("signin") !== "staff") return;
		const next = url.searchParams.get("next") ?? "";
		setStaffLogin({
			next: next.startsWith("/") && !next.startsWith("//") ? next : "/staff",
		});
		url.searchParams.delete("signin");
		url.searchParams.delete("next");
		// Keep Next's history state so back/forward still work; only the address changes.
		window.history.replaceState(window.history.state, "", url);
	}, []);

	const openChat = useCallback((next: ChatRequest = {}) => {
		setRequest({ ...next, nonce: Date.now() });
		setUnread(0);
		setChatMounted(true);
		// A freshly mounted window starts closed for one frame so it slides in.
		requestAnimationFrame(() => requestAnimationFrame(() => setOpen(true)));
	}, []);
	const minimize = useCallback(() => setOpen(false), []);
	const onReply = useCallback(() => {
		setOpen((isOpen) => {
			if (!isOpen) setUnread((n) => n + 1);
			return isOpen;
		});
	}, []);

	return (
		<ChatContext.Provider value={openChat}>
			<div className="flex min-h-dvh flex-col">
				<header className="sticky top-0 z-30 px-4 pt-3 sm:px-6">
					<div className="mx-auto flex max-w-[1200px] flex-wrap items-center gap-x-4 gap-y-1 rounded-[20px] border border-edge bg-solid py-2 pr-2 pl-3 shadow-glass md:grid md:grid-cols-[1fr_auto_1fr]">
						<Link
							href="/"
							className="flex items-center gap-2.5 justify-self-start rounded-[14px] text-ink no-underline"
						>
							<BrandMark />
							<strong className="font-display text-lg leading-none font-semibold tracking-[-0.015em]">
								Vectoriis
							</strong>
						</Link>
						<nav
							aria-label={copy.nav.aria}
							className="order-3 flex w-full justify-center gap-1 overflow-x-auto md:order-none md:w-auto md:gap-2"
						>
							{NAV.map((item) => {
								const active =
									item.href === "/"
										? pathname === "/"
										: pathname.startsWith(item.href);
								return (
									<Link
										key={item.href}
										href={item.href}
										aria-current={active ? "page" : undefined}
										className={`relative inline-flex h-10 flex-1 items-center justify-center px-4 text-sm whitespace-nowrap no-underline transition-colors after:absolute after:inset-x-4 after:bottom-0.5 after:h-[2.5px] after:rounded-full after:bg-[image:var(--grad)] after:transition-[opacity,scale] after:duration-200 md:flex-none ${
											active
												? "font-semibold text-ink after:opacity-100"
												: "font-medium text-muted after:scale-x-50 after:opacity-0 hover:text-ink hover:after:scale-x-100 hover:after:opacity-40"
										}`}
									>
										{copy.nav[item.key]}
									</Link>
								);
							})}
						</nav>
						<div className="ml-auto flex items-center gap-2 justify-self-end">
							<LanguageToggle />
							<button
								className="iconbtn size-10"
								id="themeToggle"
								type="button"
								aria-label={t.common.switchTheme}
								title={t.common.switchTheme}
								onClick={toggleTheme}
							>
								<ThemeIcons />
							</button>
							{staffSignedIn ? (
								<Link
									href="/staff"
									className="btn h-10 justify-center px-4 max-[520px]:w-10 max-[520px]:px-0"
									aria-label={copy.staffOpen}
									title={copy.staffOpen}
								>
									<Icon name="workspace" />
									<span className="max-[520px]:hidden">{copy.staff}</span>
								</Link>
							) : (
								<button
									type="button"
									className="btn h-10 justify-center px-4 max-[520px]:w-10 max-[520px]:px-0"
									aria-label={copy.staffAria}
									title={copy.staffAria}
									aria-haspopup="dialog"
									onClick={() => setStaffLogin({ next: "/staff" })}
								>
									<Icon name="lock" />
									<span className="max-[520px]:hidden">{copy.staff}</span>
								</button>
							)}
						</div>
					</div>
				</header>

				<main className="mx-auto w-full max-w-[1200px] flex-1 px-4 pb-8 sm:px-6">
					{children}
				</main>

				<footer className="mx-auto w-full max-w-[1200px] px-4 pb-8 sm:px-4">
					<div className="flex flex-wrap items-center gap-3 border-t border-line pt-5 text-[13px] text-muted">
						<span>© 2026 Vectoriis</span>
						<span className="ml-auto inline-flex flex-wrap items-center gap-2">
							<span className="rounded-full bg-dong-soft px-2.5 py-0.5 text-xs font-semibold text-dong-ink">
								{copy.footer.demo}
							</span>
							{copy.footer.note}
						</span>
					</div>
				</footer>
			</div>

			<ContactDock
				hidden={open}
				unread={unread}
				hasSession={hasSession}
				onOpen={openChat}
			/>
			<StaffLoginModal
				open={Boolean(staffLogin)}
				next={staffLogin?.next ?? "/staff"}
				onClose={() => setStaffLogin(null)}
			/>
			{chatMounted && (
				<ChatDrawer
					open={open}
					request={request}
					onMinimize={minimize}
					onReply={onReply}
					onSessionChange={setHasSession}
				/>
			)}
		</ChatContext.Provider>
	);
}

/** Round channel buttons bottom right; on phones they fold behind the main chat button. */
function ContactDock({
	hidden,
	unread,
	hasSession,
	onOpen,
}: {
	hidden: boolean;
	unread: number;
	hasSession: boolean;
	onOpen: (request?: ChatRequest) => void;
}) {
	const { t } = useI18n();
	const copy = t.storefront.dock;
	const [expanded, setExpanded] = useState(false);
	const [narrow, setNarrow] = useState(false);
	useEffect(() => {
		const query = window.matchMedia("(max-width: 520px)");
		const sync = () => setNarrow(query.matches);
		sync();
		query.addEventListener("change", sync);
		return () => query.removeEventListener("change", sync);
	}, []);
	const label = hasSession ? copy.reopen : copy.open;
	const mainLabel = unread ? `${label} · ${copy.unread(unread)}` : label;
	const showChannels = !narrow || expanded;

	return (
		<nav
			aria-label={copy.aria}
			className={`group/dock fixed right-5 bottom-5 z-40 flex flex-col items-end gap-2.5 transition-[opacity,translate] duration-200 ${
				hidden ? "pointer-events-none translate-y-2.5 opacity-0" : ""
			}`}
			inert={hidden}
			onPointerEnter={() => void loadChatDrawer()}
			onFocus={() => void loadChatDrawer()}
			onTouchStart={() => void loadChatDrawer()}
		>
			{showChannels && (
				<ul
					id="contact-dock"
					className="m-0 flex list-none flex-col items-end gap-2.5 p-0"
				>
					{DOCK_CHANNELS.map((channel) => (
						<li key={channel}>
							<button
								type="button"
								className="group flex items-center gap-2.5 border-0 bg-transparent p-0"
								onClick={() => {
									setExpanded(false);
									onOpen({ channel });
								}}
							>
								<span className="rounded-full border border-edge bg-solid px-3 py-1.5 text-[13px] font-semibold text-ink shadow-glass transition-[opacity,translate] duration-200 sm:translate-x-2 sm:opacity-0 sm:group-hover/dock:translate-x-0 sm:group-hover/dock:opacity-100 sm:group-focus-within/dock:translate-x-0 sm:group-focus-within/dock:opacity-100">
									{copy[channel]}
								</span>
								<span
									className={`grid size-12 place-items-center rounded-full font-display text-lg font-extrabold text-white shadow-lift transition-transform duration-200 group-hover:scale-105 [&_.ico]:size-5 ${CHANNEL_BADGE[channel].tone}`}
									aria-hidden="true"
								>
									{CHANNEL_BADGE[channel].mark}
								</span>
							</button>
						</li>
					))}
				</ul>
			)}
			<button
				type="button"
				className="relative grid size-14 place-items-center rounded-full border-0 bg-[image:var(--grad)] text-white shadow-glow [&_.ico]:size-6"
				aria-label={mainLabel}
				title={mainLabel}
				aria-expanded={narrow && !hasSession ? expanded : undefined}
				aria-controls={narrow && !hasSession ? "contact-dock" : undefined}
				onClick={() => {
					if (narrow && !hasSession && !expanded) setExpanded(true);
					else {
						setExpanded(false);
						onOpen();
					}
				}}
			>
				<Icon name="chat" />
				{unread > 0 && (
					<span className="absolute -top-0.5 -right-0.5 grid h-5 min-w-5 place-items-center rounded-full border-2 border-paper bg-sen px-1.5 text-[11px] font-bold text-white">
						{unread}
					</span>
				)}
			</button>
		</nav>
	);
}

const DOCK_CHANNELS: LoginCustomerChannel[] = ["Zalo", "Facebook", "Phone"];
