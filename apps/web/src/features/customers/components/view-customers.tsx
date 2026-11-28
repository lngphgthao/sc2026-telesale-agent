"use client";
import { useEffect, useMemo, useRef, useState } from "react";
import { CustomerDetails } from "@/features/customers/components/customer-details";
import { useWorkspace } from "@/features/conversations/components/workspace-provider";
import {
	DataStatus,
	Kpis,
	LIST_MAX_AGE_MS,
	LoadMore,
	Pager,
	SkeletonCards,
	avatarTone,
	formatDateTime,
	initials,
	personName,
	useApiPage,
	usePaged,
} from "@/lib/api/api-data";
import { useI18n } from "@/lib/i18n/provider";
import type { Channel, CustomerListItem } from "@/types/api";

type Sort = "id" | "name" | "recent" | "sessions";
type Activity = "All" | "with" | "without";

const CHANNELS: Channel[] = [
	"hotline",
	"zalo_oa",
	"chat_fanpage",
	"web_chat",
	"telegram",
];
const PAGE_SIZE = 12;

/** ``recent`` đẩy khách chưa có phiên xuống cuối; ``id`` giữ đúng thứ tự API trả về. */
function sortCustomers(items: CustomerListItem[], sort: Sort) {
	if (sort === "id") return items;
	const recent = (c: CustomerListItem) => c.last_session_at ?? "";
	return [...items].sort((a, b) =>
		sort === "name"
			? (a.name ?? a.customer_id).localeCompare(b.name ?? b.customer_id, "vi")
			: sort === "sessions"
				? b.session_count - a.session_count ||
					recent(b).localeCompare(recent(a))
				: recent(b).localeCompare(recent(a)),
	);
}

