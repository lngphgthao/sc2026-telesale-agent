"use client";

import { useEffect, useState } from "react";
import { Package } from "lucide-react";
import {
  apiErrorMessage,
  type CallBriefSummary,
  type CustomerSummary,
  type MemoryEvent,
  type ProductsPage,
} from "@/types/api";

const LAYER_LABELS: Record<MemoryEvent["layer"], string> = {
  working: "Lượt",
  profile: "Hồ sơ",
  episodic: "Tóm tắt phiên",
  system: "Hệ thống",
};

const priceFormat = new Intl.NumberFormat("vi-VN");

function useProducts() {
  const [page, setPage] = useState<ProductsPage | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const res = await fetch("/api/products?limit=100");
        const body = await res.json().catch(() => null);
        if (!res.ok) throw new Error(apiErrorMessage(body, `HTTP ${res.status}`));
        if (!cancelled) setPage(body as ProductsPage);
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : "Không tải được danh mục");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);
  return { page, error };
}

function formatTime(value: string | null) {
  if (!value) return "";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? value
    : date.toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });
}

function stockBadge(stock: number, lowThreshold: number) {
  return stock > lowThreshold
    ? "bg-[var(--olive-bg)] text-[var(--olive)]"
    : stock > 0
      ? "bg-amber-50 text-amber-700"
      : "bg-red-50 text-red-600";
}

