import type { Metadata, Viewport } from "next";
import "./aurora.css";
import "./globals.css";
import { IconSprite } from "@/lib/icons";
import { LocaleProvider } from "@/lib/i18n/provider";
import { getLocale, getMessages } from "@/lib/i18n/server";
import { THEME_INIT_SCRIPT } from "@/lib/theme";

export async function generateMetadata(): Promise<Metadata> {
	const { meta } = await getMessages();
	return {
		title: meta.rootTitle,
		description: meta.rootDescription,
		icons: {
			icon: "data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22%3E%3Ctext y=%22.9em%22 font-size=%2290%22%3E🤖%3C/text%3E%3C/svg%3E",
		},
	};
}

export const viewport: Viewport = { themeColor: "#12163f" };

export default async function RootLayout({
	children,
}: Readonly<{ children: React.ReactNode }>) {
	const locale = await getLocale();
	return (
		<html lang={locale} suppressHydrationWarning>
			<head>
				<script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
			</head>
			<body>
				<IconSprite />
				<LocaleProvider initialLocale={locale}>{children}</LocaleProvider>
			</body>
		</html>
	);
}
