import { defineConfig } from "vitest/config";

// Main-process tests run in node; renderer tests (React screens) in happy-dom.
export default defineConfig({
  oxc: { jsx: { runtime: "automatic" } },
  test: {
    setupFiles: ["test/setup.ts"],
    testTimeout: 15000,
    projects: [
      { extends: true, test: { name: "main", include: ["test/**/*.test.{ts,tsx}"], exclude: ["test/renderer/**"], environment: "node" } },
      { extends: true, test: { name: "renderer", include: ["test/renderer/**/*.test.{ts,tsx}"], environment: "happy-dom" } },
    ],
  },
});
