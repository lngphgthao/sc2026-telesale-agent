import type { Metadata } from "next";
import { PoliciesView } from "@/features/storefront/policies-view";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { storefront } = await getMessages();
	return { title: storefront.policiesMeta, description: storefront.policies.lede };
}

export default function PoliciesPage() {
	return <PoliciesView />;
}
