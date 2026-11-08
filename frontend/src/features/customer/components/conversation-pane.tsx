"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { MessageMarkdown } from "@/features/chat/components/message-markdown";
import { CHANNEL_EXPERIENCE } from "@/features/portal/channels";
import type { CustomerChannel } from "@/features/portal/types";
import type { CustomerTurn } from "../types";

const QUICK_REPLIES = [
	{ label: "Giá AirPure X", text: "Máy lọc không khí AirPure X giá bao nhiêu?" },
	{ label: "Ưu đãi hiện có", text: "Hiện có ưu đãi nào không?" },
	{ label: "Còn hàng không?", text: "Mẫu AirPure Y còn hàng không?" },
	{ label: "Gặp nhân viên", text: "Mình muốn gặp nhân viên tư vấn" },
];
const WAVE_BARS = Array.from({ length: 34 }, (_, i) => (0.35 + Math.abs(Math.sin(i * 1.7)) * 0.65).toFixed(2));

type CallState = "connecting" | "failed" | "idle" | "active" | "ended";
const CALL_STATUS: Record<CallState, string> = {
	connecting: "Đang kết nối tới tổng đài…",
	failed: "Chưa kết nối được tổng đài",
	idle: "Sẵn sàng gọi",
	active: "Đang trò chuyện",
	ended: "Cuộc gọi đã kết thúc",
};

function clock(seconds: number) {
	return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

/** Seconds elapsed while ``running``; keeps the last value once it stops. */
function useElapsed(running: boolean) {
	const [seconds, setSeconds] = useState(0);
	useEffect(() => {
		if (!running) return;
		const start = Date.now();
		setSeconds(0);
		const timer = window.setInterval(() => setSeconds(Math.floor((Date.now() - start) / 1000)), 1000);
		return () => window.clearInterval(timer);
	}, [running]);
	return seconds;
}

function CallHero({
	state,
	busy,
	onStart,
	onStop,
	onRestart,
}: {
	state: CallState;
	busy: boolean;
	onStart: () => void;
	onStop: () => void;
	onRestart: () => void;
}) {
	const live = state === "active";
	const seconds = useElapsed(live);
	// The full hero only greets the caller; during/after a call the transcript needs the room.
	const compact = live || state === "ended";
	return (
		<div className={`call-hero${live ? "" : " paused"}${compact ? " compact" : ""}`}>
			<div className="call-avatar">
				<span className="ring" />
				<span className="ring r2" />
				<span className="ring r3" />
				<div className="call-face">SH</div>
			</div>
			<div className="call-info">
				<strong>Sudo Home · Trợ lý AI</strong>
				<span className="call-status" role="status">
					{live && busy ? "Trợ lý đang trả lời…" : CALL_STATUS[state]}
				</span>
				{compact && <span className="call-timer">{clock(seconds)}</span>}
			</div>
			<div className="wave" aria-hidden="true">
				{WAVE_BARS.map((a, i) => (
					<i key={i} style={{ "--i": i, "--a": a } as React.CSSProperties} />
				))}
			</div>
			{(state === "idle" || state === "connecting") && (
				<button className="btn primary call-toggle" type="button" disabled={state === "connecting"} onClick={onStart}>
					{state === "connecting" ? "Đang kết nối…" : "☎ Bắt đầu cuộc gọi"}
				</button>
			)}
			{live && (
				<button
					className="btn danger call-toggle"
					type="button"
					disabled={busy}
					title={busy ? "Chờ trợ lý trả lời xong rồi kết thúc" : undefined}
					onClick={onStop}
				>
					■ Kết thúc
				</button>
			)}
			{(state === "ended" || state === "failed") && (
				<button className="btn primary call-toggle" type="button" onClick={onRestart}>
					{state === "ended" ? "☎ Gọi lại" : "↻ Thử kết nối lại"}
				</button>
			)}
		</div>
	);
}

/** Microphone capture via MediaRecorder; ``stop`` hands the clip to ``onClip``, ``cancel`` discards it. */
function useMicRecorder(onClip: (file: File) => void, onError: (message: string) => void) {
	const [recording, setRecording] = useState(false);
	const recorderRef = useRef<MediaRecorder | null>(null);
	const streamRef = useRef<MediaStream | null>(null);
	const discardRef = useRef(false);
	const onClipRef = useRef(onClip);
	onClipRef.current = onClip;

	const start = async () => {
		if (recorderRef.current) return;
		if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
			onError("Trình duyệt không hỗ trợ ghi âm. Hãy tải file ghi âm thay thế.");
			return;
		}
		let stream: MediaStream;
		try {
			stream = await navigator.mediaDevices.getUserMedia({ audio: true });
		} catch {
			onError("Không truy cập được micro. Hãy cho phép quyền micro rồi thử lại.");
			return;
		}
		const recorder = new MediaRecorder(stream);
		const chunks: Blob[] = [];
		discardRef.current = false;
		recorder.ondataavailable = (event) => {
			if (event.data.size) chunks.push(event.data);
		};
		recorder.onstop = () => {
			stream.getTracks().forEach((track) => track.stop());
			recorderRef.current = null;
			setRecording(false);
			if (discardRef.current || !chunks.length) return;
			const type = recorder.mimeType || "audio/webm";
			const ext = type.includes("ogg") ? "ogg" : type.includes("mp4") ? "m4a" : "webm";
			onClipRef.current(new File(chunks, `ghi-am-${Date.now()}.${ext}`, { type }));
		};
		recorder.start();
		recorderRef.current = recorder;
		streamRef.current = stream;
		setRecording(true);
	};
	const stop = useCallback(() => recorderRef.current?.stop(), []);
	const cancel = useCallback(() => {
		discardRef.current = true;
		const recorder = recorderRef.current;
		const stream = streamRef.current;
		recorderRef.current = null;
		streamRef.current = null;
		setRecording(false);
		stream?.getTracks().forEach((track) => track.stop());
		try {
			if (recorder && recorder.state === "recording") recorder.stop();
		} catch {
			// Các track đã tắt nên micro không còn ghi.
		}
	}, []);
	useEffect(() => cancel, [cancel]);
	return { recording, start, stop, cancel };
}

