import { collectOffscreenModules, type OffscreenModule } from "@lla/adapters-core";
import { browser } from "wxt/browser";
import { isEnvelope } from "../shared/protocol.js";
import { chromeGetStream, OffscreenHost } from "./host.js";

/** Modules are auto-discovered (rule 6): add `modules/<name>/index.ts` with a default-exported OffscreenModule. */
const globbed = import.meta.glob("./modules/*/index.ts", { eager: true });

export const host = new OffscreenHost(collectOffscreenModules<OffscreenModule>(globbed as Record<string, Record<string, unknown>>), { getStream: chromeGetStream });

browser.runtime.onMessage.addListener(((m: unknown, _s: unknown, respond: (r: unknown) => void) => {
  if (!isEnvelope(m) || m.to?.kind !== "offscreen") return false;
  void host.handle(m).then(respond);
  return true;
}) as never);
