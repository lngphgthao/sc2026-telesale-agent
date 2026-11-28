// Persist a staff account in the root .env without storing its plaintext password.
import { randomBytes, randomUUID, scryptSync } from "node:crypto";
import { existsSync, readFileSync, renameSync, unlinkSync, writeFileSync } from "node:fs";
import { createInterface } from "node:readline/promises";
import { fileURLToPath, pathToFileURL } from "node:url";
import path from "node:path";

export function accountEntry(username, name, role, password) {
	if (!/^[a-zA-Z0-9._-]+$/.test(username)) throw new Error("Use letters, digits, dots, underscores or hyphens for the username.");
	if ([name, role].some((value) => /[\r\n|;\"'\\$#]/.test(value))) throw new Error("Display name and role contain unsupported delimiters.");
	if (password.length < 10) throw new Error("Use at least 10 characters for the password.");
	const salt = randomBytes(16);
	const hash = scryptSync(password, salt, 64);
	return `${username.toLowerCase()}|${name}|${role}|${salt.toString("hex")}:${hash.toString("hex")}`;
}

export function saveAccount(envPath, entry) {
	const original = existsSync(envPath) ? readFileSync(envPath, "utf8") : "";
	const pattern = /^[ \t]*(?:export[ \t]+)?STAFF_ACCOUNTS[ \t]*=([^\r\n]*)/m;
	const match = original.match(pattern);
	let value = match?.[1].trim() ?? "";
	if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
		value = value.slice(1, -1);
	}
	const username = entry.split("|", 1)[0];
	if (value.split(";").some((item) => item.split("|", 1)[0].trim().toLowerCase() === username)) {
		throw new Error(`Account ${username} already exists; it was not changed.`);
	}
	const merged = [value, entry].filter(Boolean).join(";");
	const line = `STAFF_ACCOUNTS="${merged}"`;
	const newline = original.includes("\r\n") ? "\r\n" : "\n";
	const updated = match
		? original.replace(pattern, () => line)
		: original + (original && !original.endsWith("\n") ? newline : "") + line + newline;
	const temporary = `${envPath}.${randomUUID()}.tmp`;
	try {
		writeFileSync(temporary, updated, { flag: "wx", mode: 0o600 });
		renameSync(temporary, envPath);
	} finally {
		if (existsSync(temporary)) unlinkSync(temporary);
	}
}

async function main() {
	const args = process.argv.slice(2);
	const generate = args.includes("--generate");
	const [username = "admin", name = "Admin", role = "admin"] = args.filter((arg) => arg !== "--generate");
	let password;
	if (generate) {
		password = randomBytes(18).toString("base64url");
	} else {
		const rl = createInterface({ input: process.stdin, output: process.stderr });
		try { password = await rl.question("Password (at least 10 characters): "); }
		finally { rl.close(); }
	}
	const entry = accountEntry(username, name, role, password);
	const envPath = fileURLToPath(new URL("../../../.env", import.meta.url));
	saveAccount(envPath, entry);
	console.log(`Staff account saved to the root .env. Username: ${username.toLowerCase()}`);
	if (generate) console.log(`Generated password: ${password}`);
	console.log("Restart the frontend to load the account. The .env stores only the salted password hash.");
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
	main().catch((error) => { console.error(error.message); process.exitCode = 1; });
}
