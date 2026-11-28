"use client";

import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { ProductImage } from "@/features/catalog/product-image";
import { MessageMarkdown } from "@/features/conversations/components/message-markdown";
import { useCatalog } from "@/features/conversations/customer/components/advice-panel";
import { advisedByReply } from "@/features/conversations/customer/components/advised-match";
import { ConversationPane } from "@/features/conversations/customer/components/conversation-pane";
import { formatTurnTime, type CustomerTurn } from "@/features/conversations/customer/types";
import { AdvisedProducts } from "@/features/conversations/customer/components/advised-products";
import {
	chatChannel,
	chatIdentity,
	chatMetadata,
	chatScope,
} from "@/features/authentication/portal/channels";
import {
	checkKnownCustomer,
	clearCustomerSession,
	ensureGuestSession,
	loadCustomerSession,
	saveCustomerSession,
	validateCustomerLogin,
} from "@/features/authentication/portal/session";
import type {
	CustomerChannel,
	CustomerSession,
	LoginCustomerChannel,
} from "@/features/authentication/portal/types";
import { useChatStream } from "@/features/conversations/hooks/use-chat-stream";
import { fmtVND } from "@/lib/api/api-data";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import type { Product } from "@/types/api";
import { ChannelMark } from "./channel-badge";
import type { ChatRequest } from "./storefront-shell";

/** Tailwind class bundles shared by several parts of the chat window. */
const DRAWER =
	"bg-solid shadow-[0_40px_90px_-30px_rgba(40,50,150,0.55),inset_0_1px_0_var(--hi)] dark:shadow-[0_40px_90px_-30px_rgba(0,0,0,0.85),inset_0_1px_0_var(--hi)]";
const HEAD_BTN =
	"inline-grid size-9 flex-none place-items-center rounded-[11px] border-0 bg-transparent text-muted hover:bg-hov hover:text-ink [&_.ico]:size-[18px]";
const CHAT_BODY =
	"bg-[radial-gradient(var(--line)_1px,transparent_1px)] bg-[size:18px_18px]";
const DIVIDER =
	"flex items-center gap-2.5 text-xs text-faint before:h-px before:flex-1 before:bg-line before:content-[''] after:h-px after:flex-1 after:bg-line after:content-['']";
const BUBBLE =
	"animate-sf-rise px-[13px] py-2.5 text-[13.5px] leading-[1.55] [overflow-wrap:anywhere]";
const BUBBLE_ME = `${BUBBLE} rounded-[18px_18px_5px_18px] bg-[image:var(--grad)] text-white shadow-glow`;
const BUBBLE_BOT = `${BUBBLE} rounded-[18px_18px_18px_5px] border border-edge bg-pop text-ink shadow-[var(--sh-1)] [&_p]:m-0 [&_p+p]:mt-1.5`;
const TYPING =
	"inline-flex gap-1 rounded-[18px_18px_18px_5px] border border-edge bg-pop px-3.5 py-3 [&>i]:size-1.5 [&>i]:rounded-full [&>i]:bg-muted [&>i]:animate-sf-dot [&>i:nth-child(2)]:[animation-delay:.15s] [&>i:nth-child(3)]:[animation-delay:.3s]";
const MEMORY =
	"animate-sf-rise-slow border-[1.5px] border-transparent [background:linear-gradient(var(--pop),var(--pop))_padding-box,var(--grad-pop)_border-box]";

const INTRO_CHANNELS: CustomerChannel[] = [
	"Guest",
	"Zalo",
	"Facebook",
	"Phone",
];

type Props = {
	open: boolean;
	request: (ChatRequest & { nonce: number }) | null;
	onMinimize: () => void;
	onReply: () => void;
};

/**
 * The storefront chat window: a right-hand panel (full screen on phones) that opens over any
 * storefront page. First a one-field step picks the channel, then the real assistant chat runs
 * in place. The session is the same one /customer uses, so "full page" carries straight on.
 */
