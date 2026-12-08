import type { NextConfig } from "next";

import { SECURITY_HEADERS } from "./src/lib/security-headers";

const backendUrl = process.env.AISCP_BACKEND_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // Same-origin proxy to the FastAPI backend: the browser only ever talks to this origin,
  // so there is no CORS configuration anywhere (D-28).
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: [...SECURITY_HEADERS] }];
  },
};

export default nextConfig;
