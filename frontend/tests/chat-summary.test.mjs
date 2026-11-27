import assert from "node:assert/strict";
import test from "node:test";
import { recentAdvisedSkus } from "../src/features/customer/components/advised-match.ts";
import { formatBriefDate } from "../src/features/storefront/chat-summary.ts";

test("recent advice follows latest reply, removes duplicates, omits missing products, and caps at three", () => {
	const catalog = ["A", "B", "C", "D"].map((sku) => ({ sku, name: `Sản phẩm ${sku}` }));
	assert.deepEqual(recentAdvisedSkus(["A", "B", "A", "C", "D"], catalog, [
		{ id: "1", text: "Sản phẩm B: 100.000đ" },
		{ id: "2", text: "Sản phẩm C: 200.000đ" },
		{ id: "3", text: "Sản phẩm B: 150.000đ" },
	]), ["B", "C", "A"]);
	assert.deepEqual(recentAdvisedSkus(["missing", "D", "D", "A", "C", "B"], catalog, []), ["D", "A", "C"]);
	assert.deepEqual(recentAdvisedSkus([], catalog, []), []);
});

test("brief dates are compact, omit invented times, and convert timestamps to Vietnam time", () => {
	assert.equal(formatBriefDate("2026-11-27"), "27/11");
	assert.match(formatBriefDate("2026-11-27T20:05:00Z"), /03:05/);
	assert.match(formatBriefDate("2026-11-27T20:05:00Z"), /28\/11/);
	assert.doesNotMatch(formatBriefDate("2026-11-27T20:05:00Z"), /2026|:00/);
	assert.equal(formatBriefDate(""), "—");
	assert.equal(formatBriefDate("not-a-date"), "—");
});
