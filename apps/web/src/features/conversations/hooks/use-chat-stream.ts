"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { postSessionEnd } from "@/lib/api/api-data";
import { useI18n } from "@/lib/i18n/provider";
import {
	apiErrorMessage,
	type CallBriefSummary,
	type Channel,
	type ChatStreamEvent,
	type CustomerSummary,
	type EndSessionResult,
	type Identity,
	type IdentityStatus,
	type InputMode,
	type MemoryEvent,
	type Message,
	type Page,
	type SessionResponse,
	type TranscriptionResponse,
	type TurnItem,
} from "@/types/api";

export type { EndSessionResult } from "@/types/api";

function uid() {
	return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function newTurnId() {
	if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
		return crypto.randomUUID();
	}
	return `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

export type SessionStatus = "active" | "ending" | "ended" | "error";

/** True for a logged-in customer: a guest connection has no phone, Zalo or Facebook id. */
function identifiesCustomer(connection?: ChatConnection): connection is ChatConnection {
	return Boolean(
		connection &&
			(connection.identity.phone ||
				connection.identity.zalo_id ||
				connection.identity.fb_id),
	);
}

export type ChatConnection = {
	scope: string;
	channel: Channel;
	identity: Identity;
	metadata?: Record<string, string>;
};

interface StoredSession {
	sessionId: string;
	channel: Channel;
	identity: Identity | null;
}

const SESSION_STORAGE_KEY = "sc2026-session";

export function chatSessionStorageKey(scope?: string) {
	return scope ? `${SESSION_STORAGE_KEY}:${scope}` : SESSION_STORAGE_KEY;
}

function isValidSessionId(value: unknown): value is string {
	if (typeof value !== "string") return false;
	const trimmed = value.trim();
	if (trimmed.length < 7 || trimmed.length > 128) return false;
	return /^[A-Za-z0-9_-]+$/.test(trimmed);
}

function readStoredSession(key: string): StoredSession | null {
	try {
		const parsed = JSON.parse(window.sessionStorage.getItem(key) || "null");
		return parsed && isValidSessionId(parsed.sessionId)
			? (parsed as StoredSession)
			: null;
	} catch {
		return null;
	}
}

function writeStoredSession(key: string, value: StoredSession | null) {
	try {
		if (value) window.sessionStorage.setItem(key, JSON.stringify(value));
		else window.sessionStorage.removeItem(key);
	} catch {
	}
}

async function readJson<T>(res: Response, fallback: string): Promise<T> {
	const body = await res.json().catch(() => null);
	if (!res.ok)
		throw new Error(apiErrorMessage(body, `${fallback} (HTTP ${res.status})`));
	return body as T;
}

function turnsToMessages(turns: TurnItem[]): Message[] {
	return turns.flatMap((turn) => {
		const timestamp = turn.created_at ? Date.parse(turn.created_at) : undefined;
		return [
			...(turn.customer_text
				? [
						{
							id: `${turn.turn_id}-u`,
							role: "user" as const,
							text: turn.customer_text,
							timestamp,
						},
					]
				: []),
			...(turn.agent_text
				? [
						{
							id: `${turn.turn_id}-a`,
							role: "assistant" as const,
							text: turn.agent_text,
							timestamp,
						},
					]
				: []),
		];
	});
}

const REVEAL_TICK_MS = 25;
const REVEAL_CHARS_PER_TICK = 3;
const REVEAL_MAX_MS = 1000;

/** Mid-turn briefs can be built before tools run; keep the advised products until a new list arrives. */
function mergeBrief(
	previous: CallBriefSummary | null,
	next: CallBriefSummary | null | undefined,
): CallBriefSummary | null {
	if (!next) return previous;
	if (next.products_advised?.length || !previous?.products_advised?.length)
		return next;
	return { ...next, products_advised: previous.products_advised };
}

const END_OK = new Set<EndSessionResult["status"]>([
	"finalized",
	"already_finalized",
]);

export function useChatStream(connection?: ChatConnection) {
	const connectionRef = useRef(connection);
	connectionRef.current = connection;
	// Ref so the long-lived callbacks below show errors in the current language without re-creating.
	const { t } = useI18n();
	const textRef = useRef(t.chat);
	textRef.current = t.chat;
	const storageKey = chatSessionStorageKey(connection?.scope);
	const [messages, setMessages] = useState<Message[]>([]);
	const [loading, setLoading] = useState(false);
	const [stage, setStage] = useState<string | null>(null);
	const [callBrief, setCallBrief] = useState<CallBriefSummary | null>(null);
	const [lastUserMessage, setLastUserMessage] = useState("");
	// Null on first render so server and client produce identical HTML.
	const [sessionId, setSessionId] = useState<string | null>(null);
	const [sessionInitialized, setSessionInitialized] = useState(false);
	const [currentProductSku, setCurrentProductSku] = useState<string | null>(null);
	const [sessionStatus, setSessionStatus] = useState<SessionStatus>("active");
	const sessionReady = sessionInitialized && sessionStatus !== "error";
	const [endResult, setEndResult] = useState<EndSessionResult | null>(null);
	const [endError, setEndError] = useState("");
	const [customer, setCustomer] = useState<CustomerSummary | null>(null);
	const [identityStatus, setIdentityStatus] = useState<IdentityStatus | null>(
		null,
	);
	const [channel, setChannel] = useState<Channel>("web_chat");
	const [memoryEvents, setMemoryEvents] = useState<MemoryEvent[]>([]);
	const [transcribing, setTranscribing] = useState(false);
	const [startError, setStartError] = useState("");
	const abortRef = useRef<AbortController | null>(null);
	const lastTurnIdRef = useRef<string | null>(null);
	const lastInputModeRef = useRef<InputMode | undefined>(undefined);
	const lastAudioUrlRef = useRef<string | undefined>(undefined);
	const audioUrlsRef = useRef<string[]>([]);

	useEffect(() => {
		const owned = audioUrlsRef.current;
		return () => owned.forEach((url) => URL.revokeObjectURL(url));
	}, []);

	const loadMemoryEvents = useCallback(async (customerId: string) => {
		try {
			const res = await fetch(
				`/api/customers/${encodeURIComponent(customerId)}/memory-events?limit=50`,
			);
			const page = await readJson<Page<MemoryEvent>>(
				res,
				"Không tải được dòng thời gian bộ nhớ",
			);
			setMemoryEvents(page.data);
		} catch (e) {
			console.error(e);
		}
	}, []);

	const startSession = useCallback(
		async (
			nextChannel: Channel,
			nextIdentity: Identity | null,
			options?: { resetUi?: boolean },
		) => {
			const resetUi = options?.resetUi !== false;
			setStartError("");
			try {
				const res = await fetch("/api/sessions", {
					method: "POST",
					headers: { "Content-Type": "application/json" },
					body: JSON.stringify({
						channel: nextChannel,
						identity: nextIdentity,
					}),
				});
				const session = await readJson<SessionResponse>(
					res,
					textRef.current.openFailed,
				);
				setChannel(nextChannel);
				setCustomer(session.customer);
				setIdentityStatus(session.identity_status);
				setCallBrief(session.call_brief);
				if (resetUi) {
					setMessages([]);
					setMemoryEvents([]);
				}
				setSessionStatus("active");
				setSessionId(session.session_id);
				writeStoredSession(storageKey, {
					sessionId: session.session_id,
					channel: nextChannel,
					identity: nextIdentity,
				});
				if (session.customer)
					void loadMemoryEvents(session.customer.customer_id);
				return session;
			} catch (e) {
				setStartError(
					e instanceof Error ? e.message : `${textRef.current.openFailed}.`,
				);
				return null;
			} finally {
				setSessionInitialized(true);
			}
		},
		[loadMemoryEvents, storageKey],
	);

	const initializedKeyRef = useRef<string | null>(null);
	useEffect(() => {
		// StrictMode: tránh khởi tạo trùng theo storageKey.
		if (initializedKeyRef.current === storageKey) return;
		initializedKeyRef.current = storageKey;
		const prepareWithoutSession = () => {
			const auto = connectionRef.current;
			if (auto) {
				setChannel(auto.channel);
				setIdentityStatus(null);
				setCustomer(null);
				setCallBrief(null);
				setCurrentProductSku(null);
				setMessages([]);
				setSessionId(null);
				setSessionStatus("active");
				if (identifiesCustomer(auto)) {
					// The brief is known as soon as the customer is: show it before they type.
					void startSession(auto.channel, auto.identity, { resetUi: false });
					return;
				}
			}
			setSessionInitialized(true);
		};
		const stored = readStoredSession(storageKey);
		if (!stored) {
			prepareWithoutSession();
			return;
		}
		(async () => {
			try {
				const res = await fetch(
					`/api/sessions/${encodeURIComponent(stored.sessionId)}`,
				);
				if (res.status === 404) {
					writeStoredSession(storageKey, null);
					prepareWithoutSession();
					return;
				}
				const session = await readJson<SessionResponse>(
					res,
					"Không khôi phục được phiên",
				);
				if (session.status === "ended") {
					writeStoredSession(storageKey, null);
					prepareWithoutSession();
					return;
				}
				setSessionId(session.session_id);
				setChannel(stored.channel);
				setCustomer(session.customer);
				setIdentityStatus(session.identity_status);
				setCallBrief(session.call_brief);
				const turnsRes = await fetch(
					`/api/sessions/${encodeURIComponent(session.session_id)}/turns?limit=100`,
				);
				const turns = await readJson<Page<TurnItem>>(
					turnsRes,
					"Không tải được hội thoại",
				);
				setMessages(turnsToMessages(turns.data));
				if (session.customer)
					void loadMemoryEvents(session.customer.customer_id);
				setSessionInitialized(true);
			} catch (e) {
				console.error(e);
				setStartError(
					e instanceof Error ? e.message : "Không khôi phục được phiên.",
				);
				setSessionInitialized(true);
			}
		})();
	}, [loadMemoryEvents, startSession, storageKey]);

	const sendMessage = useCallback(
		async (
			text: string,
			retryTurnId?: string,
			inputMode?: InputMode,
			audioUrl?: string,
		) => {
			const userMsg = text.trim();
			if (!userMsg) return;
			if (sessionStatus === "ending" || sessionStatus === "ended") return;

			setLastUserMessage(userMsg);
			const turnId = retryTurnId || newTurnId();
			lastTurnIdRef.current = turnId;
			lastInputModeRef.current = inputMode;
			lastAudioUrlRef.current = audioUrl;
			const assistantId = uid();

			setMessages((prev) => [
				...prev,
				{
					id: uid(),
					role: "user",
					text: userMsg,
					timestamp: Date.now(),
					audioUrl,
					asr: inputMode === "asr_transcript",
				},
				{ id: assistantId, role: "assistant", text: "", timestamp: Date.now() },
			]);
			setLoading(true);
			setStage(null);

			abortRef.current?.abort();
			const controller = new AbortController();
			abortRef.current = controller;

			const setAssistantText = (update: (current: string) => string) =>
				setMessages((prev) =>
					prev.map((m) =>
						m.id === assistantId ? { ...m, text: update(m.text) } : m,
					),
				);

			const ackId = uid();
			let ackTarget = "";
			let ackShown = 0;
			const setAckText = (visible: string) =>
				setMessages((prev) =>
					prev.some((m) => m.id === ackId)
						? prev.map((m) => (m.id === ackId ? { ...m, text: visible } : m))
						: prev.flatMap((m) =>
								m.id === assistantId
									? [{ id: ackId, role: "assistant" as const, text: visible, timestamp: Date.now() }, m]
									: [m],
							),
				);

			// Purely visual; backend TTFT/total latency are measured server-side.
			let target = "";
			let shown = 0;
			let revealStart = 0;
			const reveal = window.setInterval(() => {
				if (ackShown < ackTarget.length) {
					ackShown = Math.min(ackTarget.length, ackShown + REVEAL_CHARS_PER_TICK);
					setAckText(ackTarget.slice(0, ackShown));
					return;
				}
				if (shown >= target.length) return;
				// Time-based: throttled timers (background/occluded tabs) still finish within REVEAL_MAX_MS.
				revealStart ||= performance.now();
				const rate = Math.max(
					REVEAL_CHARS_PER_TICK / REVEAL_TICK_MS,
					target.length / REVEAL_MAX_MS,
				);
				const due = Math.ceil((performance.now() - revealStart) * rate);
				shown = Math.min(target.length, Math.max(shown + 1, due));
				const visible = target.slice(0, shown);
				setAssistantText(() => visible);
			}, REVEAL_TICK_MS);
			const revealDone = () =>
				new Promise<void>((resolve) => {
					const check = () => {
						if (controller.signal.aborted || (shown >= target.length && ackShown >= ackTarget.length)) resolve();
						else window.setTimeout(check, REVEAL_TICK_MS);
					};
					check();
				});

			try {
				let activeSessionId = sessionId;
				let activeCustomerId = customer?.customer_id ?? null;
				if (!activeSessionId) {
					const auto = connectionRef.current;
					const opened = await startSession(
						auto?.channel ?? channel,
						auto?.identity ?? null,
						{ resetUi: false },
					);
					if (!opened) {
						throw new Error(textRef.current.openFailed);
					}
					activeSessionId = opened.session_id;
					activeCustomerId = opened.customer?.customer_id ?? null;
				}

				const postTurn = (sid: string) =>
					fetch(`/api/sessions/${encodeURIComponent(sid)}/turns`, {
						method: "POST",
						headers: {
							"Content-Type": "application/json",
							Accept: "text/event-stream",
						},
						body: JSON.stringify({
							turn_id: turnId,
							message: userMsg,
							input_mode: inputMode ?? null,
							customer_id: activeCustomerId,
							metadata: connectionRef.current?.metadata ?? null,
						}),
						signal: controller.signal,
					});

				let res = await postTurn(activeSessionId);
				if (res.status === 404 || res.status === 409) {
					const body = await res.json().catch(() => null);
					const code =
						body && typeof body === "object" && "error" in body
							? (body as { error?: { code?: string } }).error?.code
							: undefined;
					if (
						code === "SESSION_ENDED" ||
						code === "SESSION_NOT_FOUND" ||
						res.status === 404
					) {
						writeStoredSession(storageKey, null);
						const auto = connectionRef.current;
						const opened = await startSession(
							auto?.channel ?? channel,
							auto?.identity ?? null,
							{ resetUi: false },
						);
						if (!opened) {
							throw new Error(
								apiErrorMessage(body, textRef.current.httpError(res.status)),
							);
						}
						activeSessionId = opened.session_id;
						activeCustomerId = opened.customer?.customer_id ?? null;
						res = await postTurn(activeSessionId);
					} else {
						throw new Error(
							apiErrorMessage(body, textRef.current.httpError(res.status)),
						);
					}
				}

				if (!res.ok) {
					const body = await res.json().catch(() => null);
					throw new Error(
						apiErrorMessage(body, textRef.current.httpError(res.status)),
					);
				}
				if (!res.body) throw new Error(textRef.current.noStream);

				const reader = res.body.getReader();
				const decoder = new TextDecoder();
				let buffer = "";
				let receivedText = false;

				const processEvent = (event: string) => {
					const data = event
						.split(/\r?\n/)
						.filter((line) => line.startsWith("data:"))
						.map((line) => line.slice(5).trimStart())
						.join("\n");
					if (!data) return;

					let payload: ChatStreamEvent;
					try {
						payload = JSON.parse(data);
					} catch {
						return;
					}

					switch (payload.type) {
						case "call_brief": {
							const next = payload.call_brief;
							setCallBrief((previous) => mergeBrief(previous, next));
							break;
						}
						case "status":
							setStage(payload.stage);
							break;
						case "ack":
							if (!ackTarget && payload.text) {
								ackTarget = payload.text;
								setAckText("");
							}
							break;
						case "token":
							receivedText = true;
							target += payload.delta;
							break;
						case "memory_event":
							setMemoryEvents((prev) => [payload.memory_event, ...prev]);
							break;
						case "response":
							receivedText = true;
							target = payload.reply;
							shown = Math.min(shown, target.length);
							if (payload.call_brief) {
								const next = payload.call_brief;
								setCallBrief((previous) => mergeBrief(previous, next));
							}
							// Follow the customer: a new topic replaces the old product, none clears it.
							setCurrentProductSku(payload.current_product_sku ?? null);
							break;
						case "error":
							throw new Error(payload.error.message);
						default:
							break;
					}
				};

				while (true) {
					const { done, value } = await reader.read();
					if (value) {
						buffer += decoder.decode(value, { stream: true });
					}
					if (done) {
						buffer += decoder.decode();
					}
					buffer = buffer.replace(/\r\n/g, "\n");
					let boundary = buffer.indexOf("\n\n");
					while (boundary >= 0) {
						processEvent(buffer.slice(0, boundary));
						buffer = buffer.slice(boundary + 2);
						boundary = buffer.indexOf("\n\n");
					}
					if (done) break;
				}
				if (buffer.trim()) processEvent(buffer);

				if (!receivedText) throw new Error(textRef.current.noAnswer);
				await revealDone();
			} catch (e) {
				window.clearInterval(reveal);
				if (ackTarget) setAckText(ackTarget);
				if ((e as Error).name === "AbortError") return;
				console.error(e);
				if (target) setAssistantText(() => target);
				setCallBrief((previous) =>
					previous
						? { ...previous, status: "error" }
						: {
								status: "error",
								has_history: false,
								current_need: "",
								recent_sessions: [],
								open_blockers: [],
								open_questions: [],
								suggested_next_action: "",
							},
				);
				const errorText =
					e instanceof Error ? e.message : textRef.current.apiError;
				setMessages((prev) =>
					prev.map((m) =>
						m.id === assistantId
							? {
									...m,
									isError: true,
									text: m.text
										? `${m.text}\n\n${textRef.current.interrupted(errorText)}`
										: textRef.current.apiErrorPrefix(errorText),
								}
							: m,
					),
				);
			} finally {
				window.clearInterval(reveal);
				setLoading(false);
			}
		},
		[channel, customer, sessionId, sessionStatus, startSession, storageKey],
	);

	const transcribeAndSend = useCallback(
		async (audio: Blob, filename: string) => {
			setTranscribing(true);
			const audioUrl = URL.createObjectURL(audio);
			audioUrlsRef.current.push(audioUrl);
			try {
				const form = new FormData();
				form.append("file", audio, filename);
				form.append("language", "vi");
				const res = await fetch("/api/transcriptions", {
					method: "POST",
					body: form,
				});
				const transcript = await readJson<TranscriptionResponse>(
					res,
					textRef.current.asrFailed,
				);
				await sendMessage(
					transcript.text,
					undefined,
					"asr_transcript",
					audioUrl,
				);
				return transcript;
			} catch (e) {
				const message =
					e instanceof Error ? e.message : `${textRef.current.asrFailed}.`;
				setMessages((prev) => [
					...prev,
					{
						id: uid(),
						role: "user",
						text: "",
						timestamp: Date.now(),
						audioUrl,
					},
					{
						id: uid(),
						role: "assistant",
						text: textRef.current.asrErrorPrefix(message),
						isError: true,
					},
				]);
				return null;
			} finally {
				setTranscribing(false);
			}
		},
		[sendMessage],
	);

	const endSession = useCallback(async () => {
		if (sessionStatus === "ending" || sessionStatus === "ended") return null;
		if (!sessionId) {
			const payload: EndSessionResult = {
				session_id: "",
				status: "empty_session",
				outcome: null,
				episode_written: false,
				working_events: 0,
				profile_facts_written: [],
				persistence_warning: null,
			};
			setEndResult(payload);
			setSessionStatus("ended");
			writeStoredSession(storageKey, null);
			return payload;
		}
		setSessionStatus("ending");
		setEndError("");
		const controller = new AbortController();
		const timeout = window.setTimeout(() => controller.abort(), 120000);
		try {
			const payload = await postSessionEnd(
				sessionId,
				{
					customerId: customer?.customer_id ?? null,
					metadata: connectionRef.current?.metadata ?? null,
				},
				{ signal: controller.signal },
			);
			if (payload.status !== "empty_session" && !END_OK.has(payload.status)) {
				throw new Error(
					payload.persistence_warning || textRef.current.notPersisted,
				);
			}
			setEndResult(payload);
			setSessionStatus("ended");
			writeStoredSession(storageKey, null);
			if (customer && payload.status !== "empty_session")
				void loadMemoryEvents(customer.customer_id);
			return payload;
		} catch (e) {
			const message = e instanceof Error ? e.message : textRef.current.endError;
			setEndError(message);
			setSessionStatus("error");
			return null;
		} finally {
			window.clearTimeout(timeout);
		}
	}, [customer, loadMemoryEvents, sessionId, sessionStatus, storageKey]);

	const startNewSession = useCallback(() => {
		abortRef.current?.abort();
		setMessages([]);
		setLastUserMessage("");
		lastTurnIdRef.current = null;
		setEndResult(null);
		setEndError("");
		setCallBrief(null);
		setCurrentProductSku(null);
		setMemoryEvents([]);
		setSessionId(null);
		writeStoredSession(storageKey, null);
		setSessionStatus("active");
		setLoading(false);
		setStartError("");
		const auto = connectionRef.current;
		if (auto) {
			setChannel(auto.channel);
			setCustomer(null);
			setIdentityStatus(null);
		} else {
			setCustomer(null);
			setIdentityStatus(null);
			setChannel("web_chat");
		}
		if (identifiesCustomer(auto)) {
			void startSession(auto.channel, auto.identity, { resetUi: false });
			return;
		}
		setSessionInitialized(true);
	}, [startSession, storageKey]);

	const clearChat = useCallback(() => {
		abortRef.current?.abort();
		setMessages([]);
		setLastUserMessage("");
		setLoading(false);
	}, []);

	const retryLast = useCallback(() => {
		if (lastUserMessage && !loading) {
			void sendMessage(
				lastUserMessage,
				lastTurnIdRef.current || undefined,
				lastInputModeRef.current,
				lastAudioUrlRef.current,
			);
		}
	}, [lastUserMessage, loading, sendMessage]);

	return {
		messages,
		loading,
		stage,
		lastUserMessage,
		sessionId,
		sessionReady,
		sessionInitialized,
		sessionStatus,
		endResult,
		endError,
		callBrief,
		currentProductSku,
		customer,
		identityStatus,
		channel,
		memoryEvents,
		transcribing,
		startError,
		startSession,
		sendMessage,
		transcribeAndSend,
		endSession,
		startNewSession,
		clearChat,
		retryLast,
	};
}
