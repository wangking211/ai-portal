import { fetchPortalText } from "@/lib/api";

export const dynamic = "force-dynamic";

export async function GET() {
  const payload = await fetchPortalText("/robots.txt");
  return new Response(payload.body, {
    status: payload.status,
    headers: {
      "content-type": payload.contentType || "text/plain",
      "cache-control": "no-store",
    },
  });
}
