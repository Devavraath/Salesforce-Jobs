import type { NextConfig } from "next";

// Built as a static site: data is read from ../data/jobs.db at build time.
// On GitHub Pages the site lives under /<repo>, passed in as BASE_PATH by the workflow.
const basePath = process.env.BASE_PATH ?? "";

const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: true,
  basePath,
  images: { unoptimized: true },
  env: { NEXT_PUBLIC_BASE_PATH: basePath },
};

export default nextConfig;
