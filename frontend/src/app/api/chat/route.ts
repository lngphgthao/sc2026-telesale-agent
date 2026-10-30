import type { NextRequest } from "next/server";
import { backendHeaders, backendUnavailable, backendUrl } from "@/lib/backend";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function POST(request: NextRequest) {
  let upstream: Response;

  try {
    upstream = await fetch(`${backendUrl}/api/chat`, {
      method: "POST",
      headers: backendHeaders({
        "Content-Type":
          request.headers.get("content-type") || "application/json",
        Accept: "text/event-stream",
      }),
      body: await request.text(),
      cache: "no-store",
    });
  } catch (error) {
    console.error("Chat backend request failed:", error);
    return backendUnavailable();
  }

  const headers = new Headers();
  const contentType = upstream.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  headers.set("Cache-Control", "no-cache, no-transform");
  headers.set("X-Accel-Buffering", "no");

  return new Response(upstream.body, {
    status: upstream.status,
    statusText: upstream.statusText,
    headers,
  });
}
