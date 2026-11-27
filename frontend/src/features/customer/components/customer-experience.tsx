"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
	chatChannel,
	chatIdentity,
	chatMetadata,
	chatScope,
} from "@/features/portal/channels";
import {
	clearCustomerSession,
	loadCustomerSession,
	saveCustomerSession,
} from "@/features/portal/session";
import type { CustomerSession } from "@/features/portal/types";
import { useChatStream } from "@/hooks/use-chat-stream";
import { LanguageToggle, useI18n } from "@/lib/i18n/provider";
import { ThemeIcons } from "@/lib/icons";
import { toggleTheme } from "@/lib/theme";
import { formatTurnTime, type CustomerTurn } from "../types";
import { AdvicePanel } from "./advice-panel";
import { ConversationPane } from "./conversation-pane";

export function CustomerExperience({
	initialSession,
}: {
	initialSession?: CustomerSession;
} = {}) {
	const { t } = useI18n();
	const router = useRouter();
	const [session, setSession] = useState<CustomerSession | null | undefined>(
		initialSession ?? undefined,
	);

	useEffect(() => {
		if (initialSession) {
			saveCustomerSession(initialSession);
			setSession(initialSession);
			return;
		}
		const current = loadCustomerSession();
		if (!current) {
			router.replace("/customer/login");
			return;
		}
		setSession(current);
	}, [router, initialSession]);

	if (!session) {
		return (
			<div
				className="empty"
				style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}
			>
				{t.customer.opening}
			</div>
		);
	}

	return <ConnectedCustomer session={session} />;
}

function ConnectedCustomer({ session }: { session: CustomerSession }) {
	const { t } = useI18n();
	const copy = t.customer;
	const router = useRouter();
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
	const [toast, setToast] = useState<{
		message: string;
		error: boolean;
	} | null>(null);
	const toastTimer = useRef<number | undefined>(undefined);
	const theme = t.channels[session.channel];
	const ended = chat.sessionStatus === "ended";
	const failed = chat.sessionInitialized && Boolean(chat.startError);
	const connecting = !chat.sessionInitialized && !failed;

	const notify = (message: string, error = false) => {
		window.clearTimeout(toastTimer.current);
		setToast({ message, error });
		toastTimer.current = window.setTimeout(
			() => setToast(null),
			error ? 8000 : 3200,
		);
	};
	const dismissToast = () => {
		window.clearTimeout(toastTimer.current);
		setToast(null);
	};

	useEffect(() => {
		if (chat.startError) notify(chat.startError, true);
	}, [chat.startError]);

	const lastId = chat.messages[chat.messages.length - 1]?.id;
	const turns: CustomerTurn[] = chat.messages
		.filter((message) => message.text || message.id === lastId || message.role !== "assistant")
		.map((message) => {
		const pending =
			message.role === "assistant" && !message.text && chat.loading && message.id === lastId;
		return {
			id: message.id,
			from: message.role === "user" ? "customer" : "assistant",
			text: message.text,
			time: formatTurnTime(new Date(message.timestamp ?? Date.now())),
			pending,
			stage: pending ? chat.stage : null,
			isError: message.isError,
			audioUrl: message.audioUrl,
			asr:
				message.role === "user" &&
				(Boolean(message.asr) || Boolean(message.audioUrl)),
		};
	});

	const send = (text: string) => {
		if (!chat.sessionInitialized) {
			notify(copy.initializing);
			return;
		}
		void chat.sendMessage(text);
	};
	const sendAsr = (text: string) => {
		if (!chat.sessionInitialized || ended) {
			notify(copy.notReady);
			return;
		}
		void chat.sendMessage(text, undefined, "asr_transcript");
	};

	const upload = (file: File) => {
		if (ended || session.channel !== "Phone") return;
		const audioFile =
			file.type.startsWith("audio/") ||
			/\.(wav|mp3|m4a|webm)$/i.test(file.name);
		if (!audioFile) {
			notify(copy.chooseAudio, true);
			return;
		}
		if (!chat.sessionInitialized) {
			notify(copy.notReady, true);
			return;
		}
		void chat.transcribeAndSend(file, file.name);
	};

	const endSession = async () => {
		const result = await chat.endSession();
		if (result) {
			notify(
				result.status === "empty_session"
					? copy.sessionEnded
					: copy.sessionSaved,
			);
			return result;
		}
		notify(copy.endFailed, true);
		return null;
	};

	const logout = () => {
		clearCustomerSession();
		router.push("/");
	};

	return (
		<div className="app customer-view">
			<main className="main">
				<section
					id="customerExperience"
					className="customer-platform"
					data-channel={session.channel}
					aria-label={copy.aria}
				>
					<header className="customer-topbar">
						<div className="customer-top-brand">
							<div className="avatar" aria-hidden="true" />
							<div>
								<strong>{theme.platformName}</strong>
								<small>{theme.platformSubtitle}</small>
							</div>
						</div>
						<div className="customer-top-actions">
							<span
								className={
									ended || failed ? "session-tag ended" : "session-tag"
								}
							>
								{ended
									? copy.status.ended
									: failed
										? copy.status.failed
										: connecting
											? copy.status.connecting
											: chat.transcribing
												? copy.status.listening
												: chat.loading
													? copy.status.replying
													: copy.status.active}
							</span>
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
							<button className="btn small" type="button" onClick={logout}>
								{copy.logout}
							</button>
						</div>
					</header>
					<div className="customer-shell">
						{chat.startError && failed && (
							<div role="alert" className="phone-callout customer-alert">
								{copy.connectFailed(chat.startError)}{" "}
								<button
									className="btn small"
									type="button"
									onClick={() => window.location.reload()}
								>
									{copy.reconnect}
								</button>
							</div>
						)}
						<div className="customer-grid-layout">
							<ConversationPane
								channel={session.channel}
								customerName={session.name}
								turns={turns}
								ended={ended}
								busy={
									chat.loading ||
									chat.transcribing ||
									!chat.sessionInitialized ||
									chat.sessionStatus === "ending"
								}
								connecting={connecting}
								failed={failed}
								transcribing={chat.transcribing}
								onSend={send}
								onStreamFinal={sendAsr}
								onUpload={upload}
								onEnd={endSession}
								onRestart={chat.startNewSession}
								onNotify={(message) => notify(message, true)}
							/>
							<AdvicePanel
								channel={session.channel}
								identity={session.identity}
								customer={chat.customer}
								customerName={session.name}
								callBrief={chat.callBrief}
								memoryEvents={chat.memoryEvents}
							/>
						</div>
						<p
							className="sub"
							style={{ fontSize: 11, textAlign: "center", margin: "14px 0" }}
						>
							{copy.footer} ·{" "}
							<Link href="/" style={{ color: "var(--link)", fontWeight: 600 }}>
								{copy.backToPortal}
							</Link>
						</p>
					</div>
				</section>
			</main>
			{toast ? (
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
			) : null}
		</div>
	);
}
