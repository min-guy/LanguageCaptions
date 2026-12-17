import { discoverEngine, EngineClient, EngineError, type DiscoveryReader } from "@lla/engine-client";
import { KEEPALIVE_MS, type EngineStatus, type StoredEngineConfig } from "../shared/protocol.js";
import { clearEngineConfig, loadEngineConfig, saveEngineConfig, type KeyValueArea } from "../shared/storage.js";

export interface EngineConnectionDeps {
  storage: KeyValueArea;
  /** Discovery readers tried in order (native messaging first). Empty = stored config only. */
  readers?: DiscoveryReader[];
  /** Ask the native host to pair for `baseUrl` and return a token (host reads the pairing code itself). */
  nativePair?: (baseUrl: string) => Promise<string | null>;
  fetch?: typeof fetch;
  WebSocket?: typeof WebSocket;
  /** ms between re-discovery attempts while the socket is down (the engine port is ephemeral and may change). */
  rediscoverMs?: number;
  keepaliveMs?: number;
  reconnect?: ConstructorParameters<typeof EngineClient>[0]["reconnect"];
  setTimeout?: typeof setTimeout;
  clearTimeout?: typeof clearTimeout;
  setInterval?: typeof setInterval;
  clearInterval?: typeof clearInterval;
}

/**
 * Owns the one engine connection of the extension (service worker):
 * discovery (native messaging) -> pairing -> token in storage.local -> WebSocket with 20 s keepalive + reconnect.
 * Nothing important lives only in memory: state is rebuilt from storage.local + the engine on worker restart (E4).
 */
export class EngineConnection {
  private _client: EngineClient | null = null;
  private cfg: StoredEngineConfig | null = null;
  private _status: EngineStatus = { state: "unconfigured" };
  private listeners = new Set<(s: EngineStatus) => void>();
  private clientOff: (() => void) | null = null;
  private rediscoverTimer: unknown;
  private running = false;
  private starting: Promise<void> | null = null;

  constructor(private readonly d: EngineConnectionDeps) {}

  get status(): EngineStatus { return this._status; }
  get client(): EngineClient | null { return this._client; }
  get config(): StoredEngineConfig | null { return this.cfg; }
  onStatus(fn: (s: EngineStatus) => void): () => void { this.listeners.add(fn); return () => this.listeners.delete(fn); }

  private setStatus(s: EngineStatus) {
    this._status = s;
    for (const l of [...this.listeners]) l(s);
  }

  /** Discover/load config and connect. Safe to call repeatedly (e.g. every worker wake). */
  start(): Promise<void> {
    this.running = true;
    this.starting ??= this.resolveAndConnect().finally(() => { this.starting = null; });
    return this.starting;
  }

  stop(): void {
    this.running = false;
    this.clearRediscover();
    this.teardownClient();
    this.setStatus({ state: "closed", ...(this.cfg ? { baseUrl: this.cfg.baseUrl } : {}) });
  }

  /** Pair with a 6-digit code against `baseUrl` (default: current/stored base URL) and persist the token. */
  async pair(code: string, baseUrl?: string): Promise<void> {
    const url = baseUrl ?? this.cfg?.baseUrl ?? (await loadEngineConfig(this.d.storage))?.baseUrl;
    if (!url) throw new Error("No engine URL known: enter the engine URL or install the native host");
    const client = this.newClient(url);
    const r = await client.pair(code);
    await this.adopt({ baseUrl: url, token: r.token, ...(this.cfg?.override ? { override: true } : {}), via: "pairing-code" });
  }

  /** Dev override (e.g. mock engine) or `null` to go back to discovery. */
  async setOverride(baseUrl: string | null): Promise<void> {
    if (baseUrl === null) {
      await clearEngineConfig(this.d.storage);
      this.cfg = null;
      this.teardownClient();
      this.setStatus({ state: "unconfigured" });
      if (this.running) await this.resolveAndConnect();
      return;
    }
    const prev = await loadEngineConfig(this.d.storage);
    const sameUrl = prev?.baseUrl === baseUrl.replace(/\/+$/, "");
    await this.adopt({ baseUrl: baseUrl.replace(/\/+$/, ""), override: true, ...(sameUrl && prev?.token ? { token: prev.token } : {}), via: "override" });
  }

  // ------------------------------------------------------------------ internals
  private newClient(baseUrl: string, token?: string): EngineClient {
    return new EngineClient({
      baseUrl,
      ...(token ? { token } : {}),
      keepaliveMs: this.d.keepaliveMs ?? KEEPALIVE_MS,
      ...(this.d.fetch ? { fetch: this.d.fetch } : {}),
      ...(this.d.WebSocket ? { WebSocket: this.d.WebSocket } : {}),
      ...(this.d.reconnect ? { reconnect: this.d.reconnect } : {}),
      ...(this.d.setTimeout ? { setTimeout: this.d.setTimeout } : {}),
      ...(this.d.clearTimeout ? { clearTimeout: this.d.clearTimeout } : {}),
      ...(this.d.setInterval ? { setInterval: this.d.setInterval } : {}),
      ...(this.d.clearInterval ? { clearInterval: this.d.clearInterval } : {}),
    });
  }

