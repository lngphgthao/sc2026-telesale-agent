import { createHmac, randomUUID } from "node:crypto";

export const runtime = "nodejs";

/** Map backend HTTP base URL to the ASR WebSocket path the browser opens. */
function defaultStreamUrl(backendHttpUrl: string): string {
	const url = new URL(backendHttpUrl);
	url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
	url.pathname = "/api/transcriptions/stream";
	url.search = "";
	url.hash = "";
	return url.toString();
}

export function POST() {
	const secret = process.env.BACKEND_INTERNAL_TOKEN?.trim();
	// Prefer an explicit public WS URL; otherwise derive from BACKEND_URL so Next
	// on :3000 never hands the browser a WS on the same host/port as itself.
	const backendHttp = (
		process.env.BACKEND_URL || "http://127.0.0.1:8000"
	).replace(/\/+$/, "");
	const url = new URL(
		process.env.ASR_PUBLIC_WS_URL || defaultStreamUrl(backendHttp),
	);
	if (secret) {
		const expiry = Math.floor(Date.now() / 1000) + 60;
		const payload = Buffer.from(`${expiry}:${randomUUID()}`).toString(
			"base64url",
		);
		const signature = createHmac("sha256", secret)
			.update(payload)
			.digest("hex");
		url.searchParams.set("ticket", `${payload}.${signature}`);
	}
	return Response.json({ url: url.toString() });
}
