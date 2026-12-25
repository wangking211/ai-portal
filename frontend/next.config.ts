import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  reactStrictMode: true,
  turbopack: {
    root: __dirname,
  },
  agentRules: false,
  allowedDevOrigins: ["127.0.0.1", "www.portal.test", "edu.portal.test", "app.portal.test", "admin.portal.test", "lab.portal.test", "talent.portal.test"],
  async headers() {
    return [
      {
        source: "/admin/preview",
        headers: [
          { key: "Cache-Control", value: "private, no-store" },
          { key: "X-Robots-Tag", value: "noindex, nofollow" },
        ],
      },
    ];
  },
};

export default nextConfig;
