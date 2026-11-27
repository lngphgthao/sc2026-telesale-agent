import fs from "node:fs";
import path from "node:path";
import type { NextConfig } from "next";

// Next chỉ tự đọc frontend/.env*. Khi chạy cùng máy, đọc .env (key) rồi config.env (cấu hình)
// ở gốc repo. Chỉ copy ba biến này; key LLM và database không vào process của Next.
const ROOT_ENV_KEYS = [
	"BACKEND_URL",
	"BACKEND_INTERNAL_TOKEN",
	"ASR_PUBLIC_WS_URL",
];

// Biến đã có trong process thắng .env, .env thắng config.env.
function loadRootEnv() {
	for (const name of [".env", "config.env"]) loadEnvFile(name);
}

function loadEnvFile(name: string) {
	const file = path.resolve(process.cwd(), "..", name);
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
