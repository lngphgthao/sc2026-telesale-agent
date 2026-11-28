import assert from "node:assert/strict";
import test from "node:test";

import { advisedByReply } from "../src/features/conversations/customer/components/advised-match.ts";

const catalog = [
	{ sku: "SKU-AF-XM", name: "Nồi chiên không dầu Xiaomi 4.5L" },
	{ sku: "SKU-AF-4L", name: "Nồi chiên không dầu Lock&Lock 4L" },
];
const advised = ["SKU-AF-4L", "SKU-AF-XM", "SKU-AF-XM"];

test("an address change shows no product cards", () => {
	const replies = [{ id: "1", text: "Dạ em đã đổi địa chỉ giao hàng của đơn OD517693 rồi ạ, không phát sinh phí." }];
	assert.deepEqual(advisedByReply(advised, catalog, replies), {});
});

test("a card appears once, under the reply that first quotes the product", () => {
	const replies = [
		{ id: "1", text: "Dạ đơn của mình là nồi chiên không dầu Xiaomi 4.5L, chưa giao ạ." },
		{ id: "2", text: "Nồi chiên không dầu Xiaomi 4.5L hiện giá 1.590.000 đồng ạ." },
		{ id: "3", text: "Xiaomi 4.5L giá 1.590.000 đồng, còn Lock&Lock 4L giá 1.890.000đ ạ." },
	];
	assert.deepEqual(advisedByReply(advised, catalog, replies), { 2: ["SKU-AF-XM"], 3: ["SKU-AF-4L"] });
});
