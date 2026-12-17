import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Static export: FastAPI (the BFF) serves the built UI from the same
  // origin — all security logic lives in the backend (PLAN.md section 2).
  output: "export",
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
