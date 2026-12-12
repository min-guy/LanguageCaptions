import { defineConfig } from "vitest/config";

export default defineConfig({
  esbuild: { jsx: "automatic" },
  test: {
    include: ["test/**/*.test.{ts,tsx}"],
    environment: "node",
    environmentMatchGlobs: [["test/renderer/**", "happy-dom"]],
    setupFiles: ["test/setup.ts"],
    testTimeout: 15000,
  },
});
