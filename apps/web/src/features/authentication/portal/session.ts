import {
	CUSTOMER_CHANNELS,
	LOGIN_CUSTOMER_CHANNELS,
	type CustomerChannel,
	type CustomerSession,
	type LoginCustomerChannel,
} from "./types";

const STORAGE_KEY = "sc2026.customerSession";

let memorySession: CustomerSession | null = null;

function isChannel(value: unknown): value is CustomerChannel {
	return (
		typeof value === "string" &&
		(CUSTOMER_CHANNELS as readonly string[]).includes(value)
	);
}

export type LoginError = "channel" | "missing" | "phone" | "unknown" | "unavailable";

export async function checkKnownCustomer(
	channel: LoginCustomerChannel,
	identity: string,
): Promise<"found" | "unknown" | "unavailable"> {
	try {
		const response = await fetch("/api/customers/lookup", {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({ channel, identity }),
		});
		if (!response.ok) return "unavailable";
		const body = (await response.json()) as { found?: boolean };
		return body.found === true ? "found" : "unknown";
	} catch {
		return "unavailable";
	}
}

export function validateCustomerLogin(input: {
	channel: LoginCustomerChannel | null;
	name: string;
	identity: string;
}): LoginError | null {
	if (!input.channel) return "channel";
	if (
		!(LOGIN_CUSTOMER_CHANNELS as readonly string[]).includes(input.channel)
	) {
		return "channel";
	}
	const name = input.name.trim();
	const identity = input.identity.trim();
	if (!name || !identity) return "missing";
	if (input.channel === "Phone") {
		const digits = identity.replace(/\D/g, "");
		const looksLikePhone = /^\+?[\d\s().-]+$/.test(identity);
		if (!looksLikePhone || digits.length < 9 || digits.length > 15) return "phone";
	}
	return null;
}

export function ensureGuestSession(displayName = "Khách"): CustomerSession {
	const existing = loadCustomerSession();
	if (existing?.channel === "Guest") return existing;
	const identity =
		typeof crypto !== "undefined" && "randomUUID" in crypto
			? crypto.randomUUID()
			: `guest-${Date.now().toString(36)}`;
	const session: CustomerSession = {
		name: displayName,
		channel: "Guest",
		identity,
	};
	saveCustomerSession(session);
	return session;
}

export function saveCustomerSession(session: CustomerSession) {
	memorySession = session;
	try {
		sessionStorage.setItem(STORAGE_KEY, JSON.stringify(session));
	} catch {
	}
}

export function loadCustomerSession(): CustomerSession | null {
	if (memorySession) return memorySession;
	try {
		const raw = sessionStorage.getItem(STORAGE_KEY);
		if (!raw) return null;
		const parsed: unknown = JSON.parse(raw);
		if (!parsed || typeof parsed !== "object") return null;
		const record = parsed as { name?: unknown; channel?: unknown; identity?: unknown };
		if (
			typeof record.name !== "string" ||
			!record.name.trim() ||
			typeof record.identity !== "string" ||
			!record.identity.trim() ||
			!isChannel(record.channel)
		) {
			return null;
		}
		memorySession = {
			name: record.name.trim(),
			channel: record.channel,
			identity: record.identity.trim(),
		};
		return memorySession;
	} catch {
		return null;
	}
}

export function clearCustomerSession() {
	memorySession = null;
	try {
		sessionStorage.removeItem(STORAGE_KEY);
	} catch {
	}
}
