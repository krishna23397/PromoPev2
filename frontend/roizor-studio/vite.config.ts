import { fileURLToPath, URL } from "node:url";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // ShelfGuard reads its data from the Python desk API: python -m uv run python demo/server.py (port 8765)
  server: {
    proxy: { "/api": { target: process.env.SHELFGUARD_API ?? "http://127.0.0.1:8765", changeOrigin: true } },
  },
  preview: {
    proxy: { "/api": { target: process.env.SHELFGUARD_API ?? "http://127.0.0.1:8765", changeOrigin: true } },
  },
  resolve: {
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  build: {
    rolldownOptions: {
      output: {
        // React and the icon set change rarely: their own chunks cache across releases and keep the app chunk small
        codeSplitting: {
          groups: [
            { name: "react", test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/ },
            { name: "icons", test: /node_modules[\\/]lucide[\\/]/ },
          ],
        },
      },
    },
  },
});
