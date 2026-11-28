"use server";

import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import {
	SESSION_TTL_S,
	STAFF_COOKIE,
	authConfigured,
	createSessionToken,
	safeNext,
	verifyPassword,
} from "./auth";
import { isHttps } from "@/lib/secure-cookie";

export type SignInError = "missing" | "invalid" | "unconfigured";

/** Slows repeated guessing a little; a real deployment also needs per-IP rate limiting. */
const FAILURE_DELAY_MS = 600;

export async function signIn(
	_previous: SignInError | null,
	form: FormData,
): Promise<SignInError | null> {
	if (!authConfigured()) return "unconfigured";
	const username = String(form.get("username") ?? "").trim();
	const password = String(form.get("password") ?? "");
	if (!username || !password) return "missing";
	const staff = verifyPassword(username, password);
	if (!staff) {
		await new Promise((resolve) => setTimeout(resolve, FAILURE_DELAY_MS));
		return "invalid";
	}
	(await cookies()).set(STAFF_COOKIE, createSessionToken(staff.username), {
		httpOnly: true,
		secure: isHttps(await headers()),
		sameSite: "lax",
		path: "/",
		maxAge: SESSION_TTL_S,
	});
	redirect(safeNext(form.get("next")));
}

export async function signOut() {
	(await cookies()).delete(STAFF_COOKIE);
	redirect("/");
}
