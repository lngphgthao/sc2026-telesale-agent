"use client";

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { LOCALE_COOKIE, MESSAGES, type Locale, type Messages } from ".";

type I18nCtx = { locale: Locale; t: Messages; setLocale: (locale: Locale) => void };

const Ctx = createContext<I18nCtx | null>(null);
const ONE_YEAR_S = 60 * 60 * 24 * 365;

export function LocaleProvider({ initialLocale, children }: { initialLocale: Locale; children: ReactNode }) {
	const router = useRouter();
	const [locale, setLocaleState] = useState(initialLocale);
	const setLocale = useCallback(
		(next: Locale) => {
			setLocaleState(next);
			document.documentElement.lang = next;
			document.cookie = `${LOCALE_COOKIE}=${next}; path=/; max-age=${ONE_YEAR_S}; samesite=lax`;
			// Metadata (tiêu đề tab) do server render theo cookie.
			router.refresh();
		},
		[router],
	);
	const value = useMemo(() => ({ locale, t: MESSAGES[locale], setLocale }), [locale, setLocale]);
	return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useI18n() {
	const value = useContext(Ctx);
	if (!value) throw new Error("useI18n must be used inside LocaleProvider");
	return value;
}

const OPTIONS: { value: Locale; label: string; name: string }[] = [
	{ value: "vi", label: "VI", name: "Tiếng Việt" },
	{ value: "en", label: "EN", name: "English" },
];

/** Nút chọn VI/EN; tên ngôn ngữ luôn viết bằng chính ngôn ngữ đó. */
export function LanguageToggle({ className = "" }: { className?: string }) {
	const { locale, t, setLocale } = useI18n();
	return (
		<div className={`lang-toggle ${className}`} role="group" aria-label={t.common.languageAria}>
			{OPTIONS.map((option) => (
				<button
					key={option.value}
					type="button"
					lang={option.value}
					aria-pressed={locale === option.value}
					title={option.name}
					onClick={() => setLocale(option.value)}
				>
					{option.label}
				</button>
			))}
		</div>
	);
}
