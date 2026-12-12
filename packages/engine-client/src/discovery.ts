/** Where an engine was found. `token` is present when the platform channel also delivers it (native messaging, Electron). */
export interface DiscoveredEngine {
  baseUrl: string;
  token?: string;
  /** Which reader found it, for diagnostics. */
  via?: string;
}

/** A platform-specific reader (engine.json file, native messaging host, Electron IPC, ...). Return null if not found. */
export interface DiscoveryReader {
  name: string;
  read(): Promise<DiscoveredEngine | null>;
}

/** Try readers in order; the first that yields an engine wins. Reader errors are skipped. */
export async function discoverEngine(readers: DiscoveryReader[]): Promise<DiscoveredEngine | null> {
  for (const r of readers) {
    try {
      const found = await r.read();
      if (found) return { via: r.name, ...found };
    } catch { /* try next */ }
  }
  return null;
}

/** Convert the contents of `$XDG_RUNTIME_DIR/lla/engine.json` ({port, token?}) into a DiscoveredEngine. */
export function parseEngineJson(text: string, host = "127.0.0.1"): DiscoveredEngine | null {
  try {
    const j = JSON.parse(text) as { port?: unknown; token?: unknown };
    if (typeof j.port !== "number") return null;
    return { baseUrl: `http://${host}:${j.port}`, ...(typeof j.token === "string" ? { token: j.token } : {}) };
  } catch { return null; }
}
