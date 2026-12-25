import { NextRequest, NextResponse } from "next/server";

function stagingDenied() {
  return new NextResponse("staging access required", {
    status: 401,
    headers: { "Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow" },
  });
}

export function middleware(request: NextRequest) {
  const host = (request.headers.get("host") || "").split(":")[0];
  const path = request.nextUrl.pathname;
  if (process.env.APP_ENV === "staging") {
    const expected = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
    const provided =
      request.headers.get("x-portal-staging-token") || request.cookies.get("portal_staging_access")?.value || "";
    if (!expected || provided !== expected) {
      return stagingDenied();
    }
  }
  if (host.startsWith("app.") && (path === "/" || path === "")) {
    return NextResponse.redirect(new URL("/workspace", request.url));
  }
  if (host.startsWith("admin.") && (path === "/" || path === "")) {
    return NextResponse.redirect(new URL("/admin", request.url));
  }
  const response = NextResponse.next();
  if (process.env.APP_ENV === "staging") {
    const expected = process.env.AI_PORTAL_STAGING_ACCESS_TOKEN || "";
    response.cookies.set("portal_staging_access", expected, {
      httpOnly: true,
      secure: true,
      sameSite: "lax",
      path: "/",
    });
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  if (path.startsWith("/admin/preview")) {
    response.headers.set("Cache-Control", "private, no-store");
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  return response;
}

export const config = {
  matcher: ["/", "/admin/preview", "/((?!_next/static|_next/image|favicon.ico).*)"],
};
