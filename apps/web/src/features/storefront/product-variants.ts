import type { Product } from "@/types/api";

type Variant = Product["variants"][number];

/** Keep the size when changing color; otherwise prefer an available variant of that color. */
export function variantForColor(variants: Variant[], color: string, size?: string | null) {
	const matches = variants.filter((variant) => variant.color === color);
	return matches.find((variant) => variant.size === size)
		?? matches.find((variant) => variant.stock > 0)
		?? matches[0];
}

export function variantPrice(basePrice: number | null, variant?: Variant) {
	return basePrice == null ? null : basePrice + (variant?.price_delta_vnd ?? 0);
}
