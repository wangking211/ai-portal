import { fetchPortalText } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET() {
  const payload = await fetchPortalText("/sitemap.xml");
  return new Response(payload.body, {
    status: payload.status,
    headers: {
      "content-type": payload.contentType || "application/xml",
      "cache-control": "no-store",
    },
  });
}