export function CustomersView() {
	const { t } = useI18n();
	const copy = t.customers;
	const w = useWorkspace();
	const [q, setQ] = useState(w.customerSearch);
	const [query, setQuery] = useState(w.customerSearch);
	const [region, setRegion] = useState("All");
	const [channel, setChannel] = useState<Channel | "All">("All");
	const [activity, setActivity] = useState<Activity>("All");
	const [sort, setSort] = useState<Sort>("id");
	useEffect(() => {
		const timer = window.setTimeout(() => setQuery(q.trim()), 250);
		return () => window.clearTimeout(timer);
	}, [q]);
	// shortcut: lọc/sắp xếp phía client trên trang đã tải (tối đa 100 khách); thêm tham số API khi CRM lớn hơn.
	const data = useApiPage<CustomerListItem>(
		`/api/customers?limit=100${query ? `&query=${encodeURIComponent(query)}` : ""}`,
		undefined,
		LIST_MAX_AGE_MS,
	);
	const regions = useMemo(
		() =>
			[
				...new Set(
					data.items
						.map((c) => c.region)
						.filter((r): r is string => Boolean(r)),
				),
			].sort(),
		[data.items],
	);
	const list = sortCustomers(
		data.items.filter(
			(c) =>
				(region === "All" || c.region === region) &&
				(channel === "All" || c.linked_channels.includes(channel)) &&
				(activity === "All" ||
					(activity === "with" ? c.session_count > 0 : c.session_count === 0)),
		),
		sort,
	);
	const filtered = region !== "All" || channel !== "All" || activity !== "All";
	const resetFilters = () => {
		setRegion("All");
		setChannel("All");
		setActivity("All");
	};
	const regionName = (value: string) => t.common.regions[value] ?? value;
	const gridRef = useRef<HTMLDivElement>(null);
	const paged = usePaged(
		list,
		PAGE_SIZE,
		[query, region, channel, activity, sort].join("|"),
	);
	const openDetails = (c: CustomerListItem) =>
		w.openModal({
			title: personName(c),
			confirmText: t.common.close,
			wide: true,
			body: (
				<CustomerDetails
					customerId={c.customer_id}
					sessionCount={c.session_count}
					lastSessionAt={c.last_session_at}
					onOpenConversations={() => {
						w.closeModal();
						w.setCustomerFilter(c.customer_id);
						w.setActiveSessionId(null);
						w.setContextTab("journey");
						w.setView("workspace");
					}}
				/>
			),
		});
	return (
		<>
			<div className="page-head">
				<div>
					<h1>{copy.title}</h1>
				</div>
				<button
					className="btn"
					type="button"
					onClick={() => w.setView("workspace")}
				>
					{copy.back}
				</button>
			</div>
			<Kpis
				items={[
					{
						label: copy.kpiTotal,
						value: data.items.length,
						note: copy.kpiTotalNote,
						icon: "user",
					},
					{
						label: copy.kpiEngaged,
						value: data.items.filter((c) => c.session_count > 0).length,
						note: copy.kpiEngagedNote,
						icon: "inbox",
					},
					{
						label: copy.kpiMulti,
						value: data.items.filter((c) => c.linked_channels.length > 1)
							.length,
						note: copy.kpiMultiNote,
						icon: "layers",
					},
					{
						label: copy.kpiProvisional,
						value: data.items.filter((c) => c.status === "provisional").length,
						note: copy.kpiProvisionalNote,
						icon: "alert",
					},
				]}
			/>
			<div className="catalog-toolbar customer-toolbar">
				<div className="search-wrap">
					<input
						className="search"
						value={q}
						onChange={(e) => {
							setQ(e.target.value);
							w.setCustomerSearch(e.target.value);
						}}
						placeholder={copy.search}
						aria-label={copy.searchAria}
					/>
				</div>
				<select
					className="catalog-select"
					value={region}
					onChange={(e) => setRegion(e.target.value)}
					aria-label={copy.regionAria}
				>
					<option value="All">{copy.allRegions}</option>
					{regions.map((value) => (
						<option key={value} value={value}>
							{regionName(value)}
						</option>
					))}
				</select>
				<select
					className="catalog-select"
					value={channel}
					onChange={(e) => setChannel(e.target.value as Channel | "All")}
					aria-label={copy.channelAria}
				>
					<option value="All">{copy.allChannels}</option>
					{CHANNELS.map((value) => (
						<option key={value} value={value}>
							{t.common.channelLabels[value]}
						</option>
					))}
				</select>
				<select
					className="catalog-select"
					value={activity}
					onChange={(e) => setActivity(e.target.value as Activity)}
					aria-label={copy.activityAria}
				>
					<option value="All">{copy.allActivity}</option>
					<option value="with">{copy.withSessions}</option>
					<option value="without">{copy.withoutSessions}</option>
				</select>
				<select
					className="catalog-select"
					value={sort}
					onChange={(e) => setSort(e.target.value as Sort)}
					aria-label={copy.sortAria}
				>
					<option value="id">{copy.sortId}</option>
					<option value="name">{copy.sortName}</option>
					<option value="recent">{copy.sortRecent}</option>
					<option value="sessions">{copy.sortSessions}</option>
				</select>
			</div>
			<div className="list-summary">
				<span>{copy.showing(list.length, data.items.length)}</span>
				{filtered && (
					<button type="button" className="mini-link" onClick={resetFilters}>
						{copy.reset}
					</button>
				)}
			</div>
			<DataStatus loading={false} error={data.error} />
			{data.loading && !data.items.length && <SkeletonCards />}
			<div className="customer-grid" ref={gridRef}>
				{!data.loading && !data.error && !list.length && (
					<div className="empty">{copy.empty}</div>
				)}
				{paged.items.map((c) => (
					<div className="customer-card" key={c.customer_id}>
						<div className="profile-top">
							<div className="avatar" data-tone={avatarTone(c.customer_id)}>
								{initials(c.name)}
							</div>
							<div>
								<strong>{personName(c)}</strong>
								<small>
									{c.customer_id}
									{c.region ? ` · ${regionName(c.region)}` : ""}
								</small>
							</div>
						</div>
						<div className="contact-list">
							{(
								[
									["hotline", c.phone],
									["zalo_oa", c.zalo_id],
									["chat_fanpage", c.fb_id],
								] as const
							).map(([channelKey, value]) => (
								<div key={channelKey}>
									<span>{t.common.channelLabels[channelKey]}</span>
									<strong
										className={value ? undefined : "is-empty"}
										title={value ?? undefined}
									>
										{value || t.common.notAvailable}
									</strong>
								</div>
							))}
						</div>
						<div className="card-tags">
							{c.status === "provisional" && (
								<span className="tag amber">{copy.provisional}</span>
							)}
							{c.session_count > 1 && (
								<span className="tag green">{copy.returning}</span>
							)}
							<span className="tag">{copy.sessions(c.session_count)}</span>
						</div>
						<div className="card-foot">
							<small style={{ color: "var(--muted)" }}>
								{c.last_session_at
									? copy.lastContact(formatDateTime(c.last_session_at))
									: copy.neverContacted}
							</small>
							<button
								className="btn small"
								type="button"
								onClick={() => openDetails(c)}
							>
								{copy.details}
							</button>
						</div>
					</div>
				))}
			</div>
			<Pager
				page={paged.page}
				count={paged.count}
				onChange={paged.setPage}
				anchor={gridRef}
			/>
			<LoadMore
				hasMore={data.hasMore}
				loading={data.loading}
				onClick={() => void data.loadMore()}
			/>
		</>
	);
}
