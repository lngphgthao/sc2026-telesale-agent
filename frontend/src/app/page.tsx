import type { Metadata } from "next";
import { AccountChooser } from "@/features/portal/components/account-chooser";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { meta } = await getMessages();
	return { title: meta.portalTitle, description: meta.portalDescription };
}

export default function PortalPage() {
	return <AccountChooser />;
}
