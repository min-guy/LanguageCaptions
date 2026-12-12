import { env } from "../shared/protocol.js";
import type { BackgroundContext } from "./context.js";

/** Core background message handlers. Feature handlers (sessions, activation) are registered by their own modules. */
export function registerCoreHandlers({ router, engine }: BackgroundContext): void {
  router.on("frame.hello", () => ({ ok: true }));
  router.on("engine.getStatus", () => engine.status);
  router.on("engine.getConfig", (_m, from) => {
    // The token is only handed to extension pages (panel/options), never to content scripts.
    if (from.kind === "frame" || from.kind === "offscreen") return { ok: false, error: "forbidden" };
    const c = engine.config;
    return c ? { baseUrl: c.baseUrl, ...(c.token ? { token: c.token } : {}) } : null;
  });
  router.on("engine.retry", async () => { await engine.start(); return engine.status; });
  router.on("engine.pair", async (m, from) => {
    if (from.kind !== "options" && from.kind !== "panel") return { ok: false, error: "forbidden" };
    const p = m.payload as { code?: string; baseUrl?: string } | undefined;
    if (!p?.code || !/^\d{6}$/.test(p.code)) return { ok: false, error: "Enter the 6-digit pairing code" };
    await engine.pair(p.code, p.baseUrl);
    return { ok: true, status: engine.status };
  });
  router.on("engine.setOverride", async (m, from) => {
    if (from.kind !== "options") return { ok: false, error: "forbidden" };
    const p = m.payload as { baseUrl?: string | null } | undefined;
    await engine.setOverride(p?.baseUrl ?? null);
    return { ok: true, status: engine.status };
  });
  // Offscreen control proxy (panel/background -> offscreen module routing is done by the router's `to: offscreen`).
  router.on("offscreen.ping", () => env("pong"));
}
