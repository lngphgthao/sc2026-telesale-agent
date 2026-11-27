import assert from "node:assert/strict";
import { readFileSync, existsSync } from "node:fs";
import test from "node:test";
import { variantForColor, variantPrice } from "../src/features/storefront/product-variants.ts";

const { products } = JSON.parse(readFileSync(new URL("../../BTC-cap-nhat-11-2026/catalog/products.json", import.meta.url), "utf8"));

test("every catalog color and size selects the exact variant, price, and existing color photo", () => {
	for (const product of products) {
		for (const variant of product.variants) {
			const selected = variantForColor(product.variants, variant.color, variant.size);
			assert.equal(selected.variant_sku, variant.variant_sku);
			assert.equal(variantPrice(product.list_price_vnd, selected), product.list_price_vnd + variant.price_delta_vnd);
			assert.ok(existsSync(new URL(`../public/products/${product.sku}-${encodeURIComponent(variant.color)}.webp`, import.meta.url)));
		}
	}
});

test("switching colors preserves a sold-out size and falls back only for a missing combination", () => {
	const variants = [
		{ variant_sku: "black-M", color: "den", size: "M", stock: 0, price_delta_vnd: 0 },
		{ variant_sku: "black-L", color: "den", size: "L", stock: 2, price_delta_vnd: 50000 },
	];
	assert.equal(variantForColor(variants, "den", "M").variant_sku, "black-M");
	assert.equal(variantForColor(variants, "den", "XL").variant_sku, "black-L");
	assert.equal(variantForColor(variants.map((v) => ({ ...v, stock: 0 })), "den", "XL").variant_sku, "black-M");
	assert.equal(variantForColor(variants, "trang", "M"), undefined);
});

test("price changes back from a surcharge and keeps unknown prices unknown", () => {
	assert.equal(variantPrice(200000, { price_delta_vnd: 50000 }), 250000);
	assert.equal(variantPrice(200000, { price_delta_vnd: 0 }), 200000);
	assert.equal(variantPrice(null, { price_delta_vnd: 50000 }), null);
	assert.equal(variantPrice(200000), 200000);
});
