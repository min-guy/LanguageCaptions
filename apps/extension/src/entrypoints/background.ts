import { startBackground } from "../background/index.js";

export default defineBackground({
  type: "module",
  main() {
    startBackground();
  },
});
