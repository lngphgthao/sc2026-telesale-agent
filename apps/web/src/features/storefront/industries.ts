/** Product groups, by the first segment of a catalog category ("gia-dung/quat" → "gia-dung"). */
export const INDUSTRIES = ["gia-dung", "me-be", "thoi-trang"] as const;
export type Industry = (typeof INDUSTRIES)[number];

/** English slugs for the `?category=` query on /products; the data keeps its Vietnamese keys. */
export const CATEGORY_SLUG: Record<Industry, string> = {
	"gia-dung": "home-appliances",
	"me-be": "mother-baby",
	"thoi-trang": "fashion",
};

export function industryFromSlug(slug: unknown): Industry | undefined {
	return INDUSTRIES.find((item) => CATEGORY_SLUG[item] === slug);
}

export function industryOf(category: string | null | undefined): Industry | undefined {
	return INDUSTRIES.find((item) => (category ?? "").startsWith(item));
}
