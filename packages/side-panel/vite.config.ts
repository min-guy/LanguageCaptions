import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";

// Lib mode extracts the panel's CSS to dist/style.css but drops the import from index.js;
// re-add it so every host that imports the panel also gets its styles.
const keepCssImport = (): Plugin => ({
  name: "lla-keep-css-import",
  generateBundle(_, bundle) {
    const chunk = bundle["index.js"];
    if (chunk?.type === "chunk") chunk.code = `import "./style.css";\n${chunk.code}`;
  },
});

// Library build. @lla/* and react are external: hosts bundle them (workspace deps).
export default defineConfig({
  plugins: [react(), keepCssImport()],
  build: {
    lib: { entry: "src/index.ts", formats: ["es"], fileName: "index", cssFileName: "style" },
    rollupOptions: {
      external: [/^react($|\/)/, /^react-dom($|\/)/, /^@lla\//],
    },
    cssCodeSplit: false,
    sourcemap: true,
  },
});
