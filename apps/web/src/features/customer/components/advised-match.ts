/**
 * Which product cards belong under which reply. A card is shown only where the assistant actually
 * advises the product, that is, names it together with a price. An address change or a greeting
 * must not bring back everything advised in earlier calls.
 */

const PRICE = /\d{1,3}(?:\.\d{3})+\s*(?:đ|đồng)|\d+\s*(?:triệu|nghìn|ngàn)/iu;

const fold = (value: string) => value.normalize("NFC").toLocaleLowerCase("vi");

function names(name: string): string[] {
	const full = fold(name);
	// "Máy lọc không khí AirPure Y" is usually said as "AirPure Y".
	const short = full.split(/\s+/).slice(-2).join(" ");
	return short.length >= 4 ? [full, short] : [full];
}

export function advisedByReply(
	advised: string[],
	catalog: { sku: string; name: string }[],
	replies: { id: string; text: string }[],
): Record<string, string[]> {
	const pending = new Set(advised);
	const result: Record<string, string[]> = {};
	for (const reply of replies) {
		if (!PRICE.test(reply.text)) continue;
		const said = fold(reply.text);
		for (const sku of pending) {
			const product = catalog.find((item) => item.sku === sku);
			if (!product || !names(product.name).some((name) => said.includes(name))) continue;
			(result[reply.id] ??= []).push(sku);
			pending.delete(sku); // one card per product, where it was first advised
		}
	}
	return result;
}
