import type {
  AssetsDownloadAllResponse, ExternalToolsResponse, AutosyncRequest, AutosyncResponse, CreateCardRequest, CreateCardResponse,
  CreateSessionRequest, CreateSessionResponse, DownloadRequest, DownloadResponse, ErrorResponse, ExplainChunk,
  ExplainRequest, HardwareProfile, HealthResponse, ImportMediaRequest, ImportMediaResponse, JobsResponse,
  LookupRequest, LookupResult, MediaDetail, MediaLinkRequest, MediaLinkResponse, MediaListResponse, ModelSelectRequest,
  ModelSelectResponse, ModelsResponse, OfflineStatus, PairResponse, PlaybackState, ReviewAnswerRequest,
  ReviewAnswerResponse, ReviewNextResponse, Settings, StatsResponse, UploadTrackRequest, UploadTrackResponse,
  VocabQuery, VocabResponse, WordState, WordStateResponse, Lang, WsClientEvent, WsServerEvent, WsServerEventType,
  JobRef, AudioPcmPayload, OcrFramePayload, IngestSegmentPayload,
} from "@lla/shared-types";
import { API_BASE_PATH } from "@lla/shared-types";
import { EngineError, EngineUnreachableError } from "./errors.js";
import { parseSse } from "./sse.js";

export type ConnectionState = "idle" | "connecting" | "open" | "reconnecting" | "closed";

export interface ReconnectOptions { enabled?: boolean; minMs?: number; maxMs?: number; factor?: number; jitter?: number }

export interface EngineClientOptions {
  /** e.g. http://127.0.0.1:47100 (no /api/v1). */
  baseUrl: string;
  token?: string;
  /** Inject for tests / non-global environments. Default: globalThis.fetch. */
  fetch?: typeof fetch;
  /** Inject a WebSocket constructor. Default: globalThis.WebSocket. */
  WebSocket?: typeof WebSocket;
  reconnect?: ReconnectOptions;
  /** Send a keepalive ping every N ms while open (extension service workers: 20000). 0/undefined disables. */
  keepaliveMs?: number;
  /** Timer injection (tests). */
  setTimeout?: typeof setTimeout;
  clearTimeout?: typeof clearTimeout;
  setInterval?: typeof setInterval;
  clearInterval?: typeof clearInterval;
}

type Handler<T extends WsServerEventType> = (payload: Extract<WsServerEvent, { type: T }>["payload"], event: Extract<WsServerEvent, { type: T }>) => void;
export type Unsubscribe = () => void;

export class EngineClient {
  readonly baseUrl: string;
  token: string | undefined;
  private readonly fetchImpl: typeof fetch;
  private readonly WS: typeof WebSocket | undefined;
  private readonly opts: EngineClientOptions;
  private ws: WebSocket | null = null;
  private _state: ConnectionState = "idle";
  private stateListeners = new Set<(s: ConnectionState) => void>();
  private handlers = new Map<string, Set<(p: any, e: any) => void>>();
  private anyHandlers = new Set<(e: WsServerEvent) => void>();
  private attached = new Map<string, { clientKind?: "extension" | "desktop" | "other"; host?: "chrome" | "inpage" | "desktop" }>();
  private attempt = 0;
  private wantOpen = false;
  private retryTimer: unknown;
  private pingTimer: unknown;

  constructor(opts: EngineClientOptions) {
    this.opts = opts;
    this.baseUrl = opts.baseUrl.replace(/\/+$/, "");
    this.token = opts.token;
    const f = opts.fetch ?? globalThis.fetch;
    this.fetchImpl = ((...a: Parameters<typeof fetch>) => f(...a)) as typeof fetch;
    this.WS = opts.WebSocket ?? (globalThis as { WebSocket?: typeof WebSocket }).WebSocket;
  }

  // ------------------------------------------------------------------ REST core
  private url(path: string, query?: Record<string, unknown>): string {
    let u = `${this.baseUrl}${API_BASE_PATH}${path}`;
    if (query) {
      const qs = new URLSearchParams();
      for (const [k, v] of Object.entries(query)) if (v !== undefined && v !== null) qs.set(k, String(v));
      const s = qs.toString();
      if (s) u += `?${s}`;
    }
    return u;
  }

