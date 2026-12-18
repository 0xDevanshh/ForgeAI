// When NEXT_PUBLIC_API_PROXY=true, the browser calls the API at /api/* on this
// origin and Next forwards it to NEXT_PUBLIC_API_URL. That makes the httpOnly
// refresh cookie first-party: with the web app and API on different sites
// (e.g. two *.onrender.com hosts) browsers that block third-party cookies —
// Brave by default — would otherwise never send it, and every full-page
// navigation (like the GitHub OAuth round-trip) would log the user out.
// Rewrites are compiled at build time, like every NEXT_PUBLIC_* var.
const apiProxyEnabled = process.env.NEXT_PUBLIC_API_PROXY === "true";
const apiTarget = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:4000").replace(/\/+$/, "");

/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  output: "standalone",
  async rewrites() {
    if (!apiProxyEnabled) return [];
    // afterFiles (the default for an array): app/api/health still wins.
    return [{ source: "/api/:path*", destination: `${apiTarget}/:path*` }];
  },
};

module.exports = nextConfig;
