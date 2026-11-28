import { NextResponse, type NextRequest } from "next/server";
import { STAFF_COOKIE, readSession } from "@/features/authentication/auth";

/**
 * Staff pages require a valid signed session cookie; anything else goes to the home page with the
 * staff sign-in modal open.
 * Customer pages and the /api proxy are not gated here (customers use /api too).
 */
export function proxy(request: NextRequest) {
	if (readSession(request.cookies.get(STAFF_COOKIE)?.value)) return NextResponse.next();
	const url = new URL("/", request.url);
	url.searchParams.set("signin", "staff");
	url.searchParams.set("next", request.nextUrl.pathname + request.nextUrl.search);
	const response = NextResponse.redirect(url);
	response.cookies.delete(STAFF_COOKIE);
	return response;
}

export const config = {
	matcher: ["/staff", "/staff/:path*"],
};
