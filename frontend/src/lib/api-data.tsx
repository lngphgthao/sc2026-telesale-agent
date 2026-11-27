"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useI18n } from "@/lib/i18n/provider";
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

/** Catalog data (products, promotions, policies) barely changes; reuse it across page visits. */
export const CATALOG_MAX_AGE_MS = 5 * 60 * 1000;

/** Lists that change often but still benefit from stale-while-revalidate across nav. */
export const LIST_MAX_AGE_MS = 45 * 1000;

/** Prefetch URLs for each workspace section so hover/focus warms the GET cache. */
export const VIEW_PREFETCH_URLS: Record<string, string[]> = {
	workspace: ["/api/sessions/stats", "/api/sessions?limit=50"],
	customers: ["/api/customers?limit=100"],
	products: ["/api/products?limit=100", "/api/promotions?limit=100&status=active"],
	promotions: ["/api/promotions?limit=100", "/api/products?limit=100"],
	policies: ["/api/policies?limit=100"],
	"knowledge-gaps": [],
	evaluation: ["/api/sessions/stats"],
};

/** Warm the shared GET cache without affecting UI loading state. */
export function prefetchUrls(urls: string[], maxAgeMs = LIST_MAX_AGE_MS) {
	for (const url of urls) {
		void getCached(url, maxAgeMs).catch(() => {
			// Prefetch is best-effort; the page fetch will surface errors.
		});
	}
}

/** Loads ``url`` on mount/change from cache first; ``reload`` always goes to the network. */
function useCachedGet<T>(url: string | null, apply: (body: T | null) => void, maxAgeMs = MOUNT_MAX_AGE_MS) {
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
		const maxAge = forceRef.current ? 0 : maxAgeMs;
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
	}, [url, version, maxAgeMs]);

	const reload = useCallback(() => {
		forceRef.current = true;
		setVersion((v) => v + 1);
	}, []);
	return { loading, error, setError, reload };
}

