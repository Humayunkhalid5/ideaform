import { NextResponse, type NextRequest } from "next/server";

/** Signed-out visitors go to /login. The admin API sets the non-HttpOnly CSRF cookie for as
 * long as the session lives; the real check is the API's, this only avoids a flash of an
 * empty portal. */
const PUBLIC = [/^\/login(\/|$)/, /^\/invite\//];

export function middleware(request: NextRequest) {
  const { pathname, search } = request.nextUrl;
  if (PUBLIC.some((re) => re.test(pathname))) return NextResponse.next();
  if (!request.cookies.get("if_admin_csrf")) {
    const url = request.nextUrl.clone();
    url.pathname = "/login";
    url.search = pathname === "/" ? "" : `?next=${encodeURIComponent(pathname + search)}`;
    return NextResponse.redirect(url);
  }
  return NextResponse.next();
}

export const config = {
  matcher: ["/((?!_next/|icon.svg|robots.txt|favicon.ico).*)"],
};
