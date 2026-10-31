"use client";
import { useEffect, useState } from "react";
import { useWorkspace } from "@/features/chat/components/workspace-provider";
import { CHANNEL_LABELS, DataStatus, LoadMore, formatDateTime, initials, useApiPage } from "@/lib/api-data";
import type { CustomerListItem } from "@/types/api";

export function CustomersView() {
  const w = useWorkspace();
  const [q, setQ] = useState(w.customerSearch);
  const [query, setQuery] = useState(w.customerSearch);
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery(q.trim()), 250);
    return () => window.clearTimeout(timer);
  }, [q]);
  const data = useApiPage<CustomerListItem>(
    `/api/customers?limit=12${query ? `&query=${encodeURIComponent(query)}` : ""}`,
  );
  return (
    <div>
      <div className="mb-4 flex flex-col items-start justify-between gap-3 sm:flex-row">
        <div><div className="text-[11px] font-extrabold uppercase text-[#3859d7]">Customer directory</div>
        <h1 className="text-[25px] font-bold">Customers</h1>
        <p className="text-[13px] text-[#6b7788]">Customer profiles from the CRM. Phone numbers are masked.</p></div>
        <button type="button" onClick={() => w.setView("workspace")} className="rounded-[10px] border bg-white px-3 py-2 font-semibold">← Back to workspace</button>
      </div>
      <div className="mb-4 rounded-2xl border bg-white p-3">
        <input value={q} onChange={(e) => { setQ(e.target.value); w.setCustomerSearch(e.target.value); }}
          placeholder="Search customer name, ID, or phone digits…" className="w-full rounded-[9px] border bg-[#fbfcfe] p-2.5 outline-none" />
      </div>
      <DataStatus loading={data.loading && !data.items.length} error={data.error} empty={!data.loading && !data.items.length} />
      <div className="grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-3">
        {data.items.map((c) => (
          <div key={c.customer_id} className="rounded-[15px] border bg-white p-4">
            <div className="mb-3 flex items-center gap-2.5">
              <div className="grid h-[34px] w-[34px] place-items-center rounded-full bg-[#e6eaff] font-bold text-[#334ab5]">{initials(c.name)}</div>
              <div><strong className="block text-[13px]">{[c.honorific, c.name].filter(Boolean).join(" ") || c.customer_id}</strong><small className="text-[10px] text-[#6b7788]">{c.customer_id}{c.region ? ` · ${c.region}` : ""}</small></div>
            </div>
            <p className="mb-3 text-[11px] text-[#6b7788]">{c.phone_masked ?? "No phone"}</p>
            <div className="mb-3 flex flex-wrap gap-1.5">
              {c.linked_channels.map((ch) => (
                <span key={ch} className="rounded-md bg-[#edf1ff] px-2 py-1 text-[10px] font-bold text-[#455bca]">{CHANNEL_LABELS[ch] ?? ch}</span>
              ))}
              <span className="rounded-md bg-[#f1f4f8] px-2 py-1 text-[10px] font-bold">{c.session_count} sessions</span>
            </div>
            <div className="flex items-center justify-between border-t pt-3">
              <small className="text-[#6b7788]">Latest: {formatDateTime(c.last_session_at)}</small>
              <button
                type="button"
                disabled={!c.session_count}
                onClick={() => {
                  w.setCustomerFilter(c.customer_id);
                  w.setActiveSessionId(null);
                  w.setView("workspace");
                }}
                className="rounded-lg border px-2 py-1.5 text-xs font-semibold disabled:opacity-40"
              >
                View sessions ↗
              </button>
            </div>
          </div>
        ))}
      </div>
      <LoadMore hasMore={data.hasMore} loading={data.loading} onClick={() => void data.loadMore()} />
    </div>
  );
}