/** One cursor-paged list endpoint; ``reload`` refetches from the first page. */
export function useApiPage<T>(url: string | null, pollMs?: number, maxAgeMs?: number) {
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
	const { loading, error, setError, reload } = useCachedGet<Page<T>>(url, applyFirstPage, maxAgeMs);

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
export function useApiResource<T>(
	url: string | null,
	pollMs?: number,
	maxAgeMs?: number,
) {
	const [data, setData] = useState<T | null>(() => peekCached<T>(url) ?? null);
	const { loading, error, reload } = useCachedGet<T>(url, setData, maxAgeMs);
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
	const { t } = useI18n();
	if (loading)
		return (
			<p role="status" className="sub" style={{ padding: "10px 4px", fontSize: 12.5 }}>
				{t.common.loading}
			</p>
		);
	if (error)
		return (
			<p role="alert" className="sub" style={{ padding: "10px 4px", fontSize: 12.5, color: "var(--red-ink)" }}>
				{t.common.backendUnavailable(error)}
			</p>
		);
	if (empty)
		return (
			<p role="status" className="sub" style={{ padding: "10px 4px", fontSize: 12.5 }}>
				{t.common.noRecords}
			</p>
		);
	return null;
}

/** Placeholder cards while a grid's first page loads (the backend can take several seconds). */
export function SkeletonCards({ count = 6 }: { count?: number }) {
	const { t } = useI18n();
	return (
		<div className="customer-grid" role="status" aria-busy="true" aria-label={t.common.loading}>
			{Array.from({ length: count }, (_, i) => (
				<div className="skeleton-card" key={i} aria-hidden="true">
					<div className="sk-row">
						<i className="sk sk-avatar" />
						<div className="sk-lines">
							<i className="sk sk-title" />
							<i className="sk sk-short" />
						</div>
					</div>
					<i className="sk" />
					<i className="sk sk-short" />
					<i className="sk sk-block" />
				</div>
			))}
		</div>
	);
}

/** Placeholder list rows (inbox) while the first page loads. */
export function SkeletonRows({ count = 5 }: { count?: number }) {
	const { t } = useI18n();
	return (
		<div role="status" aria-busy="true" aria-label={t.common.loading}>
			{Array.from({ length: count }, (_, i) => (
				<div className="skeleton-row" key={i} aria-hidden="true">
					<div className="sk-row">
						<i className="sk sk-avatar small" />
						<div className="sk-lines">
							<i className="sk sk-title" />
							<i className="sk sk-short" />
						</div>
					</div>
					<i className="sk" />
				</div>
			))}
		</div>
	);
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
	const { t } = useI18n();
	if (!hasMore) return null;
	return (
		<div style={{ display: "flex", justifyContent: "center", margin: "16px 0", gridColumn: "1 / -1" }}>
			<button type="button" disabled={loading} onClick={onClick} className="btn small">
				{t.common.loadMore}
			</button>
		</div>
	);
}

/**
 * Client-side pages over an already-loaded list: only ``pageSize`` cards render at once.
 * ``resetKey`` (filters/search) jumps back to the first page when it changes.
 */
export function usePaged<T>(items: T[], pageSize: number, resetKey: string) {
	const [page, setPage] = useState(0);
	useEffect(() => setPage(0), [resetKey]);
	const count = Math.max(1, Math.ceil(items.length / pageSize));
	const current = Math.min(page, count - 1);
	return {
		page: current,
		count,
		items: items.slice(current * pageSize, (current + 1) * pageSize),
		setPage,
	};
}

/** Page buttons ‹ 1 2 … n ›; hidden for a single page. ``anchor`` is scrolled into view on change. */
export function Pager({
	page,
	count,
	onChange,
	anchor,
}: {
	page: number;
	count: number;
	onChange: (page: number) => void;
	anchor?: React.RefObject<HTMLElement | null>;
}) {
	const { t } = useI18n();
	if (count <= 1) return null;
	const go = (next: number) => {
		onChange(next);
		anchor?.current?.scrollIntoView({ behavior: "smooth", block: "start" });
	};
	// Show first, last and the pages around the current one; gaps collapse to "…".
	const pages = Array.from({ length: count }, (_, i) => i).filter(
		(i) => i === 0 || i === count - 1 || Math.abs(i - page) <= 1,
	);
	return (
		<nav className="pager" aria-label={t.common.pagination}>
			<button type="button" disabled={page === 0} onClick={() => go(page - 1)} aria-label={t.common.prevPage}>
				‹
			</button>
			{pages.map((i, index) => (
				<span key={i} className="pager-group">
					{index > 0 && i - pages[index - 1] > 1 && <span className="pager-gap">…</span>}
					<button
						type="button"
						aria-current={i === page ? "page" : undefined}
						aria-label={t.common.pageLabel(i + 1)}
						onClick={() => go(i)}
					>
						{i + 1}
					</button>
				</span>
			))}
			<button type="button" disabled={page === count - 1} onClick={() => go(page + 1)} aria-label={t.common.nextPage}>
				›
			</button>
		</nav>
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

/** "chị Lan" → "Chị Lan"; dữ liệu CRM lưu xưng hô viết thường. */
export function personName(c: { honorific?: string | null; name?: string | null; customer_id: string }) {
	const honorific = c.honorific ? c.honorific.charAt(0).toLocaleUpperCase("vi") + c.honorific.slice(1) : null;
	return [honorific, c.name].filter(Boolean).join(" ") || c.customer_id;
}

const AVATAR_TONES = 4;

/** Tông màu avatar cố định theo người (băm ``key``), để cùng một khách luôn cùng màu. */
export function avatarTone(key: string | null | undefined) {
	let hash = 0;
	for (const ch of key ?? "") hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
	return String(hash % AVATAR_TONES);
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

/** Thời lượng (ngày) từ ``from`` tới ``to`` tính cả hai đầu; ``null`` nếu thiếu/không hợp lệ. */
export function daysBetween(from: string | null | undefined, to: string | null | undefined) {
	if (!from || !to) return null;
	const days = Math.round((Date.parse(to) - Date.parse(from)) / 86_400_000) + 1;
	return Number.isFinite(days) && days > 0 ? days : null;
}
