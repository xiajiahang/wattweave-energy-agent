import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";
import { configDefaults, defineConfig } from "vitest/config";
import { fileURLToPath, URL } from "node:url";

export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  plugins: [react(), tailwindcss()],
  build: {
    rollupOptions: {
      input: {
        chat: fileURLToPath(new URL("./index.html", import.meta.url)),
        workbench: fileURLToPath(new URL("./workbench.html", import.meta.url)),
      },
    },
  },
  server: {
    proxy: {
      "/workbench-api": {
        target: `http://127.0.0.1:${process.env.WORKBENCH_PORT ?? "8010"}`,
      },
      // Backend routes live at root (/threads, /plants, …); /api is a
      // browser-facing namespace only — strip it before proxying.
      // BACKEND_PORT lets e2e (playwright) pin a hermetic fake backend.
      "/api": {
        target: `http://127.0.0.1:${process.env.BACKEND_PORT ?? "8000"}`,
        changeOrigin: true,
        rewrite: (path: string) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test-setup.ts",
    exclude: [...configDefaults.exclude, "e2e/**"],
  },
});
