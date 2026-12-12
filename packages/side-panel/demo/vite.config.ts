import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { uiKitAlias } from "../aliases";

const here = (p: string) => fileURLToPath(new URL(p, import.meta.url));
export default defineConfig({
  root: here("."),
  base: "./",
  plugins: [react()],
  resolve: { alias: uiKitAlias },
  server: { port: 5175, fs: { allow: [here("../../..")] } },
  build: { outDir: here("../dist-demo"), emptyOutDir: true },
});
