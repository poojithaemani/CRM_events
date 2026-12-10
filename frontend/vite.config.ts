/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the backend runs separately (uvicorn on :8000). Proxying keeps the browser on one origin,
// so the API needs no CORS configuration. Set API_PROXY_TARGET to point at a backend elsewhere.
const apiTarget = process.env.API_PROXY_TARGET ?? "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": apiTarget,
      "/docs": apiTarget,
      "/openapi.json": apiTarget,
    },
  },
  build: { outDir: "dist" },
  test: { environment: "jsdom", setupFiles: ["src/test/setup.ts"] },
});
