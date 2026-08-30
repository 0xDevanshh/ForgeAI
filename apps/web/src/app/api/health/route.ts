import { NextResponse } from "next/server";

/**
 * Liveness probe for the keep-alive workflow
 * (.github/workflows/keep-render-alive.yml).
 *
 * Deliberately touches nothing — no Postgres, no Redis, no upstream service,
 * no auth. Its only job is to prove the Next.js process is awake and serving,
 * so it must not fail (or hang) because a dependency is down. A readiness
 * probe that checks dependencies would be a separate endpoint.
 */

// Without this, a GET handler that reads no request data is treated as static
// and evaluated once at build time — every ping would then be served from the
// prerender cache with a frozen build-time timestamp, and would not prove the
// running process is alive at all.
export const dynamic = "force-dynamic";

export function GET() {
  return NextResponse.json(
    {
      status: "ok",
      timestamp: new Date().toISOString(),
    },
    {
      status: 200,
      // Belt-and-braces against Render's edge or any proxy in front of it
      // caching the response and answering future pings without ever waking
      // the service.
      headers: { "Cache-Control": "no-store" },
    }
  );
}
