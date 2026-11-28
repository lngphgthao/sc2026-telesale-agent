// Prints a STAFF_ACCOUNTS entry for one staff member.
// usage (from apps/web/): node scripts/hash-password.mjs <username> "<Display name>" "<role>"
// The password is read from the prompt, so it never lands in shell history.
import { randomBytes, scryptSync } from "node:crypto";
import { createInterface } from "node:readline/promises";

const [username, name = username, role = ""] = process.argv.slice(2);
if (!username) {
	console.error('usage: node scripts/hash-password.mjs <username> "<Display name>" "<role>"');
	process.exit(1);
}
const rl = createInterface({ input: process.stdin, output: process.stderr });
const password = await rl.question("Password: ");
rl.close();
if (password.length < 10) {
	console.error("Use at least 10 characters.");
	process.exit(1);
}
const salt = randomBytes(16);
const hash = scryptSync(password, salt, 64);
console.log(`${username}|${name}|${role}|${salt.toString("hex")}:${hash.toString("hex")}`);
