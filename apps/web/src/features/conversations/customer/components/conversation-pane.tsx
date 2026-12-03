"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { useStreamingAsr } from "@/features/conversations/hooks/use-streaming-asr";
import { MessageMarkdown } from "@/features/conversations/components/message-markdown";
import type { CustomerChannel } from "@/features/authentication/portal/types";
import { MESSAGES } from "@/lib/i18n";
import { useI18n } from "@/lib/i18n/provider";
import { Icon } from "@/components/ui/icons";
import type { CustomerTurn } from "../types";
import { useCatalog } from "./advice-panel";
import { advisedByReply } from "./advised-match";
import { AdvisedProducts } from "./advised-products";

const WAVE_BARS = Array.from({ length: 34 }, (_, i) =>
	(0.35 + Math.abs(Math.sin(i * 1.7)) * 0.65).toFixed(2),
);

type CallState = "connecting" | "failed" | "idle" | "active" | "ended";
type FeedbackVote = "up" | "down";

function clock(seconds: number) {
	return `${String(Math.floor(seconds / 60)).padStart(2, "0")}:${String(seconds % 60).padStart(2, "0")}`;
}

function useElapsed(running: boolean) {
	const [seconds, setSeconds] = useState(0);
	useEffect(() => {
		if (!running) return;
		const start = Date.now();
		setSeconds(0);
		const timer = window.setInterval(
			() => setSeconds(Math.floor((Date.now() - start) / 1000)),
			1000,
		);
		return () => window.clearInterval(timer);
	}, [running]);
	return seconds;
}

function useAccumulatedElapsed(running: boolean, reset: boolean) {
	const [seconds, setSeconds] = useState(0);
	const banked = useRef(0);
	useEffect(() => {
		if (!reset) return;
		banked.current = 0;
		setSeconds(0);
	}, [reset]);
	useEffect(() => {
		if (!running) return;
		const start = Date.now();
		const base = banked.current;
		const timer = window.setInterval(
			() => setSeconds(base + Math.floor((Date.now() - start) / 1000)),
			1000,
		);
		return () => {
			window.clearInterval(timer);
			banked.current = base + Math.floor((Date.now() - start) / 1000);
			setSeconds(banked.current);
		};
	}, [running]);
	return seconds;
}

function CallHero({
	state,
	busy,
	recording,
	onStart,
	onStop,
	onRestart,
}: {
	state: CallState;
	busy: boolean;
	recording: boolean;
	onStart: () => void;
	onStop: () => void;
	onRestart: () => void;
}) {
	const { t } = useI18n();
	const copy = t.customer;
	const live = state === "active";
	// The call clock counts only while the customer is recording, not from the moment the session connects.
	const seconds = useAccumulatedElapsed(
		live && recording,
		state === "idle" || state === "connecting",
	);
	const compact = live || state === "ended";
	const status =
		live && recording
			? copy.callStatus.recording
			: live && busy
				? copy.replying
				: copy.callStatus[state];
	const statusTone =
		live && recording ? " recording" : live && busy ? " replying" : "";
	return (
		<div
			className={`call-hero${recording ? "" : " paused"}${compact ? " compact" : ""}`}
		>
			<div className="call-avatar">
				<span className="ring" />
				<span className="ring r2" />
				<span className="ring r3" />
				<div className="call-face">SH</div>
			</div>
			<div className="call-info">
				<strong>{copy.assistantName}</strong>
				<span className={`call-status${statusTone}`} role="status">
					{status}
				</span>
				{compact && <span className="call-timer">{clock(seconds)}</span>}
			</div>
			<div className="wave" aria-hidden="true">
				{WAVE_BARS.map((a, i) => (
					<i key={i} style={{ "--i": i, "--a": a } as React.CSSProperties} />
				))}
			</div>
			{(state === "idle" || state === "connecting") && (
				<button
					className="btn primary call-toggle"
					type="button"
					disabled={state === "connecting"}
					onClick={onStart}
				>
					{state === "connecting" ? copy.connectingButton : copy.startCall}
				</button>
			)}
			{live && (
				<button
					className="btn danger call-toggle"
					type="button"
					disabled={busy}
					title={busy ? copy.endWait : undefined}
					onClick={onStop}
				>
					{copy.endCall}
				</button>
			)}
			{(state === "ended" || state === "failed") && (
				<button
					className="btn primary call-toggle"
					type="button"
					onClick={onRestart}
				>
					{state === "ended" ? copy.callAgain : copy.reconnect}
				</button>
			)}
		</div>
	);
}