function MicButton({ disabled, recorder }: { disabled: boolean; recorder: ReturnType<typeof useMicRecorder> }) {
	const seconds = useElapsed(recorder.recording);
	if (recorder.recording) {
		return (
			<button className="btn danger mic-recording" type="button" onClick={recorder.stop} aria-label="Dừng ghi âm và gửi">
				■ Dừng · {clock(seconds)}
			</button>
		);
	}
	return (
		<button className="btn" type="button" disabled={disabled} onClick={() => void recorder.start()}>
			🎙 Ghi âm
		</button>
	);
}

/** Waiting bubble; the backend only sends the reply when it is complete, so show how long it has been working. */
function TypingTurn({ mine = false, label }: { mine?: boolean; label: string }) {
	const seconds = useElapsed(true);
	return (
		<article className={`chat-turn ${mine ? "customer" : "bot"} typing`} aria-label={label}>
			{!mine && (
				<div className="turn-avatar" aria-hidden="true">
					S
				</div>
			)}
			<div className="turn-body">
				<div className="turn-bubble">
					<span className="dots">
						<i />
						<i />
						<i />
					</span>
					<span className="typing-note">
						{label} · {seconds}s
					</span>
				</div>
			</div>
		</article>
	);
}

export function ConversationPane({
	channel,
	customerName,
	turns,
	ended,
	busy,
	connecting,
	failed,
	transcribing,
	onSend,
	onUpload,
	onEnd,
	onRestart,
	onNotify,
}: {
	channel: CustomerChannel;
	customerName: string;
	turns: CustomerTurn[];
	ended: boolean;
	busy: boolean;
	connecting: boolean;
	failed: boolean;
	transcribing: boolean;
	onSend: (text: string) => void;
	onUpload: (file: File) => void;
	onEnd: () => void | Promise<unknown>;
	onRestart: () => void;
	onNotify: (message: string) => void;
}) {
	const theme = CHANNEL_EXPERIENCE[channel];
	const phone = channel === "Phone";
	const listRef = useRef<HTMLDivElement>(null);
	const inputRef = useRef<HTMLInputElement>(null);
	const [callStarted, setCallStarted] = useState(false);
	const [hangingUp, setHangingUp] = useState(false);
	const callState: CallState =
		ended || hangingUp
			? "ended"
			: failed
				? "failed"
				: connecting
					? "connecting"
					: callStarted
						? "active"
						: "idle";
	const restart = () => {
		setCallStarted(false);
		setHangingUp(false);
		onRestart();
	};
	// Phone input only opens once the call is running; other channels are always open.
	const closed = ended || hangingUp || (phone && !callStarted);
	const recorder = useMicRecorder(onUpload, onNotify);
	const { cancel } = recorder;
	useEffect(() => {
		if (ended) cancel();
	}, [ended, cancel]);
	const stopCall = () => {
		recorder.cancel();
		setHangingUp(true);
		void Promise.resolve(onEnd()).then((result) => {
			if (!result) setHangingUp(false);
		});
	};

	useEffect(() => {
		const list = listRef.current;
		if (list) list.scrollTop = list.scrollHeight;
	}, [turns, transcribing]);

	const submit = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		const input = inputRef.current;
		if (!input) return;
		const text = input.value.trim();
		if (!text || busy || closed) {
			input.focus();
			return;
		}
		onSend(text);
		input.value = "";
	};

	return (
		<div className="customer-chat">
			<div className="chat-brand">
				<div className="avatar" aria-hidden="true" />
				<div className="chat-meta">
					<strong>{theme.shopName}</strong>
					<small>{theme.shopSubtitle}</small>
				</div>
			</div>
			{phone && (
				<CallHero
					state={callState}
					busy={busy}
					onStart={() => setCallStarted(true)}
					onStop={stopCall}
					onRestart={restart}
				/>
			)}
			{phone && !turns.length && (callState === "idle" || callState === "active") && (
				<div className="phone-callout">
					{callState === "active"
						? "Bấm 🎙 Ghi âm để nói, bấm Dừng để gửi. Bạn cũng có thể gõ lời thoại hoặc tải file ghi âm."
						: "Bấm Bắt đầu cuộc gọi để nói chuyện với trợ lý."}
				</div>
			)}
			<div className="customer-messages" ref={listRef} aria-live="polite" aria-relevant="additions">
				{turns.map((turn) => {
					if (turn.pending) return <TypingTurn key={turn.id} label="Trợ lý đang tra cứu" />;
					const mine = turn.from === "customer";
					return (
						<article key={turn.id} className={`chat-turn ${mine ? "customer" : "bot"} fresh`}>
							{!mine && (
								<div className="turn-avatar" aria-hidden="true">
									S
								</div>
							)}
							<div className="turn-body">
								<div className="turn-label">
									{mine ? customerName : "Trợ lý Sudo Home"} · {turn.time}
								</div>
								<div className="turn-bubble" style={turn.isError ? { color: "var(--red)" } : undefined}>
									{turn.audioUrl && (
										<audio className="audio-player" controls preload="metadata" src={turn.audioUrl}>
											Trình duyệt không phát được audio.
										</audio>
									)}
									{turn.asr && <div className="asr-label">Nhận dạng giọng nói (ASR)</div>}
									{mine ? (
										<div className="asr-text" style={{ whiteSpace: "pre-line" }}>
											{turn.text}
										</div>
									) : (
										<MessageMarkdown text={turn.text} className="asr-text" />
									)}
								</div>
							</div>
						</article>
					);
				})}
				{transcribing && <TypingTurn mine label="Đang nhận dạng giọng nói" />}
			</div>
			<div className="quick-replies" aria-label="Gợi ý câu hỏi">
				{QUICK_REPLIES.map((reply) => (
					<button key={reply.label} type="button" disabled={closed || busy} onClick={() => onSend(reply.text)}>
						{reply.label}
					</button>
				))}
			</div>
			<form className="customer-composer" onSubmit={submit} aria-label="Soạn tin nhắn">
				{phone && (
					<MicButton disabled={closed || busy} recorder={recorder} />
				)}
				{phone && !recorder.recording && (
					<label className="upload-button" aria-disabled={closed || busy}>
						＋ File
						<input
							type="file"
							accept="audio/*,.wav,.mp3,.m4a,.ogg,.webm"
							disabled={closed || busy}
							onChange={(event) => {
								const file = event.target.files?.[0];
								event.target.value = "";
								if (file) onUpload(file);
							}}
						/>
					</label>
				)}
				<input
					ref={inputRef}
					type="text"
					name="message"
					disabled={closed}
					placeholder={
						connecting
							? "Đang kết nối…"
							: phone && callState === "idle"
								? "Bấm Bắt đầu cuộc gọi để nói chuyện"
								: busy
									? "Đang chờ trợ lý trả lời…"
									: theme.composerPlaceholder
					}
					aria-label="Tin nhắn của bạn"
				/>
				<button className="btn primary" type="submit" disabled={closed || busy}>
					Gửi
				</button>
				{!phone && (
					<button className="btn" type="button" disabled={ended || busy} onClick={onEnd}>
						Kết thúc phiên
					</button>
				)}
			</form>
		</div>
	);
}