export function ChatDrawer({ open, request, onMinimize, onReply }: Props) {
	const { t } = useI18n();
	const copy = t.storefront.chat;
	const catalog = useCatalog();
	// An explicit channel opens the entry form even when this tab already has a saved session.
	const [session, setSession] = useState<CustomerSession | null>(() =>
		request?.channel ? null : loadCustomerSession(),
	);
	const [sku, setSku] = useState<string | null>(null);
	const [draft, setDraft] = useState("");
	const [channel, setChannel] = useState<CustomerChannel>(
		request?.channel ?? "Guest",
	);
	const panelRef = useRef<HTMLElement>(null);

	// A new request from the page: show entry for its channel, attach its product,
	// or put its question in the composer.
	useEffect(() => {
		if (!request) return;
		if (request.channel) {
			setChannel(request.channel);
			setSession(null);
		}
		if (request.sku) setSku(request.sku);
		if (request.text) setDraft(request.text);
		else if (request.sku && session) {
			const product = catalog.find((item) => item.sku === request.sku);
			if (product) setDraft(copy.askAboutProduct(product.name));
		}
		// Only a new request (nonce) should apply; catalog and copy changes must not refill the draft.
		// eslint-disable-next-line react-hooks/exhaustive-deps
	}, [request?.nonce]);

	useEffect(() => {
		if (!open) return;
		const timer = window.setTimeout(() => {
			panelRef.current?.querySelector<HTMLElement>("input, textarea")?.focus();
		}, 320);
		const onKey = (event: KeyboardEvent) => {
			if (event.key === "Escape") onMinimize();
		};
		window.addEventListener("keydown", onKey);
		return () => {
			window.clearTimeout(timer);
			window.removeEventListener("keydown", onKey);
		};
	}, [open, onMinimize, session]);

	const product = sku
		? (catalog.find((item) => item.sku === sku) ?? null)
		: null;
	const start = (next: CustomerSession) => {
		saveCustomerSession(next);
		setSession(next);
		if (product && !draft) setDraft(copy.askAboutProduct(product.name));
	};
	const reset = () => {
		clearCustomerSession();
		setSession(null);
		setSku(null);
		setDraft("");
	};

	return (
		<aside
			ref={panelRef}
			className={`${DRAWER} fixed inset-0 z-50 flex flex-col overflow-hidden transition-transform duration-[450ms] ease-out-expo sm:inset-auto sm:top-[18px] sm:right-[18px] sm:bottom-[18px] sm:w-[420px] sm:rounded-[28px] sm:border sm:border-edge ${
				open ? "translate-x-0" : "translate-x-[calc(100%+40px)]"
			}`}
			role="dialog"
			aria-modal="false"
			aria-labelledby="storefront-chat-title"
			inert={!open}
		>
			<header className="flex items-center gap-2.5 border-b border-line py-3 pr-3 pl-4">
				<span
					className="relative grid size-[38px] flex-none place-items-center rounded-full bg-[image:var(--grad-pop)] font-display text-[15px] font-bold text-white"
					aria-hidden="true"
				>
					V
					<span className="absolute -right-px -bottom-px size-[11px] rounded-full border-2 border-pop bg-ngoc" />
				</span>
				<div className="min-w-0">
					<b
						id="storefront-chat-title"
						className="block font-display text-[15px] leading-tight font-semibold text-ink"
					>
						{copy.title}
					</b>
					<small className="flex items-center gap-1.5 truncate text-xs text-muted">
						{session ? (
							<>
								<ChannelMark
									channel={session.channel}
									className="size-4 text-[9px]"
								/>
								{t.channels[session.channel].label}
								{session.channel === "Guest"
									? ` · ${copy.guest}`
									: ` · ${session.identity}`}
							</>
						) : null}
					</small>
				</div>
				<div className="ml-auto flex gap-1">
					{session && (
						<Link
							href="/chat"
							className={HEAD_BTN}
							aria-label={copy.expand}
							title={copy.expand}
						>
							<Icon name="expand" />
						</Link>
					)}
					<button
						type="button"
						className={HEAD_BTN}
						aria-label={copy.minimize}
						title={copy.minimize}
						onClick={onMinimize}
					>
						<Icon name="minus" />
					</button>
				</div>
			</header>

			{session ? (
				<ChatStage
					key={chatScope(session)}
					session={session}
					open={open}
					product={product}
					catalog={catalog}
					draft={draft}
					setDraft={setDraft}
					onReply={onReply}
					onEnded={reset}
				/>
			) : (
				<IntroStage
					key={request?.nonce}
					channel={channel}
					setChannel={setChannel}
					product={product}
					onDetach={() => setSku(null)}
					onStart={start}
				/>
			)}
		</aside>
	);
}

