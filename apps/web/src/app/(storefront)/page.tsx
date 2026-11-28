import type { Metadata } from "next";
import { HomeView } from "@/features/storefront/home-view";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { meta } = await getMessages();
	return { title: meta.portalTitle, description: meta.portalDescription };
}

export default function HomePage() {
	return <HomeView />;
}