  private async raw(method: string, path: string, o: { body?: unknown; query?: Record<string, unknown>; auth?: boolean; signal?: AbortSignal; accept?: string } = {}): Promise<Response> {
    const headers: Record<string, string> = {};
    if (o.body !== undefined) headers["Content-Type"] = "application/json";
    if (o.accept) headers.Accept = o.accept;
    if (o.auth !== false && this.token) headers.Authorization = `Bearer ${this.token}`;
    let res: Response;
    try {
      const init: RequestInit = { method, headers };
      if (o.body !== undefined) init.body = JSON.stringify(o.body);
      if (o.signal) init.signal = o.signal;
      res = await this.fetchImpl(this.url(path, o.query), init);
    } catch (e) {
      if ((e as Error)?.name === "AbortError") throw e;
      throw new EngineUnreachableError(`Cannot reach engine at ${this.baseUrl}`, e);
    }
    if (!res.ok) {
      let body: Partial<ErrorResponse> | undefined;
      try { body = (await res.json()) as ErrorResponse; } catch { /* non-JSON error */ }
      throw new EngineError(res.status, body, `${method} ${path} -> ${res.status}`);
    }
    return res;
  }

  /** Typed call to any engine route (for non-contract helper routes). */
  request<T>(method: string, path: string, o: Parameters<EngineClient["raw"]>[2] = {}): Promise<T> { return this.req<T>(method, path, o); }

  /** Absolute URL for a media GET (stream/audio/image) carrying the token as ?token=. */
  mediaUrl(path: string): string {
    const p = path.startsWith(API_BASE_PATH) ? path : `${API_BASE_PATH}${path}`;
    return `${this.baseUrl}${p}${p.includes("?") ? "&" : "?"}token=${encodeURIComponent(this.token ?? "")}`;
  }

  private async req<T>(method: string, path: string, o: Parameters<EngineClient["raw"]>[2] = {}): Promise<T> {
    const res = await this.raw(method, path, o);
    if (res.status === 204) return undefined as T; // e.g. POST /practice/result: nothing to parse
    return (await res.json()) as T;
  }

  // ------------------------------------------------------------------ REST endpoints (A3.2)
  /** Exchange a 6-digit pairing code for a token; the token is stored on the client. */
  async pair(code: string): Promise<PairResponse> {
    const r = await this.req<PairResponse>("POST", "/pair", { body: { code }, auth: false });
    this.token = r.token;
    return r;
  }
  health(): Promise<HealthResponse> { return this.req("GET", "/health"); }
  hardware(): Promise<HardwareProfile> { return this.req("GET", "/hardware"); }
  models(): Promise<ModelsResponse> { return this.req("GET", "/models"); }
  downloadModel(id: string): Promise<JobRef> { return this.req("POST", `/models/${enc(id)}/download`); }
  selectModel(id: string, body: ModelSelectRequest = {}): Promise<ModelSelectResponse> { return this.req("POST", `/models/${enc(id)}/select`, { body }); }
  createSession(body: CreateSessionRequest): Promise<CreateSessionResponse> { return this.req("POST", "/sessions", { body }); }
  uploadTrack(sessionId: string, body: UploadTrackRequest): Promise<UploadTrackResponse> { return this.req("POST", `/sessions/${enc(sessionId)}/tracks`, { body }); }
  lookup(body: LookupRequest): Promise<LookupResult> { return this.req("POST", "/lookup", { body }); }
  setWordState(lemmaId: number, state: WordState): Promise<WordStateResponse> { return this.req("PUT", `/words/${lemmaId}`, { body: { state } }); }
  createCard(body: CreateCardRequest): Promise<CreateCardResponse> { return this.req("POST", "/cards", { body }); }
  reviewNext(): Promise<ReviewNextResponse> { return this.req("GET", "/review/next"); }
  answerReview(cardId: string, body: ReviewAnswerRequest): Promise<ReviewAnswerResponse> { return this.req("POST", `/review/${enc(cardId)}`, { body }); }
  listMedia(query: { lang?: Lang } = {}): Promise<MediaListResponse> { return this.req("GET", "/media", { query }); }
  getMedia(id: string): Promise<MediaDetail> { return this.req("GET", `/media/${enc(id)}`); }
  importMedia(body: ImportMediaRequest): Promise<ImportMediaResponse> { return this.req("POST", "/media/import", { body }); }
  linkMedia(id: string, body: MediaLinkRequest): Promise<MediaLinkResponse> { return this.req("POST", `/media/${enc(id)}/link`, { body }); }
  getSettings(): Promise<Settings> { return this.req("GET", "/settings"); }
  putSettings(body: Settings): Promise<Settings> { return this.req("PUT", "/settings", { body }); }
  jobs(): Promise<JobsResponse> { return this.req("GET", "/jobs"); }
  vocab(query: VocabQuery = {}): Promise<VocabResponse> { return this.req("GET", "/vocab", { query: { ...query } }); }
  stats(): Promise<StatsResponse> { return this.req("GET", "/stats"); }
  startDownload(body: DownloadRequest): Promise<DownloadResponse> { return this.req("POST", "/downloads", { body }); }
  autosync(sessionId: string, body: AutosyncRequest): Promise<AutosyncResponse> { return this.req("POST", `/sessions/${enc(sessionId)}/autosync`, { body }); }
  offlineStatus(): Promise<OfflineStatus> { return this.req("GET", "/offline/status"); }
  downloadAllAssets(): Promise<AssetsDownloadAllResponse> { return this.req("POST", "/assets/download-all"); }
  /** ffmpeg / llama-server / Java: found or not, and how to install what is missing. */
  tools(): Promise<ExternalToolsResponse> { return this.req("GET", "/tools"); }

