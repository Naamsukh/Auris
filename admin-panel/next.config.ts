import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Slim, self-contained server bundle for the Docker image (see Dockerfile).
  output: "standalone",
};

export default nextConfig;
