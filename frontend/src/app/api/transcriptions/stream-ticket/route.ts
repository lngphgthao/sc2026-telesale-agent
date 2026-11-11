import { createHmac, randomUUID } from "node:crypto";
import { NextRequest } from "next/server";

export const runtime = "nodejs";

export function POST(request: NextRequest) {
  const secret = process.env.BACKEND_INTERNAL_TOKEN?.trim();
  const defaultUrl = `${request.nextUrl.protocol === "https:" ? "wss" : "ws"}://${request.nextUrl.hostname}:8000/api/transcriptions/stream`;
  const url = new URL(process.env.ASR_PUBLIC_WS_URL || defaultUrl);
  if (secret) {
    const expiry = Math.floor(Date.now() / 1000) + 60;
    const payload = Buffer.from(`${expiry}:${randomUUID()}`).toString("base64url");
    const signature = createHmac("sha256", secret).update(payload).digest("hex");
    url.searchParams.set("ticket", `${payload}.${signature}`);
  }
  return Response.json({ url: url.toString() });
}