  /** Stream an explanation as text pieces. Abort via `signal`. Throws EngineError for non-2xx. */
  async *explain(body: ExplainRequest, signal?: AbortSignal): AsyncGenerator<string, void, undefined> {
    const res = await this.raw("POST", "/explain", { body, accept: "text/event-stream", ...(signal ? { signal } : {}) });
    if (!res.body) { const t = await res.text(); if (t) yield t; return; }
    for await (const data of parseSse(res.body)) {
      let chunk: ExplainChunk;
      try { chunk = JSON.parse(data) as ExplainChunk; } catch { yield data; continue; }
      if (chunk.text) yield chunk.text;
      if (chunk.done) return;
    }
  }

  // ------------------------------------------------------------------ WebSocket
  get connectionState(): ConnectionState { return this._state; }

  /** Observe connection state. Listener is called immediately with the current state. */
  onState(fn: (s: ConnectionState) => void): Unsubscribe {
    this.stateListeners.add(fn);
    fn(this._state);
    return () => this.stateListeners.delete(fn);
  }

  /** Observable-style alias: `subscribe` as in Svelte/React-external-store (listener, no immediate call). */
  subscribeState(fn: () => void): Unsubscribe {
    const l = () => fn();
    this.stateListeners.add(l);
    return () => this.stateListeners.delete(l);
  }

  private setState(s: ConnectionState) {
    if (s === this._state) return;
    this._state = s;
    for (const l of [...this.stateListeners]) l(s);
  }

  wsUrl(): string { return this.baseUrl.replace(/^http/, "ws") + `${API_BASE_PATH}/ws`; }

  /** Open the WebSocket (idempotent). Reconnects with backoff unless disabled. Re-attaches attached sessions. */
  connect(): void {
    this.wantOpen = true;
    if (this.ws || this._state === "connecting") return;
    this.open();
  }

  private open() {
    if (!this.WS) throw new Error("No WebSocket implementation available; pass options.WebSocket");
    if (!this.token) throw new Error("EngineClient: token required before connect() (call pair() first)");
    this.setState(this.attempt > 0 ? "reconnecting" : "connecting");
    const ws = new this.WS(this.wsUrl(), [`bearer.${this.token}`]);
    ws.binaryType = "arraybuffer";
    this.ws = ws;
    ws.onopen = () => {
      if (this.ws !== ws) return;
      this.attempt = 0;
      this.setState("open");
      for (const [sessionId, o] of this.attached) this.rawSend({ type: "session.attach", payload: { sessionId, ...o } });
      this.startPing();
    };
    ws.onmessage = (m: MessageEvent) => {
      if (typeof m.data !== "string") return;
      let ev: WsServerEvent;
      try { ev = JSON.parse(m.data) as WsServerEvent; } catch { return; }
      this.dispatch(ev);
    };
    ws.onerror = () => { /* close follows */ };
    ws.onclose = () => {
      if (this.ws !== ws) return;
      this.ws = null;
      this.stopPing();
      if (!this.wantOpen) return void this.setState("closed");
      this.scheduleReconnect();
    };
  }

  private scheduleReconnect() {
    const r = this.opts.reconnect ?? {};
    if (r.enabled === false) { this.wantOpen = false; return void this.setState("closed"); }
    const min = r.minMs ?? 500, max = r.maxMs ?? 15000, factor = r.factor ?? 2, jitter = r.jitter ?? 0.2;
    const base = Math.min(max, min * factor ** this.attempt);
    const delay = Math.round(base * (1 - jitter + Math.random() * jitter * 2));
    this.attempt++;
    this.setState("reconnecting");
    this.retryTimer = (this.opts.setTimeout ?? setTimeout)(() => { this.retryTimer = undefined; if (this.wantOpen) this.open(); }, delay);
  }

  private startPing() {
    this.stopPing();
    const ms = this.opts.keepaliveMs;
    if (!ms) return;
    // The engine ignores unknown/non-contract frames; an empty-payload ping text frame keeps SW alive.
    this.pingTimer = (this.opts.setInterval ?? setInterval)(() => { try { this.ws?.send(JSON.stringify({ type: "ping" })); } catch { /* ignore */ } }, ms);
  }
  private stopPing() { if (this.pingTimer !== undefined) { (this.opts.clearInterval ?? clearInterval)(this.pingTimer as never); this.pingTimer = undefined; } }

