"use client";

import { useEffect, useState } from "react";
import { CustomerExperience } from "@/features/conversations/customer/components/customer-experience";
import { ensureGuestSession } from "@/features/authentication/portal/session";
import type { CustomerSession } from "@/features/authentication/portal/types";
import { useI18n } from "@/lib/i18n/provider";

export default function GuestCustomerPage() {
	const { t } = useI18n();
	const [session, setSession] = useState<CustomerSession | null>(null);

	useEffect(() => {
		setSession(ensureGuestSession(t.channels.Guest.label));
	}, [t.channels.Guest.label]);

	if (!session) {
		return (
			<div
				className="empty"
				style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}
			>
				{t.customer.opening}
			</div>
		);
	}

	return <CustomerExperience initialSession={session} />;
}
