import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Output goes straight into the FastAPI package, which serves it at "/".
// `npm run dev` (optional, needs Node locally) proxies /api to a running consumer app.
export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir: "../app/static/ui",
    emptyOutDir: true,
    sourcemap: false,
    assetsInlineLimit: 0, // fonts as files -> strict CSP (no data: fonts) and better caching
  },
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8088", "/health": "http://localhost:8088" },
  },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test-setup.js"],
    globals: true,
  },
});
