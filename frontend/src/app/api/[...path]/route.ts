import type { NextRequest } from "next/server";
import { backendHeaders, backendUnavailable, backendUrl } from "@/lib/backend";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// /api/chat* has its own handlers; only these backend resources are proxied here.
const ALLOWED_ROOTS = new Set(["sessions", "customers", "products", "transcriptions"]);

type Context = { params: Promise<{ path: string[] }> };

async function proxy(request: NextRequest, context: Context, method: "GET" | "POST") {
  const { path } = await context.params;
  if (!path.length || !ALLOWED_ROOTS.has(path[0])) {
    return Response.json(
      { error: { code: "NOT_FOUND", message: "Not found." } },
      { status: 404 },
    );
  }
  const target = `${backendUrl}/api/${path.map(encodeURIComponent).join("/")}${new URL(request.url).search}`;
  const contentType = request.headers.get("content-type");
  try {
    const upstream = await fetch(target, {
      method,
      headers: backendHeaders(contentType ? { "Content-Type": contentType } : {}),
      body: method === "POST" ? await request.arrayBuffer() : undefined,
      cache: "no-store",
      // ASR on CPU can take a while; reads should be fast.
      signal: AbortSignal.timeout(path[0] === "transcriptions" ? 120000 : 20000),
    });
    return new Response(await upstream.arrayBuffer(), {
      status: upstream.status,
      headers: { "Content-Type": upstream.headers.get("content-type") || "application/json" },
    });
  } catch (error) {
    console.error(`Backend request failed: ${method} /api/${path.join("/")}`, error);
    return backendUnavailable();
  }
}

export function GET(request: NextRequest, context: Context) {
  return proxy(request, context, "GET");
}

export function POST(request: NextRequest, context: Context) {
  return proxy(request, context, "POST");
}
