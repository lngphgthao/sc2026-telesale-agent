import type { Metadata, Viewport } from "next";
import "./aurora.css";
import "./globals.css";
import { IconSprite } from "@/lib/icons";
import { THEME_INIT_SCRIPT } from "@/lib/theme";

export const metadata: Metadata = {
	title: "SC2026 · Customer Service Workspace",
	description:
		"Trợ lý AI tư vấn sản phẩm, báo giá và chính sách bán hàng thông minh.",
	icons: {
		icon: "data:image/svg+xml,%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 viewBox=%220 0 100 100%22%3E%3Ctext y=%22.9em%22 font-size=%2290%22%3E🤖%3C/text%3E%3C/svg%3E",
	},
};

export const viewport: Viewport = { themeColor: "#12163f" };

export default function RootLayout({
	children,
}: Readonly<{ children: React.ReactNode }>) {
	return (
		<html lang="vi" suppressHydrationWarning>
			<head>
				<script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
			</head>
			<body>
				<IconSprite />
				{children}
			</body>
		</html>
	);
}
