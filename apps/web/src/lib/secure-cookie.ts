/**
 * Whether the browser reached us over HTTPS, directly or through a TLS-terminating proxy.
 *
 * Cookies get the `Secure` flag only then. Browsers silently drop a Secure cookie that arrives over
 * plain HTTP (for example the team's Tailscale address `http://100.x.y.z:3000`), which would break
 * staff sign-in and the customer chat session even though the server answered 200.
 */
export function isHttps(headers: { get(name: string): string | null }) {
	const forwarded = headers.get("x-forwarded-proto")?.split(",")[0]?.trim();
	if (forwarded) return forwarded === "https";
	try {
		return new URL(headers.get("origin") ?? "").protocol === "https:";
	} catch {
		return false;
	}
}
