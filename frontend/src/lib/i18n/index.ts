import { en, type Messages } from "./en";
import { vi } from "./vi";

export type { Messages } from "./en";
export type Locale = "vi" | "en";

/** Cookie để server render đúng ngôn ngữ ngay lượt đầu, tránh nháy chữ khi hydrate. */
export const LOCALE_COOKIE = "sc.locale";
export const DEFAULT_LOCALE: Locale = "vi";

export const MESSAGES: Record<Locale, Messages> = { vi, en };

export function parseLocale(value: string | null | undefined): Locale {
	return value === "en" || value === "vi" ? value : DEFAULT_LOCALE;
}