function AttachedProduct({
	product,
	onDetach,
}: {
	product: Product;
	onDetach?: () => void;
}) {
	const { t } = useI18n();
	const copy = t.storefront;
	const low = product.in_stock && product.stock <= 5;
	return (
		<div className="flex items-center gap-2.5 rounded-[16px] border border-line bg-hov p-2">
			<ProductImage
				product={product}
				className="size-[52px] flex-none rounded-[12px] text-xl"
			/>
			<div className="min-w-0 flex-1">
				<b className="block truncate text-[13px] font-semibold text-ink">
					{product.name}
				</b>
				<small className="text-xs text-muted">
					{product.list_price_vnd != null
						? fmtVND(product.list_price_vnd)
						: copy.products.priceOnRequest}
					{" · "}
					<span
						className={
							!product.in_stock
								? "text-red-ink"
								: low
									? "text-dong-ink"
									: "text-ngoc-ink"
						}
					>
						{!product.in_stock
							? copy.products.outOfStock
							: low
								? copy.products.lowStock
								: copy.products.inStock}
					</span>
				</small>
			</div>
			{onDetach && (
				<button
					type="button"
					className={HEAD_BTN}
					aria-label={copy.chat.detach}
					title={copy.chat.detach}
					onClick={onDetach}
				>
					<Icon name="close" />
				</button>
			)}
		</div>
	);
}

