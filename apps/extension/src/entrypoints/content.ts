import { startContent } from "../content/index.js";

// Isolated world, every frame, document_start (A12.1 E7). Never talks to the engine (E5): only to the background.
export default defineContentScript({
  matches: ["<all_urls>"],
  allFrames: true,
  matchAboutBlank: true,
  matchOriginAsFallback: true,
  runAt: "document_start",
  main() {
    startContent();
  },
});
