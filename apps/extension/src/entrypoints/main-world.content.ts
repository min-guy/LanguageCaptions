import { installMainWorld } from "../main-world/index.js";

// MAIN world (A12.1 E7): no extension APIs; everything it posts is untrusted by the isolated side. 5A fills it.
export default defineContentScript({
  matches: ["<all_urls>"],
  world: "MAIN",
  allFrames: true,
  matchAboutBlank: true,
  matchOriginAsFallback: true,
  runAt: "document_start",
  main() {
    installMainWorld();
  },
});
