"use client";

import { useCallback, useEffect, useRef, useState } from "react";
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

export type ChatConnection = {
	scope?: string;
	channel?: string;
	metadata?: Record<string, string>;
};

export function chatSessionStorageKey(scope?: string, customerId?: string) {
	if (scope) return `${SESSION_STORAGE_KEY}:${scope}`;
	if (customerId) return `${SESSION_STORAGE_KEY}:${customerId}`;
	return SESSION_STORAGE_KEY;
}

function isValidSessionId(value: string | null): value is string {
	if (!value) return false;
	const trimmed = value.trim();
	if (trimmed.length < 7 || trimmed.length > 128) return false;
	return /^[A-Za-z0-9_-]+$/.test(trimmed);
}

export function useChatStream(connection?: ChatConnection) {
	const connectionRef = useRef(connection);
	connectionRef.current = connection;
	const scope = connection?.scope ?? "";
	const [messages, setMessages] = useState<Message[]>([]);
	const [loading, setLoading] = useState(false);
	const [callBrief, setCallBrief] = useState<CallBriefSummary | null>(null);
	const [lastUserMessage, setLastUserMessage] = useState("");
	// Null on first render so server and client produce identical HTML.
	const [sessionId, setSessionId] = useState<string | null>(null);
	const [customerId, setCustomerId] = useState("");
	const sessionReady = sessionId !== null;
	const [sessionStatus, setSessionStatus] = useState<SessionStatus>("active");
	const [endResult, setEndResult] = useState<EndSessionResult | null>(null);
	const [endError, setEndError] = useState("");
	const [customer, setCustomer] = useState<CustomerSummary | null>(null);
	const [identityStatus, setIdentityStatus] = useState<IdentityStatus | null>(
		null,
	);
	const [channel, setChannel] = useState<Channel>("web_chat");
	const [identity, setIdentity] = useState<Identity | null>(null);
	const [memoryEvents, setMemoryEvents] = useState<MemoryEvent[]>([]);
	const [transcribing, setTranscribing] = useState(false);
	const [startError, setStartError] = useState("");
	const abortRef = useRef<AbortController | null>(null);
	const lastTurnIdRef = useRef<string | null>(null);
	const lastInputModeRef = useRef<InputMode | undefined>(undefined);

	const loadMemoryEvents = useCallback(
		async (customerId: string) => {
			try {
				const params = new URLSearchParams(window.location.search);
				const selectedCustomerId = params.get("customer_id")?.trim() ?? "";
				setCustomerId(selectedCustomerId);
				const storageKey = chatSessionStorageKey(scope, selectedCustomerId);
				const stored = window.sessionStorage.getItem(storageKey);
				if (isValidSessionId(stored)) {
					setSessionId(stored);
					return;
				}
			} catch {
				// Storage unavailable: fall through to in-memory ID.
			}
			const nextId = newSessionId();
			setSessionId(nextId);
			try {
				const selectedCustomerId =
					new URLSearchParams(window.location.search)
						.get("customer_id")
						?.trim() ?? "";
				window.sessionStorage.setItem(
					chatSessionStorageKey(scope, selectedCustomerId),
					nextId,
				);
			} catch {
				// Ignore storage errors; session still works in memory.
			}
		},
		[scope],
	);

	const rememberSession = useCallback(
		(id: string, nextChannel: Channel, nextIdentity: Identity | null) => {
			setSessionId(id);
			writeStoredSession({
				sessionId: id,
				channel: nextChannel,
				identity: nextIdentity,
			});
		},
		[],
	);

	// Client-only: restore the current session (brief + transcript) after refresh.
	useEffect(() => {
		const stored = readStoredSession();
		if (!stored) {
			setSessionInitialized(true);
			return;
		}
		(async () => {
			try {
				const res = await fetch(
					`/api/sessions/${encodeURIComponent(stored.sessionId)}`,
				);
				if (res.status === 404) {
					writeStoredSession(null);
					return;
				}
				const session = await readJson<SessionResponse>(
					res,
					"Không khôi phục được phiên",
				);
				if (session.status === "ended") {
					writeStoredSession(null);
					return;
				}
				setSessionId(session.session_id);
				setChannel(stored.channel);
				setIdentity(stored.identity);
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
			} catch (e) {
				console.error(e);
			} finally {
				setSessionInitialized(true);
			}
		})();
	}, [loadMemoryEvents]);

	const startSession = useCallback(
		async (nextChannel: Channel, nextIdentity: Identity | null) => {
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
					"Không mở được phiên",
				);
				setChannel(nextChannel);
				setIdentity(nextIdentity);
				setCustomer(session.customer);
				setIdentityStatus(session.identity_status);
				setCallBrief(session.call_brief);
				setMessages([]);
				setMemoryEvents([]);
				setSessionStatus("active");
				rememberSession(session.session_id, nextChannel, nextIdentity);
				if (session.customer)
					void loadMemoryEvents(session.customer.customer_id);
				return session;
			} catch (e) {
				setStartError(e instanceof Error ? e.message : "Không mở được phiên.");
				return null;
			}
		},
		[loadMemoryEvents, rememberSession],
	);

	const sendMessage = useCallback(
		async (text: string, retryTurnId?: string, inputMode?: InputMode) => {
			const userMsg = text.trim();
			if (!userMsg) return;
			if (sessionStatus === "ending" || sessionStatus === "ended") return;

			setLastUserMessage(userMsg);
			const turnId = retryTurnId || newTurnId();
			lastTurnIdRef.current = turnId;
			lastInputModeRef.current = inputMode;
			setCallBrief((previous) => ({
				status: "loading",
				has_history: previous?.has_history ?? false,
				current_need: userMsg,
				recent_sessions: previous?.recent_sessions ?? [],
				open_blockers: previous?.open_blockers ?? [],
				open_questions: previous?.open_questions ?? [],
				suggested_next_action: previous?.suggested_next_action ?? "",
			}));
			const assistantId = uid();

			setMessages((prev) => [
				...prev,
				{ id: uid(), role: "user", text: userMsg, timestamp: Date.now() },
				{ id: assistantId, role: "assistant", text: "", timestamp: Date.now() },
			]);
			setLoading(true);

			abortRef.current?.abort();
			const controller = new AbortController();
			abortRef.current = controller;

			const setAssistantText = (update: (current: string) => string) =>
				setMessages((prev) =>
					prev.map((m) =>
						m.id === assistantId ? { ...m, text: update(m.text) } : m,
					),
				);

			try {
				const res = await fetch("/api/chat", {
					method: "POST",
					headers: { "Content-Type": "application/json" },
					body: JSON.stringify({
						customer_id: customerId,
						session_id: sessionId,
						turn_id: turnId,
						message: userMsg,
						channel,
						metadata: identity,
						input_mode: inputMode ?? null,
						stream: true,
						...(connectionRef.current?.channel
							? { channel: connectionRef.current.channel }
							: {}),
						...(connectionRef.current?.metadata
							? { metadata: connectionRef.current.metadata }
							: {}),
					}),
					signal: controller.signal,
				});

				if (!res.ok) {
					const body = await res.json().catch(() => null);
					throw new Error(
						apiErrorMessage(body, `Chat API returned HTTP ${res.status}`),
					);
				}
				if (!res.body) throw new Error("Chat API response has no stream body.");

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
						case "session":
							rememberSession(payload.session_id, channel, identity);
							break;
						case "call_brief":
							setCallBrief(payload.call_brief ?? null);
							break;
						case "token":
							receivedText = true;
							setAssistantText((current) => current + payload.delta);
							break;
						case "memory_event":
							setMemoryEvents((prev) => [payload.memory_event, ...prev]);
							break;
						case "response":
							receivedText = true;
							setAssistantText(() => payload.text);
							if (payload.session_id)
								rememberSession(payload.session_id, channel, identity);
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

				if (!receivedText)
					throw new Error("Chat API stream returned no answer.");
			} catch (e) {
				if ((e as Error).name === "AbortError") return;
				console.error(e);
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
				const errorText = e instanceof Error ? e.message : "Lỗi khi gọi API.";
				setMessages((prev) =>
					prev.map((m) =>
						m.id === assistantId
							? {
									...m,
									isError: true,
									text: m.text
										? `${m.text}\n\n[Phản hồi bị gián đoạn: ${errorText}]`
										: `Lỗi khi gọi API: ${errorText}`,
								}
							: m,
					),
				);
			} finally {
				setLoading(false);
			}
		},
		[sessionId, sessionStatus, customerId],
	);

	const endSession = useCallback(async () => {
		if (!sessionId || sessionStatus === "ending" || sessionStatus === "ended")
			return null;
		setSessionStatus("ending");
		setEndError("");
		const controller = new AbortController();
		const timeout = window.setTimeout(() => controller.abort(), 30000);
		try {
			const res = await fetch("/api/chat/end-session", {
				method: "POST",
				headers: { "Content-Type": "application/json" },
				body: JSON.stringify({
					session_id: sessionId,
					customer_id: customerId || "anonymous",
					...(connectionRef.current?.metadata
						? { metadata: connectionRef.current.metadata }
						: {}),
				}),
				signal: controller.signal,
			});
			const payload = await readJson<EndSessionResult>(
				res,
				"Không thể kết thúc phiên",
			);
			// Only report success after backend confirms persistence.
			if (!payload.finalized && !payload.empty_session) {
				throw new Error("Backend chưa xác nhận lưu phiên.");
			}
			setEndResult(payload);
			setSessionStatus("ended");
			const customerId = payload.customer_id || customer?.customer_id;
			if (customerId) void loadMemoryEvents(customerId);
			return payload;
		} catch (e) {
			const message =
				e instanceof Error ? e.message : "Lỗi khi kết thúc phiên.";
			setEndError(message);
			setSessionStatus("error");
			return null;
		} finally {
			window.clearTimeout(timeout);
		}
	}, [sessionId, sessionStatus, customerId]);

	const startNewSession = useCallback(() => {
		abortRef.current?.abort();
		setMessages([]);
		setLastUserMessage("");
		lastTurnIdRef.current = null;
		setEndResult(null);
		setEndError("");
		setCallBrief(null);
		const nextId = newSessionId();
		setSessionId(nextId);
		try {
			window.sessionStorage.setItem(
				chatSessionStorageKey(connectionRef.current?.scope, customerId),
				nextId,
			);
		} catch {
			// Ignore storage errors; session still works in memory.
		}
		setSessionStatus("active");
		setLoading(false);
	}, [customerId]);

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
			);
		}
	}, [lastUserMessage, loading, sendMessage]);

	return {
		messages,
		loading,
		lastUserMessage,
		sessionId,
		sessionReady,
		sessionInitialized,
		sessionStatus,
		endResult,
		endError,
		callBrief,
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
