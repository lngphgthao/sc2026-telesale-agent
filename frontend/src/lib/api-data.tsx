"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Icon, type IconName } from "@/lib/icons";
import { apiErrorMessage, type EndSessionResult, type Page } from "@/types/api";

export async function fetchJson<T>(
	url: string,
	init?: RequestInit,
): Promise<T> {
	const res = await fetch(url, { cache: "no-store", ...init });
	const body = await res.json().catch(() => null);
	if (!res.ok) throw new Error(apiErrorMessage(body, `HTTP ${res.status}`));
	return body as T;
}

/** Kết thúc phiên. ``metadata`` chỉ có ở cổng khách; workspace gửi ``customerId``. */
export async function postSessionEnd(
	sessionId: string,
	body: {
		customerId?: string | null;
		metadata?: Record<string, unknown> | null;
	},
	init?: RequestInit,
): Promise<EndSessionResult> {
	return fetchJson<EndSessionResult>(
		`/api/sessions/${encodeURIComponent(sessionId)}/end`,
		{
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify({
				customer_id: body.customerId ?? null,
				metadata: body.metadata ?? null,
			}),
			signal: init?.signal,
		},
	);
}

function withCursor(url: string, cursor: string) {
	return `${url}${url.includes("?") ? "&" : "?"}cursor=${encodeURIComponent(cursor)}`;
}

// Shared GET cache: views show the last response instantly on remount, then revalidate.
const CACHE_LIMIT = 200;
const MOUNT_MAX_AGE_MS = 2000;
const responseCache = new Map<string, { body: unknown; at: number }>();
const inFlight = new Map<string, Promise<unknown>>();

function peekCached<T>(url: string | null): T | undefined {
	return url ? (responseCache.get(url)?.body as T | undefined) : undefined;
}

/** GET ``url``; reuses a response younger than ``maxAgeMs`` and joins an identical request in flight. */
export function getCached<T>(url: string, maxAgeMs = 0): Promise<T> {
	const hit = responseCache.get(url);
	if (hit && Date.now() - hit.at < maxAgeMs) return Promise.resolve(hit.body as T);
	const pending = inFlight.get(url);
	if (pending) return pending as Promise<T>;
	const request = fetchJson<T>(url)
		.then((body) => {
			responseCache.delete(url);
			if (responseCache.size >= CACHE_LIMIT) {
				const oldest = responseCache.keys().next().value;
				if (oldest !== undefined) responseCache.delete(oldest);
			}
			responseCache.set(url, { body, at: Date.now() });
			return body;
		})
		.finally(() => inFlight.delete(url));
	inFlight.set(url, request);
	return request;
}

/** Silently refetch ``url`` every ``pollMs`` while the tab is visible (no loading state). */
function usePoll<T>(
	url: string | null,
	pollMs: number | undefined,
	apply: (body: T) => void,
) {
	const applyRef = useRef(apply);
	applyRef.current = apply;
	useEffect(() => {
		if (!url || !pollMs) return;
		let active = true;
		let busy = false;
		const timer = window.setInterval(() => {
			if (document.hidden || busy) return;
			busy = true;
			// Another hook polling the same URL may have just refreshed it.
			getCached<T>(url, pollMs * 0.8)
				.then((body) => {
					if (active) applyRef.current(body);
				})
				.catch(() => {
					// Keep the last good data; the next tick retries.
				})
				.finally(() => {
					busy = false;
				});
		}, pollMs);
		return () => {
			active = false;
			window.clearInterval(timer);
		};
	}, [url, pollMs]);
}

/** Loads ``url`` on mount/change from cache first; ``reload`` always goes to the network. */
function useCachedGet<T>(url: string | null, apply: (body: T | null) => void) {
	const applyRef = useRef(apply);
	applyRef.current = apply;
	const [loading, setLoading] = useState(() => Boolean(url) && peekCached(url) === undefined);
	const [error, setError] = useState("");
	const [version, setVersion] = useState(0);
	const forceRef = useRef(false);

	useEffect(() => {
		if (!url) {
			applyRef.current(null);
			setLoading(false);
			return;
		}
		const cached = peekCached<T>(url);
		applyRef.current(cached ?? null);
		setLoading(cached === undefined);
		setError("");
		const maxAge = forceRef.current ? 0 : MOUNT_MAX_AGE_MS;
		forceRef.current = false;
		let active = true;
		getCached<T>(url, maxAge)
			.then((body) => {
				if (active) applyRef.current(body);
			})
			.catch((e: unknown) => {
				if (active) setError(e instanceof Error ? e.message : "Request failed");
			})
			.finally(() => {
				if (active) setLoading(false);
			});
		return () => {
			active = false;
		};
	}, [url, version]);

	const reload = useCallback(() => {
		forceRef.current = true;
		setVersion((v) => v + 1);
	}, []);
	return { loading, error, setError, reload };
}

