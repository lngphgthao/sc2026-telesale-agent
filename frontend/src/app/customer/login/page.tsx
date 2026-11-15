import type { Metadata } from "next";
import { CustomerLogin } from "@/features/portal/components/customer-login";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { meta } = await getMessages();
	return { title: meta.loginTitle, description: meta.loginDescription };
}

export default function CustomerLoginPage() {
	return <CustomerLogin />;
}