export function MicButton({
	disabled,
	recorder,
}: {
	disabled: boolean;
	recorder: ReturnType<typeof useStreamingAsr>;
}) {
	const { t } = useI18n();
	const copy = t.customer;
	const seconds = useElapsed(recorder.phase === "recording");
	if (recorder.phase === "recording") {
		return (
			<button
				className="btn danger mic-btn mic-recording"
				type="button"
				onClick={recorder.stop}
				aria-label={copy.stopAria}
			>
				<span className="mic-btn-icon" aria-hidden="true">
					<Icon name="mic" />
				</span>
				<span>
					{copy.stop} · {clock(seconds)}
				</span>
			</button>
		);
	}
	const busyLabel =
		recorder.phase === "connecting"
			? copy.connectingButton
			: recorder.phase === "finishing"
				? copy.recordFinishing
				: copy.record;
	return (
		<button
			className="btn primary mic-btn"
			type="button"
			disabled={disabled || recorder.phase !== "idle"}
			onClick={() => void recorder.start()}
			aria-label={copy.recordAria}
		>
			<span className="mic-btn-icon" aria-hidden="true">
				<Icon name="mic" />
			</span>
			<span>{busyLabel}</span>
		</button>
	);
}

function TurnFeedback({
	turnId,
	vote,
	onVote,
}: {
	turnId: string;
	vote: FeedbackVote | undefined;
	onVote: (id: string, next: FeedbackVote) => void;
}) {
	const { t } = useI18n();
	const copy = t.customer.feedback;
	return (
		<div className="turn-feedback" role="group" aria-label={copy.aria}>
			<button
				type="button"
				className={vote === "up" ? "active" : undefined}
				aria-pressed={vote === "up"}
				aria-label={copy.like}
				title={copy.like}
				onClick={() => onVote(turnId, "up")}
			>
				<Icon name="thumbUp" />
			</button>
			<button
				type="button"
				className={vote === "down" ? "active" : undefined}
				aria-pressed={vote === "down"}
				aria-label={copy.dislike}
				title={copy.dislike}
				onClick={() => onVote(turnId, "down")}
			>
				<Icon name="thumbDown" />
			</button>
			{vote && (
				<span className="turn-feedback-note" role="status">
					{copy.localOnly}
				</span>
			)}
		</div>
	);
}

