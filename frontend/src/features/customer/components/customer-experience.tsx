"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
	CHANNEL_EXPERIENCE,
	chatChannel,
	chatIdentity,
	chatMetadata,
	chatScope,
} from "@/features/portal/channels";
import {
	clearCustomerSession,
	loadCustomerSession,
} from "@/features/portal/session";
import type { CustomerSession } from "@/features/portal/types";
import { useChatStream } from "@/hooks/use-chat-stream";
import { formatTurnTime, type CustomerTurn } from "../types";
import { AdvicePanel } from "./advice-panel";
import { ConversationPane } from "./conversation-pane";

export function CustomerExperience() {
	const router = useRouter();
	const [session, setSession] = useState<CustomerSession | null | undefined>(
		undefined,
	);

	useEffect(() => {
		const current = loadCustomerSession();
		if (!current) {
			router.replace("/customer/login");
			return;
		}
		setSession(current);
	}, [router]);

	if (!session) {
		return (
			<div className="empty" style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}>
				Đang mở phiên tư vấn…
			</div>
		);
	}

	return <ConnectedCustomer session={session} />;
}

function ConnectedCustomer({ session }: { session: CustomerSession }) {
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
	const [toast, setToast] = useState("");
	const theme = CHANNEL_EXPERIENCE[session.channel];
	const ended = chat.sessionStatus === "ended";
	const failed = !chat.sessionReady && Boolean(chat.startError);
	const connecting = !chat.sessionReady && !failed;

	const notify = (message: string) => {
		setToast(message);
		window.setTimeout(() => setToast(""), 3200);
	};

	useEffect(() => {
		if (chat.startError) notify(chat.startError);
	}, [chat.startError]);

	const turns: CustomerTurn[] = chat.messages.map((message) => {
		const pending =
			message.role === "assistant" && !message.text && chat.loading;
		return {
			id: message.id,
			from: message.role === "user" ? "customer" : "assistant",
			text: message.text,
			time: formatTurnTime(new Date(message.timestamp ?? Date.now())),
			pending,
			isError: message.isError,
			audioUrl: message.audioUrl,
			asr: message.role === "user" && (Boolean(message.asr) || Boolean(message.audioUrl)),
		};
	});

	const send = (text: string) => {
		if (!chat.sessionInitialized) {
			notify("Đang khởi tạo phiên chat. Vui lòng thử lại sau giây lát.");
			return;
		}
		void chat.sendMessage(text);
	};
	const sendAsr = (text: string) => {
		if (!chat.sessionReady || ended) {
			notify("Phiên chat chưa sẵn sàng.");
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
			notify("Vui lòng chọn một file âm thanh.");
			return;
		}
		if (!chat.sessionReady) {
			notify("Phiên chat chưa sẵn sàng.");
			return;
		}
		void chat.transcribeAndSend(file, file.name);
	};

	const endSession = async () => {
		const result = await chat.endSession();
		if (result) {
			notify(
				result.status === "empty_session"
					? "Đã kết thúc phiên."
					: "Đã lưu phiên tư vấn.",
			);
			return result;
		}
		notify("Không kết thúc được phiên. Hãy kiểm tra máy chủ và thử lại.");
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
					aria-label="Không gian tư vấn khách hàng"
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
							<span className={ended || failed ? "session-tag ended" : "session-tag"}>
								{ended
									? "Đã kết thúc"
									: failed
										? "Mất kết nối"
										: connecting
											? "Đang kết nối"
											: chat.transcribing
												? "Đang nghe"
												: chat.loading
													? "Đang trả lời"
													: "Đang tư vấn"}
							</span>
							{session.channel !== "Phone" && (
								<button
									className="platform-action"
									type="button"
									aria-label="Gọi cho shop"
									title="Gọi cho shop"
									onClick={() => notify("Cuộc gọi thoại chưa được nối. Hãy nhắn tin trong khung chat.")}
								>
									☎
								</button>
							)}
							<button
								className="platform-action"
								type="button"
								aria-label="Thông tin shop"
								title="Thông tin shop"
								onClick={() => notify("Sudo Home · Trợ lý bán hàng")}
							>
								i
							</button>
							<button className="btn small" type="button" onClick={logout}>
								Đăng xuất
							</button>
						</div>
					</header>
					<div className="customer-shell">
						<div className="customer-heading">
							<h1>Xin chào, {session.name}</h1>
							<p className="sub">{theme.welcomeText}</p>
							{chat.startError && !chat.sessionReady && (
								<div role="alert" className="phone-callout">
									Không mở được phiên tư vấn: {chat.startError}{" "}
									<button className="btn small" type="button" onClick={() => window.location.reload()}>
										Thử kết nối lại
									</button>
								</div>
							)}
						</div>
						<div className="customer-grid-layout">
							<ConversationPane
								channel={session.channel}
								customerName={session.name}
								turns={turns}
								ended={ended}
								busy={
									chat.loading ||
									chat.transcribing ||
									!chat.sessionReady ||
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
								onNotify={notify}
							/>
							<AdvicePanel
								channel={session.channel}
								customerName={session.name}
								callBrief={chat.callBrief}
								memoryEvents={chat.memoryEvents}
							/>
						</div>
						<p className="sub" style={{ fontSize: 11, textAlign: "center", margin: "14px 0" }}>
							Tin nhắn được gửi tới trợ lý AI. File ghi âm được nhận dạng bằng ASR chạy local. ·{" "}
							<Link href="/" style={{ color: "var(--link)", fontWeight: 600 }}>
								Về cổng tài khoản
							</Link>
						</p>
					</div>
				</section>
			</main>
			{toast ? (
				<div className="toast" role="status">
					{toast}
				</div>
			) : null}
		</div>
	);
}
