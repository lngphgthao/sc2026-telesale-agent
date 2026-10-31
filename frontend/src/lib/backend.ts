// Server-only helpers for the Next.js API proxy to FastAPI.

export const backendUrl = (
  process.env.BACKEND_URL || "http://127.0.0.1:8000"
).replace(/\/+$/, "");

export function backendHeaders(extra: Record<string, string> = {}): Record<string, string> {
  const token = process.env.BACKEND_INTERNAL_TOKEN?.trim();
  return token ? { ...extra, "X-Internal-Token": token } : { ...extra };
}

export function backendUnavailable() {
  return Response.json(
    { error: { code: "UPSTREAM_UNAVAILABLE", message: "Could not connect to the backend.", details: {} } },
    { status: 502 },
  );
}
