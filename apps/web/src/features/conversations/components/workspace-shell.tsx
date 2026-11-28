"use client";

import { useCallback, useEffect, useState } from "react";
import { WorkspaceProvider } from "./workspace-provider";
import { Sidebar } from "./sidebar";
import { Topbar, Overlays } from "./chrome";
import { CommandPalette } from "./command-palette";
import type { Staff } from "@/features/authentication/auth";
import { readStored, writeStored } from "@/lib/theme";

const COLLAPSED_KEY = "sc.collapsed";

/** Client shell of the staff workspace; the route layout resolves who is signed in. */
export function WorkspaceShell({
	staff,
	children,
}: Readonly<{ staff: Staff | null; children: React.ReactNode }>) {
	const [collapsed, setCollapsed] = useState(false);
	const [paletteOpen, setPaletteOpen] = useState(false);
	useEffect(() => setCollapsed(readStored(COLLAPSED_KEY) === "1"), []);
	const toggleSidebar = useCallback(
		() =>
			setCollapsed((value) => {
				writeStored(COLLAPSED_KEY, value ? "0" : "1");
				return !value;
			}),
		[],
	);
	useEffect(() => {
		const onKey = (e: KeyboardEvent) => {
			if (!(e.metaKey || e.ctrlKey)) return;
			const key = e.key.toLowerCase();
			if (key === "k") {
				e.preventDefault();
				setPaletteOpen((open) => !open);
			} else if (key === "b") {
				e.preventDefault();
				toggleSidebar();
			}
		};
		window.addEventListener("keydown", onKey);
		return () => window.removeEventListener("keydown", onKey);
	}, [toggleSidebar]);

	return (
		<WorkspaceProvider>
			<div className={collapsed ? "app collapsed" : "app"}>
				<Sidebar collapsed={collapsed} onToggle={toggleSidebar} staff={staff} />
				<main className="main">
					<Topbar onOpenPalette={() => setPaletteOpen(true)} />
					<div className="content">
						<section className="view active">{children}</section>
					</div>
				</main>
			</div>
			<Overlays />
			{paletteOpen && (
				<CommandPalette
					onClose={() => setPaletteOpen(false)}
					collapsed={collapsed}
					onToggleSidebar={toggleSidebar}
				/>
			)}
		</WorkspaceProvider>
	);
}
