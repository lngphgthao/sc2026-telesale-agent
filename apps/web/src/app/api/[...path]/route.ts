import type { NextRequest } from "next/server";
import { STAFF_COOKIE, readSession } from "@/features/authentication/auth";
import { CHAT_COOKIE, CHAT_TTL_S, customerAccess, grantToken, readGrant } from "@/lib/api/api-access";
import { backendHeaders, backendUnavailable, backendUrl } from "@/lib/api/backend";
import { isHttps } from "@/lib/secure-cookie";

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
  const staff = readSession(request.cookies.get(STAFF_COOKIE)?.value);
  const grant = readGrant(request.cookies.get(CHAT_COOKIE)?.value);
  const access = staff ? "allow" : customerAccess(path, method, grant);
  if (access === "denied") {
    return Response.json(
      { error: { code: "UNAUTHORIZED", message: "Staff sign-in required.", details: {} } },
      { status: 401 },
    );
  }
  if (access === "not-found") {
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
  // The reviewer of a knowledge gap is the signed-in account, never a value the browser sends.
  if (staff) forwarded["x-staff-user"] = encodeURIComponent(staff.username);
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
    let body: ArrayBuffer | string = await upstream.arrayBuffer();
    // Agent-only policy documents (telesale playbook, changelog) are for staff, not shoppers.
    if (!staff && upstream.ok && path[0] === "policies" && contentType.includes("json")) {
      const visible = customerPolicies(body, path.length > 1);
      if (visible === null) {
        return Response.json(
          { error: { code: "POLICY_NOT_FOUND", message: "Policy not found.", details: {} } },
          { status: 404 },
        );
      }
      body = visible;
    }
    const headers = new Headers({ "Content-Type": contentType });
    if (path[0] === "knowledge-gaps") headers.set("Cache-Control", "no-store");
    const retryAfter = upstream.headers.get("retry-after");
    if (retryAfter) headers.set("Retry-After", retryAfter);
    // Customers may later read only the sessions they opened here, and those sessions' customer.
    const recordsSession =
      !staff && upstream.ok && path[0] === "sessions" && path.length <= 2 && contentType.includes("json");
    if (recordsSession) {
      const token = grantFor(grant, body);
      if (token) headers.append("Set-Cookie", chatCookie(token, isHttps(request.headers) || request.nextUrl.protocol === "https:"));
    }
    return new Response(body, { status: upstream.status, headers });
  } catch (error) {
    console.error(`Backend response failed: ${method} /api/${path.join("/")}`, error);
    return backendUnavailable();
  }
}

/** Keeps customer-visible policies only: filters a list page, or returns null for a hidden document. */
function customerPolicies(body: ArrayBuffer, detail: boolean): string | null {
  type Policy = { visibility?: string };
  const forCustomers = (policy: Policy) => policy.visibility === "customer";
  try {
    const data = JSON.parse(new TextDecoder().decode(body)) as Policy & { data?: Policy[] };
    if (detail) return forCustomers(data) ? JSON.stringify(data) : null;
    return JSON.stringify({ ...data, data: (data.data ?? []).filter(forCustomers) });
  } catch {
    return null;
  }
}

function grantFor(grant: ReturnType<typeof readGrant>, body: ArrayBuffer | string) {
  try {
    const session = JSON.parse(typeof body === "string" ? body : new TextDecoder().decode(body)) as {
      session_id?: unknown;
      customer?: { customer_id?: unknown } | null;
    };
    if (typeof session.session_id !== "string") return null;
    const customerId = typeof session.customer?.customer_id === "string" ? session.customer.customer_id : null;
    return grantToken(grant, session.session_id, customerId);
  } catch {
    return null;
  }
}

function chatCookie(token: string, https: boolean) {
  const secure = https ? "; Secure" : "";
  return `${CHAT_COOKIE}=${token}; Path=/api; Max-Age=${CHAT_TTL_S}; HttpOnly; SameSite=Lax${secure}`;
}

export function GET(request: NextRequest, context: Context) {
  return proxy(request, context, "GET");
}

export function POST(request: NextRequest, context: Context) {
  return proxy(request, context, "POST");
}
