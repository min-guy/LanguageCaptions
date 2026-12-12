import type { DiscoveredEngine, DiscoveryReader } from "@lla/engine-client";
import { NATIVE_HOST_NAME } from "../shared/protocol.js";

/** The subset of chrome.runtime.Port we use (also what tests fake). */
export interface NativePort {
  postMessage(message: unknown): void;
  disconnect(): void;
  onMessage: { addListener(fn: (message: unknown) => void): void };
  onDisconnect: { addListener(fn: () => void): void };
}
export type ConnectNative = (hostName: string) => NativePort;

/**
 * Native host protocol (engine/app/native_host, host name com.lla.engine). Requests: {type:"ping"|"discover"|"pair"}.
 *  discover -> {ok:true, type:"discover", host, port, pid, engineVersion, contractVersion}
 *  pair     -> {ok:true, type:"pair", host, port, token, ...}  (host reads the pairing code and calls POST /pair itself)
 *  failure  -> {ok:false, error, message}   (e.g. engine_not_running)
 */
export type NativeEngineInfo = DiscoveredEngine;

export function parseNativeReply(msg: unknown): (NativeEngineInfo & { type: string }) | null {
  if (typeof msg !== "object" || msg === null) return null;
  const m = msg as Record<string, unknown>;
  if (m.ok !== true || (m.type !== "discover" && m.type !== "pair") || typeof m.port !== "number") return null;
  const host = typeof m.host === "string" && m.host ? m.host : "127.0.0.1";
  // Only loopback engines are acceptable (A2 principles).
  if (host !== "127.0.0.1" && host !== "localhost" && host !== "::1") return null;
  return {
    type: m.type,
    baseUrl: `http://${host === "::1" ? "[::1]" : host}:${m.port}`,
    ...(typeof m.token === "string" && m.token ? { token: m.token } : {}),
  };
}

/** One request/response round trip with the native host. Resolves null on missing host, disconnect or timeout. */
export function nativeRequest(connectNative: ConnectNative, request: { type: string; [k: string]: unknown }, hostName = NATIVE_HOST_NAME, timeoutMs = 3000): Promise<unknown | null> {
  return new Promise((resolve) => {
    let port: NativePort | undefined;
    let done = false;
    const finish = (v: unknown | null) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      try { port?.disconnect(); } catch { /* already closed */ }
      resolve(v);
    };
    const timer = setTimeout(() => finish(null), timeoutMs);
    try { port = connectNative(hostName); } catch { return finish(null); }
    port.onMessage.addListener((m) => finish(m));
    port.onDisconnect.addListener(() => finish(null)); // host not installed -> immediate disconnect
    try { port.postMessage(request); } catch { finish(null); }
  });
}

/** DiscoveryReader: asks the host to `discover` the running engine (base URL only, no token). */
export function nativeMessagingReader(connectNative: ConnectNative, hostName = NATIVE_HOST_NAME, timeoutMs = 3000): DiscoveryReader {
  return {
    name: "native-messaging",
    read: async () => {
      const info = parseNativeReply(await nativeRequest(connectNative, { type: "discover" }, hostName, timeoutMs));
      return info ? { baseUrl: info.baseUrl } : null;
    },
  };
}

/** Ask the host to pair on our behalf: returns the token for the engine at `baseUrl` (or null). */
export async function nativePair(connectNative: ConnectNative, baseUrl: string, hostName = NATIVE_HOST_NAME): Promise<string | null> {
  const r = parseNativeReply(await nativeRequest(connectNative, { type: "pair", clientName: "browser-extension" }, hostName, 8000));
  return r?.type === "pair" && r.token && r.baseUrl === baseUrl ? r.token : null;
}
