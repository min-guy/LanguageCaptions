import { fileURLToPath } from "node:url";

const ui = (p: string) => fileURLToPath(new URL(`../ui-kit/src/${p}`, import.meta.url));
/** Dev/test: consume @lla/ui-kit from source so no build ordering is needed. */
export const uiKitAlias = [
  { find: /^@lla\/ui-kit\/styles\.css$/, replacement: ui("styles.css") },
  { find: /^@lla\/ui-kit\/fonts\.css$/, replacement: ui("fonts.css") },
  { find: /^@lla\/ui-kit$/, replacement: ui("index.ts") },
];
