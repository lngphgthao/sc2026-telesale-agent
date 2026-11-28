"use client";

import { useEffect, useRef, useState } from "react";
import type { Product } from "@/types/api";

/** Glyph per industry, shown while a product has no photo yet. */
const INDUSTRY_GLYPH: Record<string, string> = {
	"gia-dung": "⌂",
	"thoi-trang": "◇",
	"me-be": "♡",
};

/** Photos live at ``public/products/<SKU>.webp``; a discontinued SKU shows its successor's photo. */
export function productPhotoSrc(product: Pick<Product, "sku" | "discontinued" | "successor_sku">, color?: string | null) {
	const sku = product.discontinued && product.successor_sku ? product.successor_sku : product.sku;
	return `/products/${sku}${color ? `-${encodeURIComponent(color)}` : ""}.webp`;
}

/**
 * Square product thumbnail. Missing or broken photos fall back to the industry glyph, so the
 * catalog renders the same before and after the photo set is added.
 */
export function ProductImage({
	product,
	className = "",
	priority = false,
	color,
}: {
	product: Pick<Product, "sku" | "category" | "discontinued" | "successor_sku">;
	className?: string;
	/** Above-the-fold image: load now and at high priority instead of lazily. */
	priority?: boolean;
	color?: string | null;
}) {
	const colorSrc = productPhotoSrc(product, color);
	const [failedColorSrc, setFailedColorSrc] = useState<string | null>(null);
	const src = failedColorSrc === colorSrc ? productPhotoSrc(product) : colorSrc;
	const [failedSrc, setFailedSrc] = useState<string | null>(null);
	const img = useRef<HTMLImageElement>(null);
	// An error that fired before hydration never reaches onError; check the element once mounted.
	useEffect(() => {
		const el = img.current;
		if (el && el.complete && el.naturalWidth === 0) {
			if (color && src === colorSrc) setFailedColorSrc(colorSrc);
			else setFailedSrc(src);
		}
	}, [src, color, colorSrc]);
	const industry = (product.category ?? "").split("/")[0];
	const failed = failedSrc === src;
	return (
		<div
			className={`catalog-art overflow-hidden ${failed ? "" : "bg-[#f4f7ff] p-0"} ${className}`}
			data-industry={industry || undefined}
			aria-hidden="true"
		>
			{failed ? (
				(INDUSTRY_GLYPH[industry] ?? "▤")
			) : (
				// Plain <img>: the files are pre-sized 800px WebP, no optimizer pass needed.
				<img
					ref={img}
					src={src}
					alt=""
					loading={priority ? "eager" : "lazy"}
					fetchPriority={priority ? "high" : undefined}
					decoding="async"
					className="size-full object-cover"
					onError={() => {
						if (color && src === colorSrc) setFailedColorSrc(colorSrc);
						else setFailedSrc(src);
					}}
				/>
			)}
		</div>
	);
}
