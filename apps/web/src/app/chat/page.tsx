import type { Metadata } from "next";
import { CustomerExperience } from "@/features/conversations/customer/components/customer-experience";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { meta } = await getMessages();
	return { title: meta.customerTitle, description: meta.customerDescription };
}

export default function CustomerPage() {
	return <CustomerExperience />;
}
