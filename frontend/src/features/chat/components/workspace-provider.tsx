"use client";

import { createContext, useCallback, useContext, useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";

export type ViewKey = "workspace" | "customers" | "products" | "promotions" | "policies";
export type ContextTab = "overview" | "journey" | "case";
export type ModalState = { title: string; body: React.ReactNode; confirmText?: string } | null;
export type ChannelFilter = "All" | "hotline" | "zalo_oa" | "chat_fanpage" | "web_chat" | "telegram";
export type StatusFilter = "All" | "active" | "ended";

interface WorkspaceCtx {
  view: ViewKey; setView: (v: ViewKey) => void;
  activeSessionId: string | null; setActiveSessionId: (id: string | null) => void;
  channelFilter: ChannelFilter; setChannelFilter: (v: ChannelFilter) => void;
  statusFilter: StatusFilter; setStatusFilter: (v: StatusFilter) => void;
  customerFilter: string | null; setCustomerFilter: (id: string | null) => void;
  contextTab: ContextTab; setContextTab: (v: ContextTab) => void;
  toast: string; showToast: (msg: string) => void;
  modal: ModalState; openModal: (m: Exclude<ModalState, null>) => void; closeModal: () => void;
  customerSearch: string; setCustomerSearch: (v: string) => void;
  /** Bumped after a write (e.g. ending a session) so lists and counters refetch. */
  refreshKey: number; refresh: () => void;
}

const Ctx = createContext<WorkspaceCtx | null>(null);
const SECTION_VIEWS: ViewKey[] = ["customers", "products", "promotions", "policies"];

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
	const pathname = usePathname();
	const router = useRouter();
	const routeView = pathname.split("/")[1] || "workspace";
	const view: ViewKey = SECTION_VIEWS.includes(routeView as ViewKey) ? (routeView as ViewKey) : "workspace";
	const setView = useCallback((nextView: ViewKey) => {
		router.push(nextView === "workspace" ? "/workspace" : `/${nextView}`);
	}, [router]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [channelFilter, setChannelFilter] = useState<ChannelFilter>("All");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("All");
  const [customerFilter, setCustomerFilter] = useState<string | null>(null);
  const [contextTab, setContextTab] = useState<ContextTab>("overview");
  const [toast, setToast] = useState("");
  const [modal, setModal] = useState<ModalState>(null);
  const [customerSearch, setCustomerSearch] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  const showToast = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast(""), 2600);
  }, []);

  const openModal = useCallback((m: Exclude<ModalState, null>) => setModal(m), []);
  const closeModal = useCallback(() => setModal(null), []);
  const refresh = useCallback(() => setRefreshKey((v) => v + 1), []);

  const value = useMemo(
    () => ({
      view, setView, activeSessionId, setActiveSessionId,
      channelFilter, setChannelFilter, statusFilter, setStatusFilter,
      customerFilter, setCustomerFilter, contextTab, setContextTab,
      toast, showToast, modal, openModal, closeModal,
      customerSearch, setCustomerSearch, refreshKey, refresh,
    }),
		[view, setView, activeSessionId, channelFilter, statusFilter, customerFilter, contextTab, toast, modal, customerSearch, refreshKey, showToast, openModal, closeModal, refresh],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useWorkspace() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return v;
}
