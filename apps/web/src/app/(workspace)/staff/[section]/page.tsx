import { notFound } from "next/navigation";

/** One loader per section, so each staff page ships only the view it shows. */
const SECTION_VIEWS = {
	customers: () => import("@/features/chat/components/view-customers").then((m) => m.CustomersView),
	products: () => import("@/features/chat/components/view-products").then((m) => m.ProductsView),
	promotions: () => import("@/features/chat/components/view-promotions").then((m) => m.PromotionsView),
	policies: () => import("@/features/chat/components/view-policies").then((m) => m.PoliciesView),
	"knowledge-gaps": () => import("@/features/chat/components/view-knowledge-gaps").then((m) => m.KnowledgeGapsView),
	evaluation: () => import("@/features/chat/components/view-evaluation").then((m) => m.EvaluationView),
} as const;

export function generateStaticParams() {
	return Object.keys(SECTION_VIEWS).map((section) => ({ section }));
}

export default async function SectionPage({
	params,
}: {
	params: Promise<{ section: string }>;
}) {
	const { section } = await params;
	const load = SECTION_VIEWS[section as keyof typeof SECTION_VIEWS];
	if (!load) notFound();
	const View = await load();
	return <View />;
}
