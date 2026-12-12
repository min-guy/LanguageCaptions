/**
 * Extension-internal message protocol. Everything crosses `chrome.runtime` messaging / ports as an `Envelope`.
 * Content-script and MAIN-world data is UNTRUSTED (A12.1 E7): the router never interprets `payload`, it only routes.
 */

export const PROTOCOL = 1 as const;

/** Native messaging host name (registered by `install-native-host` in engine/native-host, plan 2A / A12.1 E6). */
export const NATIVE_HOST_NAME = "com.lla.engine";

/** Dev engine (tools/mock-engine default port). */
export const DEV_ENGINE_URL = "http://127.0.0.1:47100";

/** Keepalive interval (A12.1 E4): any WS traffic inside the 30 s window keeps the MV3 worker alive. */
export const KEEPALIVE_MS = 20_000;

export const STORAGE_KEYS = {
  /** `StoredEngineConfig` in chrome.storage.local. */
  engine: "lla.engine",
} as const;

export interface StoredEngineConfig {
  baseUrl: string;
  token?: string;
  /** true when the user typed the URL in Options (disables native discovery override). */
  override?: boolean;
  /** how the config was obtained, for diagnostics */
  via?: string;
}

/** Who a message is for. */
export type Target =
  | { kind: "background" }
  | { kind: "panel"; tabId?: number }
  | { kind: "frame"; tabId: number; frameId?: number }
  | { kind: "offscreen" };

/** Where a message came from, filled in by the router from `sender` (never trusted from the message itself). */
export interface Origin {
  kind: "frame" | "panel" | "background" | "offscreen" | "options";
  tabId?: number;
  frameId?: number;
}

export interface Envelope<T = unknown> {
  lla: typeof PROTOCOL;
  /** Message type, e.g. "frame.hello", "engine.status", "offscreen.start". Namespaced by owner. */
  type: string;
  to?: Target;
  payload?: T;
  /** Set by the router on delivery. */
  from?: Origin;
}

export function isEnvelope(x: unknown): x is Envelope {
  return typeof x === "object" && x !== null && (x as { lla?: unknown }).lla === PROTOCOL && typeof (x as { type?: unknown }).type === "string";
}

export const env = <T>(type: string, payload?: T, to?: Target): Envelope<T> => ({
  lla: PROTOCOL,
  type,
  ...(to ? { to } : {}),
  ...(payload !== undefined ? { payload } : {}),
});

/** Engine connection status broadcast to panels / options. */
export interface EngineStatus {
  state: "unconfigured" | "discovering" | "needs-pairing" | "connecting" | "open" | "reconnecting" | "error" | "closed";
  baseUrl?: string;
  via?: string;
  error?: string;
}

/** Port names used by extension pages to connect to the background router. */
export const PORT_PANEL = "lla.panel";

/** Offscreen control messages (A3.3 OffscreenModule). Sent by the background, handled by the offscreen host. */
export type OffscreenCommand =
  | { type: "offscreen.start"; payload: { module: string; streamId?: string; constraints?: "tab-audio" | "tab-audio-video" } }
  | { type: "offscreen.stop"; payload: { module: string } }
  | { type: "offscreen.message"; payload: { module: string; message: unknown } }
  | { type: "offscreen.list"; payload?: undefined };

/** postMessage envelope MAIN world <-> isolated content script (E7). Validated + size-limited on receive (5A/5B). */
export const MAIN_WORLD_CHANNEL = "lla.main";
export const MAX_MAIN_MESSAGE_BYTES = 1_000_000;
