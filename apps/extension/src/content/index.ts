import { collectModules } from "@lla/adapters-core";
import { browser } from "wxt/browser";
import { env, isEnvelope, MAIN_WORLD_CHANNEL, MAX_MAIN_MESSAGE_BYTES } from "../shared/protocol.js";

export interface ContentContext {
  /** Send to the background router (never directly to the engine). */
  send(type: string, payload?: unknown, to?: Parameters<typeof env>[2]): Promise<unknown>;
  /** Subscribe to validated messages coming from the MAIN-world script of this frame. */
  onMain(fn: (type: string, payload: unknown) => void): () => void;
  /** Subscribe to envelopes the background routes to this frame. */
  onMessage(fn: (type: string, payload: unknown) => unknown): () => void;
}

/** Content-script feature modules (blur-mask 6G, adapters, layout 6H) are auto-discovered; each exports default(ctx). */
const discovered = import.meta.glob<{ default?: (ctx: ContentContext) => void }>(["./*/index.ts", "../layout/index.ts"], { eager: true });

export interface MainEnvelope { channel: typeof MAIN_WORLD_CHANNEL; v: 1; type: string; payload?: unknown }

/** Validate a window message from the (untrusted) MAIN world: same window, structured envelope, size-limited. */
export function parseMainMessage(ev: { source: unknown; data: unknown }, win: unknown): MainEnvelope | null {
  if (ev.source !== win) return null;
  const d = ev.data as Partial<MainEnvelope> | null;
  if (!d || typeof d !== "object" || d.channel !== MAIN_WORLD_CHANNEL || d.v !== 1) return null;
  if (typeof d.type !== "string" || !/^[a-z][a-zA-Z0-9.]{0,63}$/.test(d.type)) return null;
  try { if (JSON.stringify(d.payload ?? null).length > MAX_MAIN_MESSAGE_BYTES) return null; } catch { return null; }
  return { channel: d.channel, v: 1, type: d.type, payload: d.payload };
}

export function createContentContext(win: Window & typeof globalThis, rt: Pick<typeof chrome.runtime, "sendMessage" | "onMessage">): ContentContext {
  const mainFns = new Set<(t: string, p: unknown) => void>();
  const msgFns = new Set<(t: string, p: unknown) => unknown>();
  win.addEventListener("message", (ev) => {
    const m = parseMainMessage(ev, win);
    if (m) for (const f of [...mainFns]) f(m.type, m.payload);
  });
  rt.onMessage.addListener(((m: unknown, _s: unknown, respond: (r: unknown) => void) => {
    if (!isEnvelope(m)) return false;
    for (const f of [...msgFns]) {
      const r = f(m.type, m.payload);
      if (r === undefined) continue;
      if (r instanceof Promise) { r.then(respond, () => respond(undefined)); return true; } // async answer
      respond(r); return false;
    }
    return false;
  }) as never);
  return {
    send: (type, payload, to) => rt.sendMessage(env(type, payload, to)).catch(() => undefined),
    onMain: (fn) => { mainFns.add(fn); return () => mainFns.delete(fn); },
    onMessage: (fn) => { msgFns.add(fn); return () => msgFns.delete(fn); },
  };
}

export function startContent(): ContentContext {
  const ctx = createContentContext(window, browser.runtime as never);
  void ctx.send("frame.hello", { url: location.href, top: window === window.top });
  for (const m of collectModules(discovered)) m.module.default?.(ctx);
  return ctx;
}