/** One cursor-paged list endpoint; ``reload`` refetches from the first page. */
export function useApiPage<T>(url: string | null, pollMs?: number) {
	const initial = peekCached<Page<T>>(url);
	const [items, setItems] = useState<T[]>(initial?.data ?? []);
	const [nextCursor, setNextCursor] = useState<string | null>(initial?.next_cursor ?? null);
	const [loadingMore, setLoadingMore] = useState(false);
	const loadedMoreRef = useRef(false);
	const applyFirstPage = (page: Page<T> | null) => {
		loadedMoreRef.current = false;
		setItems(page?.data ?? []);
		setNextCursor(page?.next_cursor ?? null);
	};
	const { loading, error, setError, reload } = useCachedGet<Page<T>>(url, applyFirstPage);

	// shortcut: polling refreshes only the first page and pauses once "Load more" is used.
	usePoll<Page<T>>(url, pollMs, (page) => {
		if (loadedMoreRef.current) return;
		setItems(page.data);
		setNextCursor(page.next_cursor);
	});

	const loadMore = useCallback(async () => {
		if (!url || !nextCursor) return;
		loadedMoreRef.current = true;
		setLoadingMore(true);
		try {
			const page = await fetchJson<Page<T>>(withCursor(url, nextCursor));
			setItems((prev) => [...prev, ...page.data]);
			setNextCursor(page.next_cursor);
		} catch (e) {
			setError(e instanceof Error ? e.message : "Request failed");
		} finally {
			setLoadingMore(false);
		}
	}, [url, nextCursor, setError]);

	return {
		items,
		loading: loading || loadingMore,
		error,
		hasMore: nextCursor !== null,
		loadMore,
		reload,
	};
}

/** Single-resource GET; ``null`` URL skips the request. */
export function useApiResource<T>(url: string | null, pollMs?: number) {
	const [data, setData] = useState<T | null>(() => peekCached<T>(url) ?? null);
	const { loading, error, reload } = useCachedGet<T>(url, setData);
	usePoll<T>(url, pollMs, setData);
	return { data, loading, error, reload };
}

export function DataStatus({
	loading,
	error,
	empty,
}: {
	loading: boolean;
	error?: string;
	empty?: boolean;
}) {
	if (loading)
		return (
			<p role="status" className="sub" style={{ padding: "10px 4px", fontSize: 12.5 }}>
				Loading…
			</p>
		);
	if (error)
		return (
			<p role="alert" className="sub" style={{ padding: "10px 4px", fontSize: 12.5, color: "var(--red)" }}>
				Backend unavailable: {error}
			</p>
		);
	if (empty)
		return (
			<p role="status" className="sub" style={{ padding: "10px 4px", fontSize: 12.5 }}>
				No records match this view.
			</p>
		);
	return null;
}

export function LoadMore({
	hasMore,
	loading,
	onClick,
}: {
	hasMore: boolean;
	loading: boolean;
	onClick: () => void;
}) {
	if (!hasMore) return null;
	return (
		<div style={{ display: "flex", justifyContent: "center", margin: "16px 0", gridColumn: "1 / -1" }}>
			<button type="button" disabled={loading} onClick={onClick} className="btn small">
				Load more
			</button>
		</div>
	);
}

export function Kpis({
	items,
}: {
	items: { label: string; value: number | string; note: string; icon: IconName }[];
}) {
	return (
		<div className="kpis">
			{items.map((k) => (
				<div className="kpi" key={k.label}>
					<div className="kpi-top">
						{k.label}
						<span className="kpi-icon">
							<Icon name={k.icon} />
						</span>
					</div>
					<strong>{k.value}</strong>
					<small>{k.note}</small>
				</div>
			))}
		</div>
	);
}

export const fmtVND = (n: number) =>
	new Intl.NumberFormat("vi-VN").format(n) + "đ";

export function initials(name: string | null | undefined) {
	return (name || "?")
		.split(/\s+/)
		.filter(Boolean)
		.slice(-2)
		.map((part) => part[0])
		.join("")
		.toUpperCase();
}

export function formatDateTime(value: string | null | undefined) {
	if (!value) return "—";
	const date = new Date(value);
	return Number.isNaN(date.getTime())
		? value
		: date.toLocaleString("vi-VN", {
				hour: "2-digit",
				minute: "2-digit",
				day: "2-digit",
				month: "2-digit",
			});
}

export const CHANNEL_LABELS: Record<string, string> = {
	telegram: "Telegram",
	hotline: "Phone",
	zalo_oa: "Zalo",
	chat_fanpage: "Facebook",
	web_chat: "Web chat",
};
