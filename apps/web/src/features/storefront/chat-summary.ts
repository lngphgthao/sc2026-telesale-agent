/** Compact call-brief dates in the shop's timezone; date-only values stay date-only. */
export function formatBriefDate(value: string) {
	if (!value) return "—";
	const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
	const date = new Date(dateOnly ? `${value}T00:00:00+07:00` : value);
	if (Number.isNaN(date.getTime())) return "—";
	const parts = Object.fromEntries(new Intl.DateTimeFormat("vi-VN", {
		timeZone: "Asia/Ho_Chi_Minh",
		day: "2-digit",
		month: "2-digit",
		...(dateOnly ? {} : { hour: "2-digit", minute: "2-digit", hourCycle: "h23" as const }),
	}).formatToParts(date).map((part) => [part.type, part.value]));
	const day = `${parts.day}/${parts.month}`;
	return dateOnly ? day : `${day} · ${parts.hour}:${parts.minute}`;
}
