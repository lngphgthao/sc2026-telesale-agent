import type { NextRequest } from "next/server";
import { backendHeaders, backendUnavailable, backendUrl } from "@/lib/backend";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const ALLOWED_ROOTS = new Set([
  "sessions",
  "customers",
  "products",
  "promotions",
  "policies",
  "knowledge-gaps",
  "transcriptions",
]);

type Context = { params: Promise<{ path: string[] }> };

// Opening a session rebuilds the call brief. Turns, session end, and ASR are slow too.
function timeoutMs(path: string[], method: string) {
  const slow =
    path[0] === "transcriptions" ||
    (method === "POST" && path[0] === "sessions");
  return slow ? 120000 : 20000;
}

async function proxy(request: NextRequest, context: Context, method: "GET" | "POST") {
  const { path } = await context.params;
  if (!path.length || !ALLOWED_ROOTS.has(path[0])) {
    return Response.json(
      { error: { code: "NOT_FOUND", message: "Not found.", details: {} } },
      { status: 404 },
    );
  }
  const target = `${backendUrl}/api/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`;
  const forwarded: Record<string, string> = {};
  for (const name of ["content-type", "accept"]) {
    const value = request.headers.get(name);
    if (value) forwarded[name] = value;
  }
  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method,
      headers: backendHeaders(forwarded),
      body: method === "POST" ? await request.arrayBuffer() : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs(path, method)),
    });
  } catch (error) {
    console.error(`Backend request failed: ${method} /api/${path.join("/")}`, error);
    return backendUnavailable();
  }
  const contentType = upstream.headers.get("content-type") || "application/json";
  if (contentType.startsWith("text/event-stream")) {
    return new Response(upstream.body, {
      status: upstream.status,
      headers: {
        "Content-Type": contentType,
        "Cache-Control": "no-cache, no-transform",
        "X-Accel-Buffering": "no",
      },
    });
  }
  try {
    return new Response(await upstream.arrayBuffer(), {
      status: upstream.status,
      headers: {
        "Content-Type": contentType,
        ...(path[0] === "knowledge-gaps" ? { "Cache-Control": "no-store" } : {}),
        ...(upstream.headers.has("retry-after") ? { "Retry-After": upstream.headers.get("retry-after") as string } : {}),
      },
    });
  } catch (error) {
    console.error(`Backend response failed: ${method} /api/${path.join("/")}`, error);
    return backendUnavailable();
  }
}

export function GET(request: NextRequest, context: Context) {
  return proxy(request, context, "GET");
}

export function POST(request: NextRequest, context: Context) {
  return proxy(request, context, "POST");
}
