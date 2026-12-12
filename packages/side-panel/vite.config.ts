import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Library build. @lla/* and react are external: hosts bundle them (workspace deps).
export default defineConfig({
  plugins: [react()],
  build: {
    lib: { entry: "src/index.ts", formats: ["es"], fileName: "index", cssFileName: "style" },
    rollupOptions: {
      external: [/^react($|\/)/, /^react-dom($|\/)/, /^@lla\//],
    },
    cssCodeSplit: false,
    sourcemap: true,
  },
});
