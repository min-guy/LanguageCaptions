import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import { uiKitAlias } from "./aliases";

export default defineConfig({
  plugins: [react()],
  resolve: { alias: uiKitAlias },
  test: { environment: "happy-dom", include: ["test/**/*.test.{ts,tsx}"], setupFiles: ["./test/setup.ts"], testTimeout: 15000 },
});
