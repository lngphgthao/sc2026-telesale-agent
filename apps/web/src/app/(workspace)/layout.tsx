import { cookies } from "next/headers";
import { WorkspaceShell } from "@/features/conversations/components/workspace-shell";
import { STAFF_COOKIE, readSession } from "@/features/authentication/auth";

export default async function WorkspaceLayout({
	children,
}: Readonly<{ children: React.ReactNode }>) {
	const staff = readSession((await cookies()).get(STAFF_COOKIE)?.value);
	return <WorkspaceShell staff={staff}>{children}</WorkspaceShell>;
}
