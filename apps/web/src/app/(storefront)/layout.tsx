import { cookies } from "next/headers";
import { STAFF_COOKIE, readSession } from "@/features/authentication/auth";
import { StorefrontShell } from "@/features/storefront/storefront-shell";

/** Public storefront: home, products and policies share one header, contact dock and chat window. */
export default async function StorefrontLayout({ children }: { children: React.ReactNode }) {
	const staffSignedIn = Boolean(readSession((await cookies()).get(STAFF_COOKIE)?.value));
	return <StorefrontShell staffSignedIn={staffSignedIn}>{children}</StorefrontShell>;
}
