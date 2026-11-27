import type { NextConfig } from "next";

const nextConfig: NextConfig = {
	reactStrictMode: true,
	output: "standalone",
	turbopack: {
		root: process.cwd(),
	},
	// Old addresses (Vietnamese slugs, the flat staff routes, /customer) keep working. /products and
	// /policies changed owner (staff → storefront), so their old staff meaning cannot be redirected.
	async redirects() {
		const category = (slug: string, value: string) => ({
			source: "/san-pham",
			has: [{ type: "query" as const, key: "nhom", value: slug }],
			destination: `/products?category=${value}`,
			permanent: false,
		});
		const moved = (source: string, destination: string) => ({ source, destination, permanent: false });
		return [
			category("gia-dung", "home-appliances"),
			category("me-be", "mother-baby"),
			category("thoi-trang", "fashion"),
			moved("/san-pham", "/products"),
			moved("/shop", "/products"),
			moved("/chinh-sach", "/policies"),
			moved("/customer", "/chat"),
			moved("/customer/login", "/chat/start"),
			moved("/customer/guest", "/chat/guest"),
			moved("/workspace", "/staff"),
			moved("/customers", "/staff/customers"),
			moved("/promotions", "/staff/promotions"),
			moved("/knowledge-gaps", "/staff/knowledge-gaps"),
			moved("/evaluation", "/staff/evaluation"),
			moved("/staff/login", "/?signin=staff"),
		];
	},
	// Font files never change in place: rename the file when replacing a font.
	async headers() {
		return [
			{
				source: "/fonts/:path*",
				headers: [
					{
						key: "Cache-Control",
						value: "public, max-age=31536000, immutable",
					},
				],
			},
		];
	},
};
export default nextConfig;
