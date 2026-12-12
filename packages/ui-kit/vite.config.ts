/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    lib: { entry: { index: "src/index.ts", fonts: "src/fonts.ts" }, formats: ["es"], cssFileName: "style" },
    rollupOptions: { external: ["react", "react-dom", "react/jsx-runtime"] },
    cssCodeSplit: false,
    assetsInlineLimit: 0,
    sourcemap: true,
  },
  test: { environment: "happy-dom", include: ["test/**/*.test.{ts,tsx}"], setupFiles: ["./test/setup.ts"] },
});
