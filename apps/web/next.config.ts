import createNextIntlPlugin from "next-intl/plugin";
import type { NextConfig } from "next";

// next-intl v4 takes exactly one argument: the path to the request config.
// Messages are resolved by src/i18n/request.ts, which imports the JSON message
// catalogues statically so they are bundled into the build output.
const withNextIntl = createNextIntlPlugin("./src/i18n/request.ts");

// Single-origin deployment: Coolify exposes only the web container on the
// public domain. The browser calls NEXT_PUBLIC_API_URL (the public origin), and
// these rewrites forward /api/*, /health and /ready to the API container over
// the private Compose network. That keeps the session cookie same-origin and
// means the API needs no public domain, no published port and no CORS exception.
// The service name `api` is fixed in docker-compose.coolify.yml; the build-time
// default matches it, and API_INTERNAL_URL can override it for other stacks.
const apiInternalUrl = (
  process.env.API_INTERNAL_URL || "http://api:8001"
).replace(/\/$/, "");

const nextConfig: NextConfig = {
  output: "standalone",
  // The clone lives inside a larger workspace that has its own lockfile at the
  // root. Without pinning the tracing root Next walks up to that lockfile and
  // resolves the app against the wrong workspace.
  outputFileTracingRoot: process.cwd(),
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${apiInternalUrl}/api/:path*` },
      { source: "/health", destination: `${apiInternalUrl}/health` },
      { source: "/ready", destination: `${apiInternalUrl}/ready` },
    ];
  },
};

export default withNextIntl(nextConfig);
