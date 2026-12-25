import { NextRequest } from "next/server";
import { proxyToPortal } from "@/lib/proxy";

async function handle(request: NextRequest, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  return proxyToPortal(request, `/api/${path.join("/")}`);
}

export const GET = handle;
export const HEAD = handle;
export const POST = handle;
export const PUT = handle;
export const PATCH = handle;
export const DELETE = handle;