function IntroStage({
	channel,
	setChannel,
	product,
	onDetach,
	onStart,
}: {
	channel: CustomerChannel;
	setChannel: (channel: CustomerChannel) => void;
	product: Product | null;
	onDetach: () => void;
	onStart: (session: CustomerSession) => void;
}) {
	const { t } = useI18n();
	const copy = t.storefront.chat;
	const [name, setName] = useState("");
	const [identity, setIdentity] = useState("");
	const [error, setError] = useState("");
	const [checking, setChecking] = useState(false);
	const nameRef = useRef<HTMLInputElement>(null);
	const identityRef = useRef<HTMLInputElement>(null);
	const requestId = useRef(0);
	useEffect(() => () => { requestId.current += 1; }, []);
	const field = channel === "Guest" ? null : t.channels[channel];

	const startGuest = () => onStart(ensureGuestSession(t.channels.Guest.label));
	const submit = async (event?: React.FormEvent) => {
		event?.preventDefault();
		if (checking) return;
		if (channel === "Guest" || !field) return startGuest();
		const value = identity.trim();
		const loginChannel = channel as LoginCustomerChannel;
		const problem = validateCustomerLogin({
			channel: loginChannel,
			name,
			identity: value,
		});
		if (problem) {
			setError(t.login.errors[problem]);
			if (!name.trim()) nameRef.current?.focus();
			else identityRef.current?.focus();
			return;
		}
		const currentRequest = ++requestId.current;
		setError("");
		setChecking(true);
		const outcome = await checkKnownCustomer(loginChannel, value);
		if (currentRequest !== requestId.current) return;
		setChecking(false);
		if (outcome !== "found") {
			setError(t.login.errors[outcome]);
			identityRef.current?.focus();
			return;
		}
		onStart({ name: name.trim(), channel, identity: value });
	};

	return (
		<>
			<div
				className={`${CHAT_BODY} flex flex-1 flex-col gap-3.5 overflow-y-auto px-4 py-[18px]`}
			>
				<div>
					<h3 className="m-0 font-display text-[22px] leading-tight font-semibold tracking-[-0.025em] text-ink">
						{copy.introTitle}
					</h3>
					<p className="m-0 mt-1 text-[13.5px] text-muted">{copy.introSub}</p>
				</div>
				<div
					className="grid grid-cols-4 gap-1.5 rounded-[16px] bg-sunk p-1"
					role="group"
					aria-label={copy.channelsAria}
				>
					{INTRO_CHANNELS.map((item) => (
						<button
							key={item}
							type="button"
							aria-pressed={channel === item}
							disabled={checking}
							onClick={() => {
								setChannel(item);
								setIdentity("");
								setError("");
							}}
							className={`flex h-[60px] flex-col items-center justify-center gap-1 rounded-[12px] border-0 text-xs font-semibold transition-colors ${
								channel === item
									? "bg-pop text-ink shadow-glass"
									: "bg-transparent text-muted hover:text-ink"
							}`}
						>
							<ChannelMark channel={item} className="size-5 text-[11px]" />
							{item === "Guest" ? copy.web : t.channels[item].label}
						</button>
					))}
				</div>
				{product && <AttachedProduct product={product} onDetach={onDetach} />}
				{field ? (
					<form className="grid gap-1.5" onSubmit={submit} noValidate>
						<label htmlFor="storefront-name" className="text-[12.5px] font-semibold text-ink">{t.login.name}</label>
						<input
							ref={nameRef}
							id="storefront-name"
							type="text"
							autoComplete="name"
							required
							disabled={checking}
							className="mb-2 h-[46px] w-full rounded-[14px] border border-line-strong bg-hov px-3.5 text-[15px] text-ink focus:border-cham-800 focus:bg-pop"
							placeholder={t.login.namePlaceholder}
							value={name}
							aria-describedby="storefront-identity-error"
							aria-invalid={Boolean(error) && !name.trim()}
							onChange={(event) => { setName(event.target.value); if (error) setError(""); }}
						/>
						<label
							htmlFor="storefront-identity"
							className="text-[12.5px] font-semibold text-ink"
						>
							{field.identityLabel}
						</label>
						<input
							ref={identityRef}
							required
							disabled={checking}
							id="storefront-identity"
							className="h-[46px] w-full rounded-[14px] border border-line-strong bg-hov px-3.5 text-[15px] text-ink focus:border-cham-800 focus:bg-pop"
							type={channel === "Phone" ? "tel" : "text"}
							inputMode={channel === "Phone" ? "tel" : "text"}
							autoComplete={channel === "Phone" ? "tel" : "off"}
							spellCheck={false}
							autoCapitalize="off"
							placeholder={field.identityPlaceholder}
							value={identity}
							aria-invalid={Boolean(error)}
							aria-describedby="storefront-identity-error"
							onChange={(event) => {
								setIdentity(event.target.value);
								if (error) setError("");
							}}
						/>
						<small
							id="storefront-identity-error"
							className="text-[12.5px] font-medium text-red-ink"
							role="alert"
						>
							{error}
						</small>
					</form>
				) : (
					<p className="m-0 text-[13.5px] text-muted">{copy.webNote}</p>
				)}
				<div className="flex items-start gap-2 rounded-[14px] bg-dong-soft px-3 py-2.5 text-[12.5px] leading-snug text-dong-ink [&_.ico]:mt-px [&_.ico]:size-4 [&_.ico]:flex-none">
					<Icon name="info" />
					<span>{copy.demoNote}</span>
				</div>
			</div>
			<div className="grid gap-2.5 border-t border-line p-3">
				<button
					type="button"
					className="btn primary h-12 w-full justify-center text-[15px]"
					disabled={checking}
					onClick={() => void submit()}
				>
					{checking ? t.login.checking : field ? copy.startVia(field.label) : copy.start}
				</button>
				{field && (
					<>
						<div className={DIVIDER}>{copy.or}</div>
						<button
							type="button"
							className="btn h-12 w-full justify-center text-[15px]"
							onClick={startGuest}
							disabled={checking}
						>
							{copy.startGuest}
						</button>
					</>
				)}
			</div>
		</>
	);
}