  /** Close and stop reconnecting. */
  close(): void {
    this.wantOpen = false;
    if (this.retryTimer !== undefined) { (this.opts.clearTimeout ?? clearTimeout)(this.retryTimer as never); this.retryTimer = undefined; }
    this.stopPing();
    const ws = this.ws;
    this.ws = null;
    try { ws?.close(); } catch { /* ignore */ }
    this.setState("closed");
  }

  /** Resolves once the socket is open (rejects on timeout). Calls connect(). */
  async whenOpen(timeoutMs = 5000): Promise<void> {
    this.connect();
    if (this._state === "open") return;
    await new Promise<void>((resolve, reject) => {
      const t = setTimeout(() => { off(); reject(new EngineUnreachableError("WebSocket did not open in time")); }, timeoutMs);
      const off = this.onState((s) => { if (s === "open") { clearTimeout(t); queueMicrotask(off); resolve(); } else if (s === "closed" && this.wantOpen === false) { clearTimeout(t); queueMicrotask(off); reject(new EngineUnreachableError("WebSocket closed")); } });
    });
  }

  /** Typed subscription to a server event type. */
  on<T extends WsServerEventType>(type: T, handler: Handler<T>): Unsubscribe {
    let set = this.handlers.get(type);
    if (!set) this.handlers.set(type, (set = new Set()));
    set.add(handler as never);
    return () => set!.delete(handler as never);
  }
  /** Subscribe to every server event. */
  onAny(handler: (e: WsServerEvent) => void): Unsubscribe { this.anyHandlers.add(handler); return () => this.anyHandlers.delete(handler); }

  private dispatch(ev: WsServerEvent) {
    for (const h of [...(this.handlers.get(ev.type) ?? [])]) { try { h(ev.payload, ev); } catch (e) { console.error("[engine-client] handler error", e); } }
    for (const h of [...this.anyHandlers]) { try { h(ev); } catch (e) { console.error("[engine-client] handler error", e); } }
  }

  private rawSend(data: string | ArrayBufferLike | ArrayBufferView): boolean | void;
  private rawSend(ev: WsClientEvent): boolean;
  private rawSend(x: unknown): boolean {
    const ws = this.ws;
    if (!ws || ws.readyState !== 1) return false;
    ws.send(typeof x === "string" || x instanceof ArrayBuffer || ArrayBuffer.isView(x) ? (x as never) : JSON.stringify(x));
    return true;
  }

  /** Send a client event. Returns false (dropped) if the socket is not open. */
  send(event: WsClientEvent): boolean { return this.rawSend(event); }

  /** Attach to a session (remembered and re-sent after reconnects). Opens the socket if needed. */
  attach(sessionId: string, o: { clientKind?: "extension" | "desktop" | "other"; host?: "chrome" | "inpage" | "desktop" } = {}): void {
    this.attached.set(sessionId, o);
    if (this._state === "open") this.send({ type: "session.attach", payload: { sessionId, ...o } });
    else this.connect();
  }
  detach(sessionId: string): void { this.attached.delete(sessionId); }

  sendPlayback(state: PlaybackState): boolean { return this.send({ type: "session.playback", payload: state }); }

  /** JSON envelope (with byteLength) followed by one binary frame. */
  private sendBinary(ev: WsClientEvent, bytes: ArrayBufferView | ArrayBuffer): boolean {
    if (!this.ws || this.ws.readyState !== 1) return false;
    this.rawSend(ev);
    this.rawSend(bytes as ArrayBufferView);
    return true;
  }
  sendAudioPcm(p: Omit<AudioPcmPayload, "sampleRate" | "channels" | "format" | "byteLength" | "dataBase64">, pcm: ArrayBufferView | ArrayBuffer): boolean {
    return this.sendBinary({ type: "audio.pcm", payload: { ...p, sampleRate: 16000, channels: 1, format: "s16le", byteLength: pcm.byteLength } }, pcm);
  }
  sendOcrFrame(p: Omit<OcrFramePayload, "byteLength" | "dataBase64">, image: ArrayBufferView | ArrayBuffer): boolean {
    return this.sendBinary({ type: "ocr.frame", payload: { ...p, byteLength: image.byteLength } }, image);
  }
  sendIngestSegment(p: Omit<IngestSegmentPayload, "byteLength" | "dataBase64">, bytes: ArrayBufferView | ArrayBuffer): boolean {
    return this.sendBinary({ type: "ingest.segment", payload: { ...p, byteLength: bytes.byteLength } }, bytes);
  }
}

const enc = encodeURIComponent;
