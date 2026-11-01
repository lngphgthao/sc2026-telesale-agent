"use client";

import { useCallback, useEffect, useRef, useState } from "react";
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
		let inFlight = false;
		const timer = window.setInterval(() => {
			if (document.hidden || inFlight) return;
			inFlight = true;
			fetchJson<T>(url)
				.then((body) => {
					if (active) applyRef.current(body);
				})
				.catch(() => {
					// Keep the last good data; the next tick retries.
				})
				.finally(() => {
					inFlight = false;
				});
		}, pollMs);
		return () => {
			active = false;
			window.clearInterval(timer);
		};
	}, [url, pollMs]);
}

/** One cursor-paged list endpoint; ``reload`` refetches from the first page. */
export function useApiPage<T>(url: string | null, pollMs?: number) {
	const [items, setItems] = useState<T[]>([]);
	const [nextCursor, setNextCursor] = useState<string | null>(null);
	const [loading, setLoading] = useState(Boolean(url));
	const [error, setError] = useState("");
	const [version, setVersion] = useState(0);
	const loadedMoreRef = useRef(false);

	// shortcut: polling refreshes only the first page and pauses once "Load more" is used.
	usePoll<Page<T>>(url, pollMs, (page) => {
		if (loadedMoreRef.current) return;
		setItems(page.data);
		setNextCursor(page.next_cursor);
	});

	useEffect(() => {
		loadedMoreRef.current = false;
		if (!url) {
			setItems([]);
			setNextCursor(null);
			setLoading(false);
			return;
		}
		let active = true;
		setLoading(true);
		setError("");
		fetchJson<Page<T>>(url)
			.then((page) => {
				if (!active) return;
				setItems(page.data);
				setNextCursor(page.next_cursor);
			})
			.catch((e: unknown) => {
				if (!active) return;
				setItems([]);
				setNextCursor(null);
				setError(e instanceof Error ? e.message : "Request failed");
			})
			.finally(() => {
				if (active) setLoading(false);
			});
		return () => {
			active = false;
		};
	}, [url, version]);

	const loadMore = useCallback(async () => {
		if (!url || !nextCursor) return;
		loadedMoreRef.current = true;
		setLoading(true);
		try {
			const page = await fetchJson<Page<T>>(withCursor(url, nextCursor));
			setItems((prev) => [...prev, ...page.data]);
			setNextCursor(page.next_cursor);
		} catch (e) {
			setError(e instanceof Error ? e.message : "Request failed");
		} finally {
			setLoading(false);
		}
	}, [url, nextCursor]);

	const reload = useCallback(() => setVersion((v) => v + 1), []);

	return {
		items,
		loading,
		error,
		hasMore: nextCursor !== null,
		loadMore,
		reload,
	};
}

/** Single-resource GET; ``null`` URL skips the request. */
export function useApiResource<T>(url: string | null, pollMs?: number) {
	const [data, setData] = useState<T | null>(null);
	const [loading, setLoading] = useState(Boolean(url));
	const [error, setError] = useState("");
	const [version, setVersion] = useState(0);
	usePoll<T>(url, pollMs, setData);

	useEffect(() => {
		if (!url) {
			setData(null);
			setLoading(false);
			return;
		}
		let active = true;
		setLoading(true);
		setError("");
		fetchJson<T>(url)
			.then((body) => {
				if (active) setData(body);
			})
			.catch((e: unknown) => {
				if (!active) return;
				setData(null);
				setError(e instanceof Error ? e.message : "Request failed");
			})
			.finally(() => {
				if (active) setLoading(false);
			});
		return () => {
			active = false;
		};
	}, [url, version]);

	const reload = useCallback(() => setVersion((v) => v + 1), []);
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
			<p role="status" className="mb-3 text-xs text-[#6b7788]">
				Loading…
			</p>
		);
	if (error)
		return (
			<p role="alert" className="mb-3 text-xs text-[#b42318]">
				Backend unavailable: {error}
			</p>
		);
	if (empty)
		return (
			<p role="status" className="mb-3 text-xs text-[#6b7788]">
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
		<div className="mt-4 flex justify-center">
			<button
				type="button"
				disabled={loading}
				onClick={onClick}
				className="rounded-lg border bg-white px-3 py-1.5 text-sm font-semibold disabled:opacity-40"
			>
				Load more
			</button>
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
	hotline: "Phone",
	zalo_oa: "Zalo",
	chat_fanpage: "Facebook",
	web_chat: "Web chat",
};
