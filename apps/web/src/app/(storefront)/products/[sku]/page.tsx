import type { Metadata } from "next";
import { ProductDetailView } from "@/features/storefront/product-detail-view";
import { loadCatalog } from "@/lib/api/catalog.server";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { storefront } = await getMessages();
	return { title: storefront.productsMeta };
}

export default async function ProductPage({ params }: { params: Promise<{ sku: string }> }) {
	const [{ sku }, catalog] = await Promise.all([params, loadCatalog()]);
	return <ProductDetailView sku={decodeURIComponent(sku)} initialProducts={catalog} />;
}