export function SidebarRight({
  callBrief,
  memoryLoading,
  customer,
  memoryEvents,
}: {
  callBrief: CallBriefSummary | null;
  memoryLoading: boolean;
  customer: CustomerSummary | null;
  memoryEvents: MemoryEvent[];
}) {
  const { page, error } = useProducts();
  const summary = page?.inventory_summary;
  const memoryStatus = memoryLoading
    ? "Đang tải ngữ cảnh..."
    : callBrief?.status === "partial"
      ? "Đã tải một phần"
      : callBrief?.status === "error"
        ? "Không thể tải memory"
        : callBrief?.has_history
          ? "Đã khôi phục ngữ cảnh"
          : callBrief
            ? "Chưa có lịch sử"
            : "Chưa nhận diện khách hàng";

  return (
    <aside className="sidebar-right flex h-full min-h-0 w-[260px] shrink-0 flex-col gap-3 overflow-y-auto p-3">
      <section
        className="glass-card rounded-[20px] p-3"
        aria-label="Customer Call Brief"
        aria-live="polite"
      >
        <p className="mb-1 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Call Brief
        </p>
        {customer && (
          <p className="text-[12px] font-semibold text-[var(--text-primary)]">
            {[customer.honorific, customer.name].filter(Boolean).join(" ") || customer.customer_id}
            {customer.phone_masked ? ` · ${customer.phone_masked}` : ""}
          </p>
        )}
        <p className="text-[12px] font-medium text-[var(--text-primary)]">
          {memoryStatus}
          {typeof callBrief?.latency_ms === "number" ? ` · ${callBrief.latency_ms} ms` : ""}
        </p>
        {callBrief?.current_need && (
          <p className="mt-2 line-clamp-3 text-[11px] text-[var(--text-secondary)]">
            Nhu cầu: {callBrief.current_need}
          </p>
        )}
        {callBrief?.recent_sessions.map((session, index) => (
          <p
            key={`${session.date}-${index}`}
            className="mt-2 line-clamp-3 text-[11px] text-[var(--text-secondary)]"
          >
            {session.date ? `${session.date.slice(0, 10)}: ` : ""}
            {session.summary || "Lần trao đổi trước chưa có tóm tắt."}
            {session.outcome ? ` (${session.outcome})` : ""}
          </p>
        ))}
        {callBrief?.stale_warnings?.map((warning) => (
          <p key={warning} className="mt-2 text-[11px] text-amber-800">
            Lưu ý: {warning}
          </p>
        ))}
        {callBrief?.open_blockers.map((blocker) => (
          <p key={blocker} className="mt-2 text-[11px] text-amber-800">
            Vấn đề cần xác nhận lại: {blocker}
          </p>
        ))}
        {callBrief?.open_questions.map((question) => (
          <p key={question} className="mt-2 text-[11px] text-[var(--text-secondary)]">
            Cần làm rõ: {question}
          </p>
        ))}
        {callBrief?.suggested_next_action && (
          <p className="mt-2 border-t border-black/5 pt-2 text-[11px] text-[var(--text-primary)]">
            Tiếp theo: {callBrief.suggested_next_action}
          </p>
        )}
      </section>

      <section className="glass-card rounded-[20px] p-3" aria-label="Dòng thời gian bộ nhớ">
        <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
          Dòng thời gian bộ nhớ
        </p>
        {memoryEvents.length === 0 ? (
          <p className="text-[11px] text-[var(--text-muted)]">Chưa có bản ghi bộ nhớ.</p>
        ) : (
          <ol className="space-y-1.5">
            {memoryEvents.slice(0, 30).map((event) => (
              <li key={event.event_id} className="text-[11px] text-[var(--text-secondary)]">
                <span className="font-medium text-[var(--text-primary)]">
                  {LAYER_LABELS[event.layer]}
                </span>
                {" · "}
                {formatTime(event.occurred_at)}
                {event.turn_number ? ` · lượt ${event.turn_number}` : ""}
                <br />
                {event.kind === "fact_set" || event.kind === "fact_superseded"
                  ? `${event.key} = ${JSON.stringify(event.value)}${
                      event.kind === "fact_superseded" ? ` (trước: ${JSON.stringify(event.previous_value)})` : ""
                    }`
                  : event.summary}
              </li>
            ))}
          </ol>
        )}
      </section>

      <div className="glass-card flex-1 rounded-[20px] p-2">
        <div className="mb-2 flex items-center gap-2 px-2 pt-1">
          <Package className="h-4 w-4 text-[var(--accent-caramel)]" aria-hidden="true" />
          <span className="text-[13px] font-semibold text-[var(--text-primary)]">Danh mục & Kho</span>
        </div>
        {error && <p className="px-2 text-[11px] text-red-600">{error}</p>}
        {!page && !error && <p className="px-2 text-[11px] text-[var(--text-muted)]">Đang tải...</p>}
        <ul className="space-y-0.5">
          {page?.data.map((product) => (
            <li
              key={product.sku}
              className="flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-[12px] text-[var(--text-secondary)]"
              title={product.sku}
            >
              <span className="flex-1 truncate">
                {product.name}
                {product.list_price_vnd !== null && (
                  <span className="block text-[10.5px] text-[var(--text-muted)]">
                    {priceFormat.format(product.list_price_vnd)}đ (niêm yết)
                  </span>
                )}
              </span>
              <span
                className={`rounded-md px-1.5 py-0.5 text-[10px] font-medium tabular-nums ${stockBadge(
                  product.stock,
                  summary?.low_stock_threshold ?? 5,
                )}`}
              >
                {product.stock}
              </span>
            </li>
          ))}
        </ul>
      </div>

      {summary && (
        <div className="glass-card rounded-[20px] p-3">
          <p className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-[var(--text-muted)]">
            Tồn kho nhanh
          </p>
          <div className="space-y-1.5 text-[12px]">
            <div className="flex items-center justify-between">
              <span className="text-[var(--text-secondary)]">Còn hàng</span>
              <span className="font-semibold text-[var(--olive)]">
                {summary.total_skus - summary.out_of_stock}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-[var(--text-secondary)]">
                Sắp hết (≤{summary.low_stock_threshold})
              </span>
              <span className="font-semibold text-amber-600">{summary.low_stock}</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-[var(--text-secondary)]">Hết hàng</span>
              <span className="font-semibold text-red-500">{summary.out_of_stock}</span>
            </div>
          </div>
        </div>
      )}
    </aside>
  );
}
