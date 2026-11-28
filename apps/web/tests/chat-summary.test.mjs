import assert from "node:assert/strict";
import test from "node:test";
import { formatBriefDate } from "../src/features/storefront/chat-summary.ts";

test("brief dates are compact, omit invented times, and convert timestamps to Vietnam time", () => {
	assert.equal(formatBriefDate("2026-11-27"), "27/11");
	assert.match(formatBriefDate("2026-11-27T20:05:00Z"), /03:05/);
	assert.match(formatBriefDate("2026-11-27T20:05:00Z"), /28\/11/);
	assert.doesNotMatch(formatBriefDate("2026-11-27T20:05:00Z"), /2026|:00/);
	assert.equal(formatBriefDate(""), "—");
	assert.equal(formatBriefDate("not-a-date"), "—");
});
