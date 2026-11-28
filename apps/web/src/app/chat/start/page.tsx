import type { Metadata } from "next";
import { CustomerLogin } from "@/features/authentication/portal/components/customer-login";
import { LOGIN_CUSTOMER_CHANNELS, type LoginCustomerChannel } from "@/features/authentication/portal/types";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { meta } = await getMessages();
	return { title: meta.loginTitle, description: meta.loginDescription };
}

export default async function CustomerLoginPage({
	searchParams,
}: {
	searchParams: Promise<{ channel?: string }>;
}) {
	const { channel } = await searchParams;
	const initial = (LOGIN_CUSTOMER_CHANNELS as readonly string[]).includes(channel ?? "")
		? (channel as LoginCustomerChannel)
		: null;
	return <CustomerLogin initialChannel={initial} />;
}
