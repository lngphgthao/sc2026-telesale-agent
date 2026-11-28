import { readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { spawnSync } from "node:child_process";

// Enumerate files here so Windows and Unix shells run the same suite.
const directory = new URL("../tests/", import.meta.url);
const tests = readdirSync(directory).filter((name) => name.endsWith(".test.mjs")).sort();
if (!tests.length) throw new Error("No frontend tests found");
const result = spawnSync(process.execPath, [
	"--experimental-strip-types", "--test",
	...tests.map((name) => fileURLToPath(new URL(name, directory))),
], { stdio: "inherit" });
if (result.error) throw result.error;
process.exitCode = result.status ?? 1;
