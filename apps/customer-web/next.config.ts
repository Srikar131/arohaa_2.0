import path from "node:path";

import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  output: process.env.NEXT_OUTPUT === "standalone" ? "standalone" : undefined,
  outputFileTracingRoot: path.join(__dirname, "../.."),
  poweredByHeader: false,
  // FR-14: builds run on a machine with 8 GB of RAM. These are the options from the official
  // memory-usage guide (https://nextjs.org/docs/app/guides/memory-usage, checked 2026-11-08).
  // Type checking and linting are not skipped overall: they run as separate CI steps
  // (`tsc` and `eslint` in `scripts/ci_local.py`), so doing them again here only costs memory.
  typescript: { ignoreBuildErrors: true },
  eslint: { ignoreDuringBuilds: true },
  productionBrowserSourceMaps: false,
  experimental: {
    // Icons are imported by name from one barrel; this keeps builds to the icons actually used.
    optimizePackageImports: ["@phosphor-icons/react"],
    webpackMemoryOptimizations: true,
    serverSourceMaps: false,
    cpus: 1,
    workerThreads: false,
  },
};

export default nextConfig;