function PhoneConversation({ chat, session, open, advised, history }: {
	chat: ReturnType<typeof useChatStream>;
	session: CustomerSession;
	open: boolean;
	advised: string[];
	history: ReactNode;
}) {
	const { t } = useI18n();
	const [error, setError] = useState("");
	const ended = chat.sessionStatus === "ended";
	const failed = chat.sessionInitialized && Boolean(chat.startError);
	const busy = chat.loading || chat.transcribing || !chat.sessionInitialized || chat.sessionStatus === "ending";
	const ready = open && chat.sessionInitialized && chat.sessionStatus === "active" && !busy;
	const turns: CustomerTurn[] = chat.messages.map((message) => ({
		id: message.id,
		from: message.role === "user" ? "customer" : "assistant",
		text: message.text,
		time: formatTurnTime(new Date(message.timestamp ?? Date.now())),
		pending: message.role === "assistant" && !message.text && chat.loading,
		isError: message.isError,
		audioUrl: message.audioUrl,
		asr: message.role === "user" && Boolean(message.asr || message.audioUrl),
	}));
	return (
		<div className="flex min-h-0 flex-1 flex-col overflow-hidden [--platform:#08875f] [--platform-soft:var(--ngoc-soft)] [--platform-ink:#fff] [&_.customer-chat]:min-h-0 [&_.customer-chat]:flex-1 [&_.customer-chat]:rounded-none [&_.chat-brand]:hidden [&_.customer-messages]:min-h-0 [&_.customer-messages]:overflow-y-auto [&_.call-hero]:shrink-0 [&_.call-hero]:p-3 [&_.call-avatar]:hidden [&_.wave]:hidden [&_.mic-btn]:min-h-10 [&_.mic-btn]:px-3 [&_.mic-btn]:py-2 [&_.mic-btn-icon]:size-5 [&_.upload-button]:min-h-10 [&_.upload-button]:p-2">
			{(error || chat.startError || chat.endError) && <p role="alert" className="m-0 p-3 text-sm text-red-ink">{error || chat.startError || chat.endError}</p>}
			{history && <details className="max-h-[35dvh] shrink-0 overflow-y-auto border-b border-line p-3"><summary className="cursor-pointer text-sm font-semibold text-ink">{t.storefront.chat.memoryTitle}</summary>{history}</details>}
			<ConversationPane
				channel="Phone"
				customerName={chat.customer?.name || session.name}
				turns={turns}
				active={open}
				ended={ended}
				busy={busy || !open}
				connecting={!chat.sessionInitialized && !failed}
				failed={failed}
				transcribing={chat.transcribing}
				onSend={() => {}}
				onStreamFinal={(text) => { if (ready) void chat.sendMessage(text, undefined, "asr_transcript"); }}
				onUpload={(file) => {
					if (!ready) return;
					if (!file.type.startsWith("audio/") && !/\.(wav|mp3|m4a|ogg|webm)$/i.test(file.name)) {
						setError(t.customer.chooseAudio);
						return;
					}
					setError("");
					void chat.transcribeAndSend(file, file.name);
				}}
				onEnd={chat.endSession}
				onRestart={() => { setError(""); chat.startNewSession(); }}
				onNotify={setError}
				advised={advised}
			/>
		</div>
	);
}

