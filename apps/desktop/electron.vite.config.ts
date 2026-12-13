import { resolve } from "node:path";
import { defineConfig, externalizeDepsPlugin } from "electron-vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";

/** CSP without remote sources. Dev needs inline scripts (React refresh) and the Vite HMR socket. */
function csp(dev: boolean): string {
  const engine = "http://127.0.0.1:* ws://127.0.0.1:*";
  return [
    "default-src 'none'",
    dev ? "script-src 'self' 'unsafe-inline'" : "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: http://127.0.0.1:*", // engine thumbnails
    "font-src 'self' data:",
    "media-src 'self' blob: file: http://127.0.0.1:*",
    `connect-src 'self' ${engine}${dev ? " ws://localhost:* http://localhost:*" : ""}`,
    "object-src 'none'", "base-uri 'none'", "form-action 'none'",
  ].join("; ");
}
const cspPlugin = (): Plugin => {
  let dev = false;
  return {
    name: "lla-csp",
    configResolved(c) { dev = c.command === "serve"; },
    transformIndexHtml: (html) => html.replace("__CSP__", csp(dev)),
  };
};

export default defineConfig({
  main: {
    plugins: [externalizeDepsPlugin({ exclude: ["@lla/engine-client", "@lla/shared-types"] })],
    build: { rollupOptions: { input: resolve(__dirname, "src/main/index.ts") } },
  },
  preload: {
    plugins: [externalizeDepsPlugin()],
    build: {
      rollupOptions: {
        input: resolve(__dirname, "src/preload/index.ts"),
        // Sandboxed preload scripts must be CommonJS.
        output: { format: "cjs", entryFileNames: "[name].cjs" },
      },
    },
  },
  renderer: {
    root: resolve(__dirname, "src/renderer"),
    plugins: [react(), cspPlugin()],
    build: { rollupOptions: { input: resolve(__dirname, "src/renderer/index.html") } },
  },
});
