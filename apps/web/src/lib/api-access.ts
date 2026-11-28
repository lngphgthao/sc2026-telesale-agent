import { createHmac, randomBytes, timingSafeEqual } from "node:crypto";

/**
 * Who may call which /api route through the Next.js proxy.
 *
 * - Signed-in staff (sc.staff cookie): every route.
 * - Everyone else (customer portal, /shop):
 *   - read the public catalog (products, promotions, policies);
 *   - open a chat session and get speech-to-text;
 *   - read or continue only sessions this browser opened, and read only those sessions' customer.
 *     The proxy records them in a signed httpOnly cookie (sc.chat) when POST /sessions succeeds.
 */
export const CHAT_COOKIE = "sc.chat";
export const CHAT_TTL_S = 60 * 60 * 24 * 7;
const MAX_SESSIONS = 8;

/** Sessions this browser opened, each with the customer the backend resolved for it. */
export type ChatGrant = { sessions: Array<[sessionId: string, customerId: string | null]> };

type GlobalWithKey = typeof globalThis & { __scChatKey?: string };

/** Signing key: derived from server-only secrets, or random per server process when none is set. */
function key() {
	const material = `${process.env.BACKEND_INTERNAL_TOKEN ?? ""}|${process.env.STAFF_ACCOUNTS ?? ""}`;
	if (material !== "|") return createHmac("sha256", "sc.chat-grant").update(material).digest("hex");
	const store = globalThis as GlobalWithKey;
	store.__scChatKey ??= randomBytes(32).toString("hex");
	return store.__scChatKey;
}

const sign = (payload: string) => createHmac("sha256", key()).update(payload).digest("base64url");

export function readGrant(token: string | undefined): ChatGrant {
	const empty: ChatGrant = { sessions: [] };
	if (!token) return empty;
	const [payload, signature] = token.split(".");
	if (!payload || !signature) return empty;
	const expected = Buffer.from(sign(payload));
	const given = Buffer.from(signature);
	if (expected.length !== given.length || !timingSafeEqual(expected, given)) return empty;
	try {
		const data = JSON.parse(Buffer.from(payload, "base64url").toString()) as { s?: unknown; e?: unknown };
		if (typeof data.e !== "number" || data.e < Date.now() / 1000 || !Array.isArray(data.s)) return empty;
		const sessions = data.s.filter(
			(item): item is [string, string | null] =>
				Array.isArray(item) &&
				typeof item[0] === "string" &&
				(typeof item[1] === "string" || item[1] === null),
		);
		return { sessions };
	} catch {
		return empty;
	}
}

/** The grant with one more session; the oldest drop off past MAX_SESSIONS. */
export function grantToken(grant: ChatGrant, sessionId: string, customerId: string | null) {
	const sessions = [
		...grant.sessions.filter(([id]) => id !== sessionId),
		[sessionId, customerId] as [string, string | null],
	].slice(-MAX_SESSIONS);
	const payload = Buffer.from(
		JSON.stringify({ s: sessions, e: Math.floor(Date.now() / 1000) + CHAT_TTL_S }),
	).toString("base64url");
	return `${payload}.${sign(payload)}`;
}

const PUBLIC_READ = new Set(["products", "promotions", "policies"]);

export type Access = "allow" | "open-session" | "denied" | "not-found";

/** Access for a caller without a staff session. */
export function customerAccess(path: string[], method: string, grant: ChatGrant): Access {
	const [root, id, sub, ...rest] = path;
	if (method === "GET" && PUBLIC_READ.has(root)) return "allow";
	// The customer sign-in form checks only whether an identity is already known.
	if (method === "POST" && root === "customers" && id === "lookup" && !sub) return "allow";
	if (method === "POST" && root === "transcriptions" && !id) return "allow";
	if (root === "sessions") {
		if (!id) return method === "POST" ? "open-session" : "denied";
		if (rest.length || (sub && sub !== "turns" && sub !== "end")) return "denied";
		if (sub === "end" && method !== "POST") return "denied";
		if (!sub && method !== "GET") return "denied";
		return grant.sessions.some(([sessionId]) => sessionId === id) ? "allow" : "not-found";
	}
	if (root === "customers" && id && method === "GET") {
		if (rest.length || (sub && sub !== "memory-events")) return "denied";
		return grant.sessions.some(([, customerId]) => customerId === id) ? "allow" : "not-found";
	}
	return "denied";
}
