import { backendHeaders, backendUrl } from "@/lib/api/backend";
import type { Product, ProductsPage } from "@/types/api";

/**
 * The public catalog, read on the server so /products and /products/[sku] arrive with their
 * content already in the HTML (no loading state, no layout shift). Next caches the backend
 * response for five minutes, like the client cache did. Returns null when the backend is down;
 * the views then fall back to fetching in the browser.
 */
export async function loadCatalog(): Promise<Product[] | null> {
	try {
		const res = await fetch(`${backendUrl}/api/products?limit=100`, {
			headers: backendHeaders({ accept: "application/json" }),
			next: { revalidate: 300 },
			signal: AbortSignal.timeout(8000),
		});
		if (!res.ok) return null;
		return ((await res.json()) as ProductsPage).data;
	} catch (error) {
		console.error("Catalog request failed", error);
		return null;
	}
}
