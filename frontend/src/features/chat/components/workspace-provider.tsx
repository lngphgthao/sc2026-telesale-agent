"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { readStored, writeStored } from "@/lib/theme";

export type ViewKey = "workspace" | "customers" | "products" | "promotions" | "policies" | "knowledge-gaps" | "evaluation";
export type ContextTab = "overview" | "journey" | "case";
/**
 * ``wide`` widens the dialog for detail sheets (customer, product, promotion).
 * With ``onConfirm`` the footer shows Cancel + a confirm button; otherwise a single Close.
 */
export type ModalState = {
	title: string;
	body: React.ReactNode;
	confirmText?: string;
	wide?: boolean;
	onConfirm?: () => void;
	danger?: boolean;
} | null;
export type ToastState = { message: string; error: boolean } | null;
export type ChannelFilter = "All" | "hotline" | "zalo_oa" | "chat_fanpage" | "web_chat" | "telegram";
export type StatusFilter = "All" | "active" | "ended";

interface WorkspaceCtx {
  view: ViewKey; setView: (v: ViewKey) => void;
  activeSessionId: string | null; setActiveSessionId: (id: string | null) => void;
  channelFilter: ChannelFilter; setChannelFilter: (v: ChannelFilter) => void;
  statusFilter: StatusFilter; setStatusFilter: (v: StatusFilter) => void;
  customerFilter: string | null; setCustomerFilter: (id: string | null) => void;
  contextTab: ContextTab; setContextTab: (v: ContextTab) => void;
  /** Customer context column on the workspace; closing it widens the chat. */
  contextOpen: boolean; toggleContext: () => void;
  /** Errors stay longer than notices; both can be dismissed. */
  toast: ToastState; showToast: (msg: string, options?: { error?: boolean }) => void; dismissToast: () => void;
  modal: ModalState; openModal: (m: Exclude<ModalState, null>) => void; closeModal: () => void;
  customerSearch: string; setCustomerSearch: (v: string) => void;
  /** Bumped after a write (e.g. ending a session) so lists and counters refetch. */
  refreshKey: number; refresh: () => void;
}

const Ctx = createContext<WorkspaceCtx | null>(null);
const SECTION_VIEWS: ViewKey[] = ["customers", "products", "promotions", "policies", "knowledge-gaps", "evaluation"];
const CONTEXT_KEY = "sc.context";
const TOAST_MS = 3200;
const TOAST_ERROR_MS = 8000;

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
	const pathname = usePathname();
	const router = useRouter();
	const routeView = pathname.split("/")[2] || "workspace";
	const view: ViewKey = SECTION_VIEWS.includes(routeView as ViewKey) ? (routeView as ViewKey) : "workspace";
	const setView = useCallback((nextView: ViewKey) => {
		router.push(nextView === "workspace" ? "/staff" : `/staff/${nextView}`);
	}, [router]);
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null);
  const [channelFilter, setChannelFilter] = useState<ChannelFilter>("All");
  const [statusFilter, setStatusFilter] = useState<StatusFilter>("All");
  const [customerFilter, setCustomerFilter] = useState<string | null>(null);
  const [contextTab, setContextTab] = useState<ContextTab>("overview");
  const [contextOpen, setContextOpen] = useState(true);
  useEffect(() => setContextOpen(readStored(CONTEXT_KEY) !== "0"), []);
  const toggleContext = useCallback(
    () =>
      setContextOpen((open) => {
        writeStored(CONTEXT_KEY, open ? "0" : "1");
        return !open;
      }),
    [],
  );
  const [toast, setToast] = useState<ToastState>(null);
  const [modal, setModal] = useState<ModalState>(null);
  const [customerSearch, setCustomerSearch] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);

  const toastTimer = useRef<number | undefined>(undefined);
  const dismissToast = useCallback(() => {
    window.clearTimeout(toastTimer.current);
    setToast(null);
  }, []);
  const showToast = useCallback((msg: string, options?: { error?: boolean }) => {
    const error = Boolean(options?.error);
    window.clearTimeout(toastTimer.current);
    setToast({ message: msg, error });
    toastTimer.current = window.setTimeout(() => setToast(null), error ? TOAST_ERROR_MS : TOAST_MS);
  }, []);

  const openModal = useCallback((m: Exclude<ModalState, null>) => setModal(m), []);
  const closeModal = useCallback(() => setModal(null), []);
  const refresh = useCallback(() => setRefreshKey((v) => v + 1), []);

  const value = useMemo(
    () => ({
      view, setView, activeSessionId, setActiveSessionId,
      channelFilter, setChannelFilter, statusFilter, setStatusFilter,
      customerFilter, setCustomerFilter, contextTab, setContextTab,
      contextOpen, toggleContext,
      toast, showToast, dismissToast, modal, openModal, closeModal,
      customerSearch, setCustomerSearch, refreshKey, refresh,
    }),
		[view, setView, activeSessionId, channelFilter, statusFilter, customerFilter, contextTab, contextOpen, toggleContext, toast, modal, customerSearch, refreshKey, showToast, dismissToast, openModal, closeModal, refresh],
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useWorkspace() {
  const v = useContext(Ctx);
  if (!v) throw new Error("useWorkspace must be used inside WorkspaceProvider");
  return v;
}
