import type { Metadata } from "next";
import { industryFromSlug } from "@/features/storefront/industries";
import { ProductsView } from "@/features/storefront/products-view";
import { loadCatalog } from "@/lib/api/catalog.server";
import { getMessages } from "@/lib/i18n/server";

export async function generateMetadata(): Promise<Metadata> {
	const { storefront } = await getMessages();
	return { title: storefront.productsMeta, description: storefront.products.lede };
}

export default async function ProductsPage({ searchParams }: { searchParams: Promise<{ category?: string | string[] }> }) {
	const [{ category }, catalog] = await Promise.all([searchParams, loadCatalog()]);
	return <ProductsView initialIndustry={industryFromSlug(category)} initialProducts={catalog} />;
}
