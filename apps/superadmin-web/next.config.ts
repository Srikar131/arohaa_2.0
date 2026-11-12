import path from "node:path";

import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // The server image asks for a self-contained build (infra/docker/console.Dockerfile). A
  // laptop build leaves it off: the standalone output needs symbolic links, which Windows
  // refuses without developer mode.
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
    optimizePackageImports: ["@phosphor-icons/react"],
    webpackMemoryOptimizations: true,
    serverSourceMaps: false,
    cpus: 1,
    workerThreads: false,
  },
};

export default nextConfig;