function ChatStage({
	session,
	open,
	product,
	catalog,
	draft,
	setDraft,
	onReply,
	onEnded,
}: {
	session: CustomerSession;
	open: boolean;
	product: Product | null;
	catalog: Product[];
	draft: string;
	setDraft: (value: string) => void;
	onReply: () => void;
	onEnded: () => void;
}) {
	const { t } = useI18n();
	const copy = t.storefront.chat;
	const connection = useMemo(
		() => ({
			scope: chatScope(session),
			channel: chatChannel(session.channel),
			identity: chatIdentity(session),
			metadata: chatMetadata(session),
		}),
		[session],
	);
	const chat = useChatStream(connection);
	const [confirming, setConfirming] = useState(false);
	const listRef = useRef<HTMLDivElement>(null);
	const brief = chat.callBrief;
	const remembered =
		brief && (brief.is_returning || brief.has_history)
			? brief.recent_sessions.slice(0, 3)
			: [];
	const advised = (brief?.products_advised ?? []).map((item) => item.sku);
	const cards = advisedByReply(
		advised,
		catalog,
		chat.messages.filter(
			(message) =>
				message.role === "assistant" && message.text && !message.isError,
		),
	);
	const ended = chat.sessionStatus === "ended";
	const ready = chat.sessionInitialized && !ended;
	const replies = chat.messages.filter(
		(message) => message.role === "assistant" && message.text && !chat.loading,
	).length;

	// Count replies that land while the window is minimised.
	const seenReplies = useRef(replies);
	useEffect(() => {
		if (replies > seenReplies.current) onReply();
		seenReplies.current = replies;
	}, [replies, onReply]);

	useEffect(() => {
		listRef.current?.scrollTo({
			top: listRef.current.scrollHeight,
			behavior: "smooth",
		});
	}, [chat.messages, remembered.length, advised.length, open]);

	const send = (raw: string) => {
		const text = raw.trim();
		if (!text || chat.loading || !ready) return;
		setDraft("");
		void chat.sendMessage(text);
	};
	const end = async () => {
		const result = await chat.endSession();
		if (result || chat.sessionStatus === "ended") onEnded();
	};

	const memory = (remembered.length > 0 && (
					<div className={`${MEMORY} rounded-[18px] px-3.5 py-3`}>
						<div className="flex items-center gap-2 text-[12.5px] font-bold text-sen-ink [&_.ico]:size-3.5">
							<Icon name="thread" />
							{copy.memoryTitle}
						</div>
						<ul className="m-0 mt-2 grid list-none gap-1.5 p-0">
							{remembered.map((item) => (
								<li
									key={`${item.date}-${item.summary}`}
									className="flex justify-between gap-3 text-[13px] text-body"
								>
									<span>{item.summary}</span>
									<cite className="text-[11.5px] whitespace-nowrap text-faint not-italic">
										{item.date}
									</cite>
								</li>
							))}
						</ul>
					</div>
				));

	if (session.channel === "Phone") return <PhoneConversation chat={chat} session={session} open={open} advised={advised} history={memory} />;

	return (
		<>
			<div
				ref={listRef}
				className={`${CHAT_BODY} flex flex-1 flex-col gap-2.5 overflow-y-auto px-4 py-[18px]`}
				aria-live="polite"
				aria-busy={chat.loading}
			>
				{memory}
				{chat.messages.length === 0 && (
					<div className={`${BUBBLE_BOT} max-w-[86%] self-start`}>
						{product ? copy.greetingProduct(product.name) : copy.greeting}
					</div>
				)}
				{chat.messages.length === 0 && product && (
					<div className="w-[86%] self-start">
						<AttachedProduct product={product} />
					</div>
				)}
				{chat.messages.map((message) => {
					if (message.role === "user") {
						return (
							<div
								key={message.id}
								className={`${BUBBLE_ME} max-w-[86%] self-end`}
							>
								{message.asr && (
									<small className="mb-1 block text-xs opacity-80">
										{t.customer.asrLabel}
									</small>
								)}
								{message.text}
							</div>
						);
					}
					if (!message.text && chat.loading) {
						return (
							<div
								key={message.id}
								className={`${TYPING} self-start`}
								role="status"
								aria-label={copy.typing}
							>
								<i />
								<i />
								<i />
							</div>
						);
					}
					return (
						<Fragment key={message.id}>
							<div
								className={`${BUBBLE_BOT} max-w-[86%] self-start ${message.isError ? "text-red-ink" : ""}`}
							>
								<MessageMarkdown text={message.text} />
								{message.isError && (
									<button
										type="button"
										className="btn small mt-2"
										onClick={chat.retryLast}
									>
										{copy.retry}
									</button>
								)}
							</div>
							{cards[message.id] && (
								<div className="self-start">
									<AdvisedProducts skus={cards[message.id]} catalog={catalog} />
								</div>
							)}
						</Fragment>
					);
				})}
			</div>

			<div className="border-t border-line p-3">
				{confirming ? (
					<div
						className="grid gap-2.5"
						role="alertdialog"
						aria-labelledby="storefront-end-text"
					>
						<p id="storefront-end-text" className="m-0 text-[13.5px] text-body">
							{copy.endConfirm}
						</p>
						{chat.endError && (
							<p className="m-0 text-[12.5px] text-red-ink">{chat.endError}</p>
						)}
						<div className="grid grid-cols-2 gap-2">
							<button
								type="button"
								className="btn h-10 justify-center"
								onClick={() => setConfirming(false)}
							>
								{copy.cancel}
							</button>
							<button
								type="button"
								className="btn danger h-10 justify-center"
								disabled={chat.sessionStatus === "ending"}
								onClick={() => void end()}
							>
								{copy.endYes}
							</button>
						</div>
					</div>
				) : (
					<>
						{!chat.loading && !ended && !chat.messages.some((message) => message.role === "user") && (
							<div className="mb-2.5 flex flex-wrap gap-1.5">
								{copy.suggestions.map((text) => (
									<button
										key={text}
										type="button"
										className="h-8 rounded-full border border-line-strong bg-transparent px-3 text-[12.5px] font-medium text-body hover:bg-hov hover:text-ink"
										disabled={!ready}
										onClick={() => send(text)}
									>
										{text}
									</button>
								))}
							</div>
						)}

							<form
								className="flex items-center gap-2 rounded-[18px] border border-line-strong bg-hov py-1.5 pr-1.5 pl-3.5 focus-within:border-cham-800 focus-within:bg-pop"
								onSubmit={(event) => {
									event.preventDefault();
									send(draft);
								}}
							>
								<label className="sr-only" htmlFor="storefront-composer">
									{copy.composerLabel}
								</label>
								<input
									id="storefront-composer"
									className="h-9 min-w-0 flex-1 border-0 bg-transparent text-sm text-ink outline-none focus-visible:shadow-none"
									autoComplete="off"
									placeholder={ready ? copy.composer : copy.connecting}
									value={draft}
									onChange={(event) => setDraft(event.target.value)}
								/>
								<button
									type="submit"
									className="grid size-9 place-items-center rounded-[12px] border-0 bg-[image:var(--grad)] text-white shadow-glow disabled:opacity-45 disabled:shadow-none [&_.ico]:size-4"
									aria-label={copy.send}
									disabled={!draft.trim() || chat.loading || !ready}
								>
									<Icon name="send" />
								</button>
							</form>
						<div className="mt-2 flex items-center justify-between gap-2 text-[11.5px] text-faint">
							<span>{copy.foot}</span>
							<span className="flex items-center gap-3">
								<button
									type="button"
									className="border-0 bg-transparent p-0 font-semibold text-muted hover:text-red-ink"
									onClick={() => setConfirming(true)}
								>
									{copy.end}
								</button>
								<Link
									href="/chat"
									className="font-semibold text-link no-underline"
								>
									{copy.expandShort}
								</Link>
							</span>
						</div>
					</>
				)}
			</div>
		</>
	);
}
