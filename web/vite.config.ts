import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const api = process.env.API_ORIGIN ?? "http://localhost:8080";

export default defineConfig({
  // A recording may be hosted under any folder, so its own files are found relative to the page.
  base: process.env.VITE_SNAPSHOT_BASE ? "./" : "/",
  plugins: [react(), tailwindcss()],
  // The server's policy allows fonts and scripts from files only: nothing may be inlined as a data: URI.
  build: { assetsInlineLimit: 0, outDir: process.env.VITE_SNAPSHOT_BASE ? "dist-snapshot" : "dist" },
  server: { port: 5173, strictPort: true, proxy: { "/api": api } },
  preview: { port: 5173, strictPort: true, proxy: { "/api": api } },
  test: { include: ["tests/**/*.test.ts"], environment: "node" },
});
