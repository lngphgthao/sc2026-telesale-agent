import { fmtVND } from "@/lib/api/api-data";
import type { Messages } from "@/lib/i18n";
import type { MemoryEvent } from "@/types/api";

type AdviceCopy = Messages["customer"]["advice"];

/** Internal bookkeeping facts (``_*``, deletion markers) never reach the UI. */
export function isPublicFact(key: string) {
	return !key.startsWith("_") && key !== "privacy_deletion";
}

export function factLabel(key: string, copy: AdviceCopy) {
	return copy.factLabels[key] ?? key.replace(/_/g, " ");
}

/** Human value for a profile fact; "" when the value has no readable form. */
export function factValue(key: string, value: unknown, copy: AdviceCopy) {
	if (typeof value === "boolean") return value ? copy.yes : copy.no;
	if (typeof value === "number") {
		if (key.endsWith("_vnd")) return fmtVND(value);
		if (key.endsWith("_m2")) return `${value} m²`;
		return String(value);
	}
	if (typeof value === "string") return value;
	if (Array.isArray(value) && value.every((item) => typeof item === "string"))
		return value.join(", ");
	return "";
}

const FACT_WRITES = new Set<MemoryEvent["kind"]>(["fact_set", "fact_superseded"]);

/** Latest write per fact key: where (session, turn) the customer said it, and what it replaced. */
export function factSources(events: MemoryEvent[]) {
	const sources = new Map<string, MemoryEvent>();
	for (const event of events) {
		if (!event.key || !FACT_WRITES.has(event.kind)) continue;
		const known = sources.get(event.key);
		if (!known || (event.occurred_at ?? "") > (known.occurred_at ?? ""))
			sources.set(event.key, event);
	}
	return sources;
}

/**
 * How a citation names its session: the day it was said ("13/10"), which an agent can say back
 * to the customer. Falls back to the tail of the id; the full id stays in the title.
 */
export function sessionHandle(event: Pick<MemoryEvent, "session_id" | "occurred_at">) {
	const date = event.occurred_at ? new Date(event.occurred_at) : null;
	if (date && !Number.isNaN(date.getTime())) {
		const two = (n: number) => String(n).padStart(2, "0");
		return `${two(date.getDate())}/${two(date.getMonth() + 1)}`;
	}
	const id = event.session_id ?? "";
	return id.length > 10 ? `…${id.slice(-6)}` : id;
}