  private teardownClient() {
    this.clientOff?.();
    this.clientOff = null;
    this._client?.close();
    this._client = null;
  }

  private async resolveAndConnect(): Promise<void> {
    const stored = await loadEngineConfig(this.d.storage);
    let next: StoredEngineConfig | null = null;

    if (stored?.override) {
      next = stored;
    } else {
      this.setStatus({ state: "discovering", ...(stored ? { baseUrl: stored.baseUrl } : {}) });
      const found = await discoverEngine(this.d.readers ?? []);
      if (found) {
        // A token belongs to the engine's data, not to its address: keep it when the engine comes back on
        // another port (it is checked below, and a rejected one is replaced by pairing through the native host).
        const token = found.token ?? stored?.token;
        next = { baseUrl: found.baseUrl, ...(token ? { token } : {}), ...(found.via ? { via: found.via } : {}) };
        if (!token && this.d.nativePair) {
          const t = await this.d.nativePair(found.baseUrl).catch(() => null);
          if (t) next = { ...next, token: t, via: `${found.via ?? "native"}+pair` };
        }
      } else if (stored) {
        next = stored; // engine not discoverable now; try the last known address
      }
    }
    if (!next) return this.setStatus({ state: "unconfigured" });
    await this.adopt(next);
  }

  private async adopt(cfg: StoredEngineConfig, repaired = false): Promise<void> {
    this.teardownClient();
    this.cfg = cfg;
    await saveEngineConfig(this.d.storage, cfg);
    if (!cfg.token) return this.setStatus({ state: "needs-pairing", baseUrl: cfg.baseUrl, ...(cfg.via ? { via: cfg.via } : {}) });

    const client = this.newClient(cfg.baseUrl, cfg.token);
    this._client = client;
    const base = { baseUrl: cfg.baseUrl, ...(cfg.via ? { via: cfg.via } : {}) };
    this.setStatus({ state: "connecting", ...base });

    // Validate the token first so a revoked/stale token becomes "needs-pairing" rather than an endless reconnect loop.
    try {
      await client.health();
      await client.getSettings();
    } catch (e) {
      if (e instanceof EngineError && (e.status === 401 || e.status === 403)) {
        if (!repaired && !cfg.override && this.d.nativePair) { // another engine (or its tokens were reset): pair again by itself
          const t = await this.d.nativePair(cfg.baseUrl).catch(() => null);
          if (t) return this.adopt({ ...cfg, token: t, via: `${(cfg.via ?? "native").replace(/\+pair$/, "")}+pair` }, true);
        }
        this.teardownClient();
        this.cfg = { ...cfg };
        delete this.cfg.token;
        await saveEngineConfig(this.d.storage, this.cfg);
        return this.setStatus({ state: "needs-pairing", ...base, error: "token rejected" });
      }
      this.setStatus({ state: "reconnecting", ...base, error: (e as Error).message });
      this.scheduleRediscover();
      return;
    }

    this.clientOff = client.onState((s) => {
      if (this._client !== client) return;
      if (s === "open") { this.clearRediscover(); this.setStatus({ state: "open", ...base }); }
      else if (s === "connecting") this.setStatus({ state: "connecting", ...base });
      else if (s === "reconnecting") { this.setStatus({ state: "reconnecting", ...base }); this.scheduleRediscover(); }
      else if (s === "closed") this.setStatus({ state: "closed", ...base });
    });
    client.connect();
  }

  private scheduleRediscover() {
    if (this.rediscoverTimer !== undefined || !this.running || this.cfg?.override) return;
    const ms = this.d.rediscoverMs ?? 10_000;
    this.rediscoverTimer = (this.d.setTimeout ?? setTimeout)(async () => {
      this.rediscoverTimer = undefined;
      if (!this.running || this._status.state === "open") return;
      const found = await discoverEngine(this.d.readers ?? []);
      if (found && found.baseUrl !== this.cfg?.baseUrl) await this.resolveAndConnect(); // new port: re-resolve (pairs again if needed)
      else if (this.cfg?.token && (this._status as EngineStatus).state === "reconnecting" && this._status.error) await this.adopt(this.cfg); // never reached the socket: retry validation
      else if ((this._status as EngineStatus).state !== "open") this.scheduleRediscover();
    }, ms);
  }
  private clearRediscover() {
    if (this.rediscoverTimer !== undefined) { (this.d.clearTimeout ?? clearTimeout)(this.rediscoverTimer as never); this.rediscoverTimer = undefined; }
  }
}
