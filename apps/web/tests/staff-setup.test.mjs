import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";
import { accountEntry, saveAccount } from "../scripts/setup-staff.mjs";
import { authConfigured, verifyPassword } from "../src/features/authentication/auth.ts";

test("setup saves a salted hash accepted by the actual sign-in verifier", (t) => {
	const directory = mkdtempSync(path.join(tmpdir(), "sc2026-staff-"));
	t.after(() => rmSync(directory, { recursive: true, force: true }));
	const envPath = path.join(directory, ".env");
	writeFileSync(envPath, "# Keep existing configuration\r\nBACKEND_URL=http://localhost:8000\r\n");
	const password = "staff-test-password";
	const entry = accountEntry("Admin", "Demo Admin", "admin", password);
	saveAccount(envPath, entry);
	const result = readFileSync(envPath, "utf8");
	assert.match(result, /BACKEND_URL=http:\/\/localhost:8000\r\n/);
	assert.ok(!result.includes(password));
	const before = process.env.STAFF_ACCOUNTS;
	t.after(() => { if (before === undefined) delete process.env.STAFF_ACCOUNTS; else process.env.STAFF_ACCOUNTS = before; });
	process.env.STAFF_ACCOUNTS = entry;
	assert.equal(authConfigured(), true);
	assert.deepEqual(verifyPassword("admin", password), { username: "admin", name: "Demo Admin", role: "admin" });
	assert.equal(verifyPassword("admin", "wrong-password"), null);
	assert.throws(() => saveAccount(envPath, entry), /already exists/);
	assert.equal(readFileSync(envPath, "utf8"), result);
	const other = accountEntry("staff2", "Other Staff", "staff", "another-test-password");
	saveAccount(envPath, other);
	assert.ok(readFileSync(envPath, "utf8").includes(`${entry};${other}`));
});

test("setup rejects short passwords and dotenv / account delimiter injection", () => {
	assert.throws(() => accountEntry("admin", "Admin", "admin", "short"), /10 characters/);
	assert.throws(() => accountEntry("bad|name", "Admin", "admin", "valid-test-password"), /username/);
	assert.throws(() => accountEntry("admin", "Admin\nOTHER=1", "admin", "valid-test-password"), /delimiters/);
});
