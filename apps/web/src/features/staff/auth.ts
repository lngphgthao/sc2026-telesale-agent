import { createHmac, scryptSync, timingSafeEqual } from "node:crypto";

/**
 * Staff sign-in, enforced by the Next.js server (proxy + server actions). The backend has no staff
 * auth yet, so this gates the staff pages, not the backend API itself (see apps/web/docs/auth-and-api-access.md).
 *
 * STAFF_ACCOUNTS   one account per ";": username|Display name|role|scrypt-salt-hex:scrypt-hash-hex
 *                  generate a hash with: node scripts/hash-password.mjs
 *
 * The session cookie is signed with a key derived from STAFF_ACCOUNTS (the password hashes never
 * leave the server), so no separate secret is needed. Editing STAFF_ACCOUNTS signs everyone out.
 */
export const STAFF_COOKIE = "sc.staff";
export const SESSION_TTL_S = 60 * 60 * 24 * 30;

export type Staff = { username: string; name: string; role: string };
type Account = Staff & { salt: Buffer; hash: Buffer };

function accounts(): Account[] {
	return (process.env.STAFF_ACCOUNTS ?? "")
		.split(";")
		.map((entry) => entry.trim())
		.filter(Boolean)
		.flatMap((entry) => {
			const [username, name, role, secret] = entry.split("|").map((part) => part.trim());
			const [salt, hash] = (secret ?? "").split(":");
			if (!username || !salt || !hash) return [];
			return [
				{
					username: username.toLowerCase(),
					name: name || username,
					role: role || "",
					salt: Buffer.from(salt, "hex"),
					hash: Buffer.from(hash, "hex"),
				},
			];
		});
}

/** Signing key: an HMAC of the account list, whose scrypt salts and hashes are server-only. */
function secret() {
	const list = accounts();
	if (list.length === 0) return null;
	const material = list.map((item) => `${item.username}:${item.salt.toString("hex")}:${item.hash.toString("hex")}`);
	return createHmac("sha256", "sc.staff-session").update(material.join(";")).digest("hex");
}

export function authConfigured() {
	return accounts().length > 0;
}

/** Checks a username/password pair; the hash is computed even for unknown users. */
export function verifyPassword(username: string, password: string): Staff | null {
	const account = accounts().find((item) => item.username === username.trim().toLowerCase());
	const salt = account?.salt ?? Buffer.alloc(16);
	const expected = account?.hash ?? Buffer.alloc(64);
	const actual = scryptSync(password, salt, expected.length);
	if (!account || !timingSafeEqual(actual, expected)) return null;
	return { username: account.username, name: account.name, role: account.role };
}

const sign = (payload: string, key: string) =>
	createHmac("sha256", key).update(payload).digest("base64url");

/** Cookie value: base64url(username.expiry).signature */
export function createSessionToken(username: string) {
	const key = secret();
	if (!key) throw new Error("STAFF_ACCOUNTS is not set");
	const payload = Buffer.from(`${username}.${Math.floor(Date.now() / 1000) + SESSION_TTL_S}`).toString(
		"base64url",
	);
	return `${payload}.${sign(payload, key)}`;
}

/** The signed-in staff member for a cookie value, or null when missing, forged, expired or removed. */
export function readSession(token: string | undefined): Staff | null {
	const key = secret();
	if (!key || !token) return null;
	const [payload, signature] = token.split(".");
	if (!payload || !signature) return null;
	const expected = Buffer.from(sign(payload, key));
	const given = Buffer.from(signature);
	if (expected.length !== given.length || !timingSafeEqual(expected, given)) return null;
	const [username, expiry] = Buffer.from(payload, "base64url").toString().split(".");
	if (!username || Number(expiry) < Date.now() / 1000) return null;
	const account = accounts().find((item) => item.username === username);
	return account ? { username: account.username, name: account.name, role: account.role } : null;
}

/** Only same-site paths are allowed as a post-login destination. */
export function safeNext(value: unknown) {
	return typeof value === "string" && value.startsWith("/") && !value.startsWith("//")
		? value
		: "/staff";
}
