import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Relative base: the bundle is served by the ATLAS FastAPI process on the edge
// device, so it must work from any mount point without a build step there.
export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 1200,
  },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
});
