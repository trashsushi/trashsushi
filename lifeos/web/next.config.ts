import type { NextConfig } from "next";

// Serving the API from the same origin keeps the session cookie first-party and avoids CORS.
// Next reads this at build time, so the Docker image takes it as a build argument.
const api = process.env.API_URL ?? "http://localhost:8000";

export default {
  output: "standalone",
  poweredByHeader: false,
  experimental: { proxyTimeout: 120_000 }, // analyses can outlast the 30 s default
  rewrites: async () => [{ source: "/api/:path*", destination: `${api}/api/:path*` }],
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'; object-src 'none'; base-uri 'self'" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "same-origin" },
        { key: "Strict-Transport-Security", value: "max-age=31536000" },
      ],
    },
  ],
} satisfies NextConfig;