function TypingTurn({
	mine = false,
	label,
}: {
	mine?: boolean;
	label: string;
}) {
	return (
		<article
			className={`chat-turn ${mine ? "customer" : "bot"} typing`}
			aria-label={label}
		>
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
					<span className="typing-note">{label}</span>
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
	onStreamFinal,
	onUpload,
	onEnd,
	onRestart,
	onNotify,
	advised = [],
	active = true,
}: {
	/** Inline product cards; omit when the sidebar already displays the recommendations. */
	advised?: string[];
	/** A hidden popup must release the microphone without ending the call. */
	active?: boolean;
	channel: CustomerChannel;
	customerName: string;
	turns: CustomerTurn[];
	ended: boolean;
	busy: boolean;
	connecting: boolean;
	failed: boolean;
	transcribing: boolean;
	onSend: (text: string) => void;
	onStreamFinal: (text: string) => void;
	onUpload: (file: File) => void;
	onEnd: () => void | Promise<unknown>;
	onRestart: () => void;
	onNotify: (message: string) => void;
}) {
	const { t } = useI18n();
	const copy = t.customer;
	// Trạng thái của trợ lý luôn là tiếng Việt, cùng ngôn ngữ với câu trả lời.
	const agentCopy = MESSAGES.vi.customer;
	const theme = t.channels[channel];
	const phone = channel === "Phone";
	const listRef = useRef<HTMLDivElement>(null);
	const inputRef = useRef<HTMLInputElement>(null);
	const [callStarted, setCallStarted] = useState(false);
	const [hangingUp, setHangingUp] = useState(false);
	const [feedback, setFeedback] = useState<Record<string, FeedbackVote>>({});
	const catalog = useCatalog();
	const cards = advisedByReply(
		advised,
		catalog,
		turns.filter((turn) => turn.from === "assistant" && !turn.pending && !turn.isError),
	);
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
	const closed = !active || ended || hangingUp || (phone && !callStarted);
	const recorder = useStreamingAsr({
		onFinal: onStreamFinal,
		onError: onNotify,
		onNotice: onNotify,
	});
	const { cancel } = recorder;
	useEffect(() => {
		if (ended || !active) cancel();
	}, [ended, active, cancel]);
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

	const vote = (turnId: string, next: FeedbackVote) => {
		setFeedback((prev) => {
			if (prev[turnId] === next) {
				const { [turnId]: _, ...rest } = prev;
				return rest;
			}
			return { ...prev, [turnId]: next };
		});
	};

	const submit = (event: FormEvent<HTMLFormElement>) => {
		event.preventDefault();
		if (phone) return;
		const input = inputRef.current;
		if (!input) return;
		const text = input.value.trim();
		if (!text || closed) {
			input.focus();
			return;
		}
		// The box stays editable while a reply is in flight, so Enter used to do nothing and say nothing.
		// The text stays where it is; the customer is told why it was not sent.
		if (busy) {
			onNotify(connecting ? copy.connectingNotice : copy.busyNotice);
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
					recording={recorder.phase === "recording"}
					onStart={() => setCallStarted(true)}
					onStop={stopCall}
					onRestart={restart}
				/>
			)}
			{phone &&
				!turns.length &&
				(callState === "idle" || callState === "active") && (
					<div className="phone-callout">
						{callState === "active" ? copy.calloutActive : copy.calloutIdle}
					</div>
				)}
			{phone && recorder.phase !== "idle" && recorder.partial && (
				<div className="phone-callout" role="status">
					{copy.hearing(recorder.partial)}
				</div>
			)}
			<div
				className="customer-messages"
				ref={listRef}
				aria-live="polite"
				aria-relevant="additions"
			>
				{turns.map((turn) => {
					if (turn.pending)
						return (
							<TypingTurn
								key={turn.id}
								label={(turn.stage && (agentCopy.stages as Record<string, string>)[turn.stage]) || agentCopy.lookingUp}
							/>
						);
					const mine = turn.from === "customer";
					return (
						<article
							key={turn.id}
							className={`chat-turn ${mine ? "customer" : "bot"} fresh`}
						>
							{!mine && (
								<div className="turn-avatar" aria-hidden="true">
									S
								</div>
							)}
							<div className="turn-body">
								<div className="turn-label">
									{mine ? customerName : copy.assistantLabel} · {turn.time}
								</div>
								<div
									className="turn-bubble"
									style={turn.isError ? { color: "var(--red-ink)" } : undefined}
								>
									{turn.audioUrl && (
										<audio
											className="audio-player"
											controls
											preload="metadata"
											src={turn.audioUrl}
										>
											{copy.noAudio}
										</audio>
									)}
									{turn.asr && <div className="asr-label">{copy.asrLabel}</div>}
									{mine ? (
										<div
											className="asr-text"
											style={{ whiteSpace: "pre-line" }}
										>
											{turn.text}
										</div>
									) : (
										<MessageMarkdown text={turn.text} className="asr-text" />
									)}
								</div>
								{!mine && cards[turn.id] && (
									<AdvisedProducts skus={cards[turn.id]} catalog={catalog} />
								)}
								{!mine && !turn.isError && (
									<TurnFeedback
										turnId={turn.id}
										vote={feedback[turn.id]}
										onVote={vote}
									/>
								)}
							</div>
						</article>
					);
				})}
				{transcribing && <TypingTurn mine label={copy.transcribing} />}
			</div>
			{!phone && !ended && !turns.some((turn) => turn.from === "customer") && (
				<div className="quick-replies" aria-label={copy.suggestionsAria}>
					{copy.quickReplies.map((reply) => (
						<button
							key={reply.label}
							type="button"
							disabled={closed || busy}
							onClick={() => onSend(reply.text)}
						>
							{reply.label}
						</button>
					))}
				</div>
			)}
			<form
				className={`customer-composer${phone ? " phone-composer" : ""}`}
				onSubmit={submit}
				aria-label={copy.composerAria}
			>
				{phone && callStarted && !ended && !hangingUp && (
					<>
						<MicButton disabled={closed || busy} recorder={recorder} />
						<label className="upload-button" aria-disabled={closed || busy}>
							<span className="upload-button-label">{copy.file}</span>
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
					</>
				)}
				{!phone && (
					<>
						<input
							ref={inputRef}
							type="text"
							name="message"
							disabled={closed}
							onKeyDown={(event) => {
								// While busy the Send button is disabled, and browsers then skip the form's submit
								// event for Enter entirely: submit() never runs. Say why nothing was sent.
								if (
									event.key === "Enter" &&
									!event.nativeEvent.isComposing &&
									busy &&
									event.currentTarget.value.trim()
								) {
									event.preventDefault();
									onNotify(connecting ? copy.connectingNotice : copy.busyNotice);
								}
							}}
							placeholder={
								connecting
									? copy.placeholderConnecting
									: busy
										? copy.placeholderWaiting
										: theme.composerPlaceholder
							}
							aria-label={copy.inputAria}
						/>
						<button
							className="btn primary"
							type="submit"
							disabled={closed || busy}
						>
							{copy.send}
						</button>
						<button
							className="btn"
							type="button"
							disabled={ended || busy}
							onClick={onEnd}
						>
							{copy.endSession}
						</button>
					</>
				)}
			</form>
		</div>
	);
}
