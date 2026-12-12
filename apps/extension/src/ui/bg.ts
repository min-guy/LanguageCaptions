import { browser } from "wxt/browser";
import { env, PORT_PANEL, type EngineStatus, type Envelope } from "../shared/protocol.js";

/** Send a request to the background router and get its response. */
export const request = <T = unknown>(type: string, payload?: unknown): Promise<T> =>
  browser.runtime.sendMessage(env(type, payload)) as Promise<T>;

/** Live engine status from the background (port gives pushes; survives service worker restarts by reconnecting). */
export function watchStatus(onStatus: (s: EngineStatus) => void): () => void {
  let port: chrome.runtime.Port | null = null;
  let stopped = false;
  const connect = () => {
    if (stopped) return;
    port = chrome.runtime.connect({ name: PORT_PANEL });
    port.onMessage.addListener((m: Envelope) => { if (m?.type === "engine.status") onStatus(m.payload as EngineStatus); });
    port.onDisconnect.addListener(() => { port = null; setTimeout(connect, 1000); });
    void request<EngineStatus>("engine.getStatus").then(onStatus).catch(() => {});
  };
  connect();
  return () => { stopped = true; port?.disconnect(); };
}
