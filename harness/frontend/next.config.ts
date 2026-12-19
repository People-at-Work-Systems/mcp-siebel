import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Static export: FastAPI (the BFF) serves the built UI from the same
  // origin — all security logic lives in the backend (PLAN.md section 2).
  output: "export",
  // /admin/ is served as admin/index.html: the BFF's static mount finds
  // directory indexes, not "admin.html".
  trailingSlash: true,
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
