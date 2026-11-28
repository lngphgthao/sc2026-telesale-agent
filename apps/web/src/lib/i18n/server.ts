import { cookies } from "next/headers";
import { LOCALE_COOKIE, MESSAGES, parseLocale, type Locale, type Messages } from ".";

export async function getLocale(): Promise<Locale> {
	return parseLocale((await cookies()).get(LOCALE_COOKIE)?.value);
}

export async function getMessages(): Promise<Messages> {
	return MESSAGES[await getLocale()];
}
