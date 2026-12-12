/** Service worker entry: builds the router, engine connection and offscreen manager, then loads background modules. */
import { startBackground } from "../background/index.js";

export default defineBackground({
  type: "module",
  main() {
    startBackground();
  },
});
