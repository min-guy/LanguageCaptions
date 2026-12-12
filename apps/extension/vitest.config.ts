import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Plain vitest (the WXT vite plugin targets vite 6; vitest 2 runs vite 5). `wxt/browser` is stubbed: tests inject fakes.
export default defineConfig({
  resolve: { alias: { "wxt/browser": fileURLToPath(new URL("./test/stubs/wxt-browser.ts", import.meta.url)) } },
  test: { include: ["test/**/*.test.ts"], testTimeout: 15000 },
});
