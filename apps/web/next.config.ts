import fs from "node:fs";
import path from "node:path";
import type { NextConfig } from "next";

// Next chỉ tự đọc apps/web/.env*. Khi chạy cùng máy, đọc .env (key) rồi config.env (cấu hình)
// ở gốc repo. Chỉ copy các biến server cần dùng; key LLM và database không vào process của Next.
const ROOT_ENV_KEYS = [
	"BACKEND_URL",
	"BACKEND_INTERNAL_TOKEN",
	"ASR_PUBLIC_WS_URL",
	"STAFF_ACCOUNTS",
];

// Biến đã có trong process thắng .env, .env thắng config.env.
function loadRootEnv() {
	for (const name of [".env", "config.env"]) loadEnvFile(name);
}

function loadEnvFile(name: string) {
	const file = path.resolve(process.cwd(), "..", "..", name);
	if (!fs.existsSync(file)) return;
	for (const raw of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
		const line = raw.trim();
		if (!line || line.startsWith("#")) continue;
		const eq = line.indexOf("=");
		if (eq <= 0) continue;
		const key = line.slice(0, eq).trim();
		if (!ROOT_ENV_KEYS.includes(key) || process.env[key]) continue;
		let value = line.slice(eq + 1).trim();
		if (
			(value.startsWith('"') && value.endsWith('"')) ||
			(value.startsWith("'") && value.endsWith("'"))
		) {
			value = value.slice(1, -1);
		}
		process.env[key] = value;
	}
}

loadRootEnv();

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
