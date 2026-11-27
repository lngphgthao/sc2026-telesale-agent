import type { Metadata, Viewport } from "next";
import "./globals.css";
import { CursorGlow } from "@/lib/cursor-glow";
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
			icon: [
				{ url: "/favicon/favicon.svg", type: "image/svg+xml" },
				{
					url: "/favicon/favicon-32x32.png",
					sizes: "32x32",
					type: "image/png",
				},
				{
					url: "/favicon/favicon-16x16.png",
					sizes: "16x16",
					type: "image/png",
				},
				{ url: "/favicon/favicon.ico" },
			],
			apple: "/favicon/apple-touch-icon.png",
		},
	};
}

export const viewport: Viewport = {
	themeColor: [
		{ media: "(prefers-color-scheme: light)", color: "#eaf1ff" },
		{ media: "(prefers-color-scheme: dark)", color: "#060a22" },
	],
};

/** Faces used above the fold (body 400/600, display headings); other weights load on demand. */
const PRELOAD_FONTS = [
	"be-vietnam-pro-vietnamese-400-normal",
	"be-vietnam-pro-latin-400-normal",
	"be-vietnam-pro-vietnamese-600-normal",
	"be-vietnam-pro-latin-600-normal",
	"bricolage-grotesque-vietnamese-wght-normal",
	"bricolage-grotesque-latin-wght-normal",
];

export default async function RootLayout({
	children,
}: Readonly<{ children: React.ReactNode }>) {
	const locale = await getLocale();
	return (
		<html lang={locale} suppressHydrationWarning>
			<head>
				{PRELOAD_FONTS.map((name) => (
					<link
						key={name}
						rel="preload"
						href={`/fonts/${name}.woff2`}
						as="font"
						type="font/woff2"
						crossOrigin=""
					/>
				))}
				<script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
			</head>
			<body>
				<IconSprite />
				<CursorGlow />
				<LocaleProvider initialLocale={locale}>{children}</LocaleProvider>
			</body>
		</html>
	);
}
