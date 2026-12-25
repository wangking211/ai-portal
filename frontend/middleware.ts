import { NextRequest, NextResponse } from "next/server";

export function middleware(request: NextRequest) {
  const host = (request.headers.get("host") || "").split(":")[0];
  const path = request.nextUrl.pathname;
  if (host.startsWith("app.") && (path === "/" || path === "")) {
    return NextResponse.redirect(new URL("/workspace", request.url));
  }
  if (host.startsWith("admin.") && (path === "/" || path === "")) {
    return NextResponse.redirect(new URL("/admin", request.url));
  }
  const response = NextResponse.next();
  if (path.startsWith("/admin/preview")) {
    response.headers.set("Cache-Control", "private, no-store");
    response.headers.set("X-Robots-Tag", "noindex, nofollow");
  }
  return response;
}

export const config = {
  matcher: ["/", "/admin/preview"],
};
