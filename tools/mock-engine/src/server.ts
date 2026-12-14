import { randomBytes } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import http from "node:http";
import type { AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import { basename, join } from "node:path";
import type { Card, SubtitleTrack, WsServerEvent } from "@lla/shared-types";
import { CONTRACT_VERSION, validate } from "./schemas.js";
import { MockState } from "./state.js";
import { miniParse } from "./subparse.js";
import { attachWebSocket } from "./ws.js";

export const API_PREFIX = "/api/v1";
const ENGINE_VERSION = "0.0.0-mock";

export interface MockEngineOptions {
  port?: number;
  host?: string;
  /** Directory for engine.json. Default: $XDG_RUNTIME_DIR/lla (fallback os.tmpdir()/lla). `false` disables. */
  discoveryDir?: string | false;
  /** Interval of fake job progress ticks (4 ticks to completion). */
  jobTickMs?: number;
  /** Delay between streamed /explain chunks. */
  explainChunkDelayMs?: number;
  /** Extra pre-registered bearer token (also env MOCK_ENGINE_TOKEN). */
  token?: string;
}

export interface RunningMockEngine {
  port: number;
  url: string;
  state: MockState;
  discoveryFile: string | null;
  close(): Promise<void>;
}

class HttpError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: Record<string, unknown>) { super(message); }
}
const bad = (message: string, details?: Record<string, unknown>) => new HttpError(400, "invalid_request", message, details);
const notFound = (what: string) => new HttpError(404, "not_found", `${what} not found`);

interface Ctx { params: string[]; query: URLSearchParams; body: any; req: http.IncomingMessage; res: http.ServerResponse }
type Handler = (c: Ctx) => unknown | Promise<unknown>;
interface Route { method: string; re: RegExp; handler: Handler; auth: boolean; bodySchema?: string; optionalBody?: boolean }

export function discoveryPath(dir?: string): string {
  return join(dir ?? join(process.env.XDG_RUNTIME_DIR || tmpdir(), "lla"), "engine.json");
}

export async function startMockEngine(opts: MockEngineOptions = {}): Promise<RunningMockEngine> {
  const state = new MockState({ jobTickMs: opts.jobTickMs ?? Number(process.env.MOCK_JOB_TICK_MS ?? 400) });
  const extraToken = opts.token ?? process.env.MOCK_ENGINE_TOKEN;
  if (extraToken) state.tokens.add(extraToken);
  const chunkDelay = opts.explainChunkDelayMs ?? 40;
  const now = () => new Date().toISOString();
  let broadcast: (ev: WsServerEvent, sessionId?: string) => void = () => {};
  state.emit = (ev, sid) => broadcast(ev, sid);

  const routes: Route[] = [];
  const route = (method: string, path: string, handler: Handler, o: { auth?: boolean; body?: string; optionalBody?: boolean } = {}) => {
    routes.push({ method, re: new RegExp(`^${API_PREFIX}${path.replace(/:\w+/g, "([^/]+)")}$`), handler, auth: o.auth ?? true, bodySchema: o.body, optionalBody: o.optionalBody });
  };
  const needMedia = (id: string) => state.library.find((m) => m.media.mediaId === id) ?? (() => { throw notFound(`media ${id}`); })();
  const needSession = (id: string) => state.sessions.get(id) ?? (() => { throw notFound(`session ${id}`); })();
  const needModel = (id: string) => state.models.find((m) => m.entry.id === id) ?? (() => { throw notFound(`model ${id}`); })();
  const offlineChanged = () => state.emit({ type: "offline.changed", payload: state.offlineStatus() });

  // ---- REST routes (A3.2)
  route("POST", "/pair", (c) => {
    if (!/^\d{6}$/.test(String(c.body.code))) throw bad("code must be a 6-digit pairing code");
    const token = randomBytes(24).toString("hex");
    state.tokens.add(token);
    return { token, contractVersion: CONTRACT_VERSION, engineVersion: ENGINE_VERSION };
  }, { auth: false, body: "PairRequest" });
  route("GET", "/health", () => ({ status: "ok", engineVersion: ENGINE_VERSION, contractVersion: CONTRACT_VERSION, offlineMode: state.settings.offlineMode ?? false, uptimeSec: (Date.now() - state.startedAt) / 1000 }));
  route("GET", "/hardware", () => state.hardware);
  route("GET", "/models", () => ({ models: state.models, hardware: state.hardware }));
  route("POST", "/models/:id/download", (c) => {
    const m = needModel(c.params[0]!);
    if (m.availability.status === "unavailable") throw new HttpError(409, "model_unavailable", m.availability.reason ?? "Model not available on this device");
    const job = state.startJob("model_download", { message: `Downloading ${m.entry.id}`, payload: { modelId: m.entry.id } }, () => {
      m.installed = true;
      state.emit({ type: "models.changed", payload: { modelIds: [m.entry.id], reason: "download" } });
      offlineChanged();
    });
    m.downloadJobId = job.id;
    return { jobId: job.id };
  });
  route("POST", "/models/:id/select", (c) => {
    const m = needModel(c.params[0]!);
    const role = c.body.role ?? m.entry.kind;
    if (!["asr", "mt", "llm", "ocr"].includes(role)) throw bad("assets cannot be selected");
    if (m.availability.status === "unavailable") throw new HttpError(409, "model_unavailable", m.availability.reason ?? "Model not available");
    if (!m.installed) throw new HttpError(409, "model_not_installed", "Download the model first");
    for (const o of state.models) if (o.entry.kind === role) o.selected = o.entry.id === m.entry.id;
    state.settings.device = { ...state.settings.device, selectedModels: { ...state.settings.device?.selectedModels, [role]: m.entry.id } };
    state.emit({ type: "models.changed", payload: { modelIds: [m.entry.id], reason: "select" } });
    return { selected: state.settings.device.selectedModels };
  }, { body: "ModelSelectRequest", optionalBody: true });
  route("POST", "/sessions", (c) => {
    const id = state.nextId("session", "sess");
    state.sessions.set(id, { id, mediaId: c.body.media.mediaId, helpLang: c.body.helpLang ?? "en", timeMs: 0, rate: 1, paused: true, extraTracks: [] });
    return { sessionId: id, mediaId: c.body.media.mediaId };
  }, { body: "CreateSessionRequest" });
  route("POST", "/sessions/:id/tracks", (c) => {
    const s = needSession(c.params[0]!);
    const trackId = state.nextId("track", "track-up");
    const lang = c.body.lang ?? "und";
    const ep = state.episodes.get(lang);
    const cues = miniParse(c.body.body, trackId);
    const track: SubtitleTrack = { id: trackId, lang, kind: c.body.kind, label: c.body.label ?? `Uploaded (${c.body.format})`, cues: cues.length ? cues : structuredClone(ep?.track.cues ?? []) };
    s.extraTracks.push(track);
    const job = state.startJob("process_track", { message: "Tokenizing uploaded track", payload: { sessionId: s.id, trackId } });
    state.emit({ type: "session.tracks", payload: { sessionId: s.id, tracks: state.tracksFor(s) } }, s.id);
    return { trackId, jobId: job.id };
  }, { body: "UploadTrackRequest" });
  route("POST", "/lookup", (c) => {
    const { lang, cueText, tokenIndex, helpLang } = c.body;
    const ep = state.episodes.get(lang);
    const cue = ep?.track.cues.find((x: any) => x.text === cueText);
    let hit = cue && ep!.lookups[`${cue.id}:${tokenIndex}`];
    if (!hit) {
      const surface = cueText.slice(0, 12);
      hit = { token: { surface, lemma: surface, pos: "unknown", start: 0, end: surface.length, isWord: true }, entries: [{ lemma: surface, senses: [{ gloss: "(mock) no fixture for this cue", glossLang: "en", source: "mock-dict" }] }], sourceChain: ["dict"], seenCount: 0, examples: [] };
    }
    const out = structuredClone(hit);
    for (const e of out.entries) {
      const keep = e.senses.filter((s: any) => s.glossLang === "en" || s.glossLang === helpLang);
      if (keep.length) e.senses = keep;
    }
    const v = out.token.lemmaId ? state.vocab.get(out.token.lemmaId) : undefined;
    if (v) { out.token.state = v.state; v.lookupCount = (v.lookupCount ?? 0) + 1; }
    return out;
  }, { body: "LookupRequest" });
  route("POST", "/explain", async (c) => {
    const { cueText, helpLang, mode, question } = c.body;
    const text = mode === "ask"
      ? `(mock answer in ${helpLang}) You asked: "${question ?? ""}". About "${cueText}": the sentence is a plain everyday statement; the grammar is regular and no special nuance is expected here.`
      : `(mock explanation in ${helpLang}) "${cueText}" is an everyday sentence. Break it into words, find the verb, then check particles or endings. This is canned text from the mock engine.`;
    c.res.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache", Connection: "keep-alive", ...cors(c.req) });
    const words = text.split(" ");
    for (let i = 0; i < words.length; i += 3) {
      c.res.write(`data: ${JSON.stringify({ text: words.slice(i, i + 3).join(" ") + " ", done: false })}\n\n`);
      if (chunkDelay) await new Promise((r) => setTimeout(r, chunkDelay));
    }
    c.res.write(`data: ${JSON.stringify({ text: "", done: true, model: "mock-llm" })}\n\n`);
    c.res.end();
    return STREAMED;
  }, { body: "ExplainRequest" });
  route("PUT", "/words/:lemmaId", (c) => {
    const id = Number(c.params[0]);
    const v = Number.isInteger(id) ? state.setWordState(id, c.body.state) : undefined;
    if (!v) throw notFound(`lemma ${c.params[0]}`);
    state.emit({ type: "vocab.changed", payload: { lemmaIds: [id], states: { [id]: v.state } } });
    return { lemmaId: id, state: v.state, updatedAt: v.updatedAt };
  }, { body: "WordStateRequest" });
  route("POST", "/cards", (c) => {
    const b = c.body;
    const card: Card = { id: state.nextId("card", "card-new"), template: b.template, sentence: b.sentence, media: b.media, startMs: b.startMs, endMs: b.endMs };
    if (b.lemmaId !== undefined) card.lemmaId = b.lemmaId;
    if (b.translation) card.translation = b.translation;
    if (b.audioPath || b.audioBase64) card.audioPath = b.audioPath ?? `mock://media/${card.id}.opus`;
    if (b.imagePath || b.imageBase64) card.imagePath = b.imagePath ?? `mock://media/${card.id}.webp`;
    state.cards.push(card); state.queue.push(card);
    return { card };
  }, { body: "CreateCardRequest" });
  route("GET", "/review/next", () => ({ card: state.queue[0] ?? null, dueCount: state.queue.length, newCount: state.queue.filter((c) => c.id.startsWith("card-new")).length }));
  route("POST", "/review/:cardId", (c) => {
    const i = state.queue.findIndex((x) => x.id === c.params[0]);
    if (i < 0) throw notFound(`card ${c.params[0]}`);
    state.queue.splice(i, 1);
    const days = { again: 0.007, hard: 1, good: 3, easy: 7 }[c.body.rating as "again"];
    return { cardId: c.params[0], nextDueAt: new Date(Date.now() + days * 86400000).toISOString(), next: state.queue[0] ?? null };
  }, { body: "ReviewAnswerRequest" });
  route("GET", "/media", (c) => {
    const lang = c.query.get("lang");
    const items = state.library.filter((m) => !lang || m.lang === lang);
    return { items, total: items.length };
  });
  route("POST", "/media/import", (c) => {
    if (!c.body.path && !c.body.url) throw bad("path or url is required");
    const mediaId = state.nextId("media", "import");
    const title = c.body.title ?? (c.body.path ? basename(c.body.path) : c.body.url);
    const summary = { media: { mediaId, source: c.body.path ? "local" : "generic", title, ...(c.body.url ? { url: c.body.url } : {}) }, lang: c.body.lang, addedAt: now(), lastPositionMs: 0, ...(c.body.path ? { localPath: c.body.path } : {}) } as any;
    const job = state.startJob("import", { mediaId, message: `Importing ${title}` }, () => { state.library.push(summary); });
    return { mediaId, jobId: job.id };
  }, { body: "ImportMediaRequest" });
  route("GET", "/media/:id", (c) => {
    const d = state.details.get(c.params[0]!);
    if (d) return d;
    const s = needMedia(c.params[0]!);
    return { media: s.media, lang: s.lang, addedAt: s.addedAt, lastPositionMs: s.lastPositionMs, ...(s.localPath ? { localPath: s.localPath } : {}), tracks: [], ...(s.comprehension ? { comprehension: s.comprehension } : {}) };
  });
  route("POST", "/media/:id/link", (c) => {
    const a = needMedia(c.params[0]!), b = needMedia(c.body.otherMediaId);
    const d = state.details.get(a.media.mediaId);
    if (d) d.aliases = [...new Set([...(d.aliases ?? []), b.media.mediaId])];
    return { mediaId: a.media.mediaId, linkedMediaId: b.media.mediaId };
  }, { body: "MediaLinkRequest" });
  route("GET", "/settings", () => state.settings);
  route("PUT", "/settings", (c) => {
    const prev = state.settings.offlineMode;
    const b = c.body;
    state.settings = { ...state.settings, ...b, user: { ...state.settings.user, ...b.user }, device: { ...state.settings.device, ...b.device, selectedModels: { ...state.settings.device?.selectedModels, ...b.device?.selectedModels } } };
    if (state.settings.offlineMode !== prev) offlineChanged();
    return state.settings;
  }, { body: "Settings" });
  route("GET", "/jobs", () => ({ jobs: state.jobs }));
  route("GET", "/vocab", (c) => {
    const q = Object.fromEntries([...c.query.entries()].map(([k, v]) => [k, k === "limit" || k === "offset" ? Number(v) : v]));
    const r = validate("VocabQuery", q);
    if (!r.ok) throw bad("invalid query", { errors: r.errors });
    let items = [...state.vocab.values()].filter((v) => (!q.lang || v.lang === q.lang) && (!q.state || v.state === q.state) && (!q.q || v.lemma.includes(String(q.q).toLowerCase()) || (v.reading ?? "").includes(String(q.q))));
    const sorts: Record<string, (a: any, b: any) => number> = { seen: (a, b) => b.seenCount - a.seenCount, recent: (a, b) => (b.updatedAt ?? "").localeCompare(a.updatedAt ?? ""), alpha: (a, b) => a.lemma.localeCompare(b.lemma), freq: (a, b) => a.lemmaId - b.lemmaId };
    items.sort(sorts[(q.sort as string) ?? "seen"]!);
    const total = items.length;
    const off = (q.offset as number) ?? 0;
    items = items.slice(off, q.limit ? off + (q.limit as number) : undefined);
    return { items, total };
  });
  route("GET", "/stats", () => state.stats);
  route("POST", "/downloads", (c) => {
    const mediaId = c.body.mediaId ?? state.nextId("media", "dl");
    const ingest = c.body.strategy === "ingest";
    const job = state.startJob("download", { mediaId, message: `Download (${c.body.strategy})`, payload: { strategy: c.body.strategy } }, () => {
      if (!state.library.some((m) => m.media.mediaId === mediaId)) state.library.push({ media: { mediaId, source: "generic", ...(c.body.pageUrl ? { url: c.body.pageUrl } : {}), title: "Downloaded media" }, addedAt: now(), lastPositionMs: 0 } as any);
    }, !ingest);
    return { jobId: job.id, mediaId };
  }, { body: "DownloadRequest" });
  route("POST", "/sessions/:id/autosync", (c) => {
    needSession(c.params[0]!);
    return { trackId: c.body.trackId, offsetMs: -120, confidence: 0.93 };
  }, { body: "AutosyncRequest" });
  route("GET", "/offline/status", () => state.offlineStatus());
  route("GET", "/tools", () => ({
    tools: [
      { id: "ffmpeg", label: "FFmpeg", neededFor: "playing and importing videos, audio for transcription", required: true, found: true, path: "/usr/bin/ffmpeg", version: "ffmpeg version 7.1", bundled: false },
      { id: "llama-server", label: "llama.cpp (llama-server)", neededFor: "Ask and AI word definitions", required: false, found: false, bundled: false, installHint: "sudo pacman -S llama-cpp ggml-cuda (or set LLA_LLAMA_SERVER)" },
      { id: "java", label: "Java runtime", neededFor: "the better Vietnamese word splitter (VnCoreNLP)", required: false, found: true, path: "/usr/bin/java", version: "openjdk version \"21.0.5\"", bundled: false },
    ],
  }));
  route("POST", "/assets/download-all", () => {
    const todo = state.models.filter((m) => !m.installed && m.availability.status !== "unavailable" && (m.entry.kind === "asset" || m.selected));
    const jobIds = todo.map((m) => state.startJob("model_download", { message: `Downloading ${m.entry.id}`, payload: { modelId: m.entry.id } }, () => {
      m.installed = true;
      state.emit({ type: "models.changed", payload: { modelIds: [m.entry.id], reason: "download" } });
      offlineChanged();
    }).id);
    return { jobIds, totalSizeGb: Math.round(todo.reduce((a, m) => a + (m.entry.file?.sizeGb ?? 0), 0) * 100) / 100 };
  });
  route("GET", "/_mock/stats", () => ({ ...state.traffic, sessions: state.sessions.size }));

  // ---- HTTP plumbing
  const STREAMED = Symbol("streamed");
  function cors(req: http.IncomingMessage): Record<string, string> {
    return { "Access-Control-Allow-Origin": (req.headers.origin as string) || "*", "Access-Control-Allow-Headers": "Authorization, Content-Type", "Access-Control-Allow-Methods": "GET, POST, PUT, DELETE, OPTIONS", "Access-Control-Max-Age": "600", Vary: "Origin" };
  }
  const sendJson = (req: http.IncomingMessage, res: http.ServerResponse, status: number, body: unknown) => {
    res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", ...cors(req) });
    res.end(JSON.stringify(body));
  };
  const readBody = (req: http.IncomingMessage) => new Promise<string>((resolve, reject) => {
    const chunks: Buffer[] = [];
    req.on("data", (d) => chunks.push(d)).on("end", () => resolve(Buffer.concat(chunks).toString("utf8"))).on("error", reject);
  });
  const tokenOk = (req: http.IncomingMessage) => {
    const m = /^Bearer (.+)$/i.exec(req.headers.authorization ?? "");
    return !!m && state.tokens.has(m[1]!);
  };

  const server = http.createServer(async (req, res) => {
    try {
      const url = new URL(req.url ?? "/", "http://127.0.0.1");
      if (req.method === "OPTIONS") { res.writeHead(204, cors(req)); return void res.end(); }
      let matched: { r: Route; m: RegExpExecArray } | undefined;
      let pathKnown = false;
      for (const r of routes) {
        const m = r.re.exec(url.pathname);
        if (!m) continue;
        pathKnown = true;
        if (r.method === req.method) { matched = { r, m }; break; }
      }
      if (!matched) throw pathKnown ? new HttpError(405, "method_not_allowed", `${req.method} not allowed on ${url.pathname}`) : notFound(`route ${url.pathname}`);
      const { r, m } = matched;
      if (r.auth && !tokenOk(req)) throw new HttpError(401, "unauthorized", "Missing or invalid bearer token; pair first via POST /api/v1/pair");
      let body: any;
      if (r.method !== "GET") {
        const raw = await readBody(req);
        if (raw.trim()) { try { body = JSON.parse(raw); } catch { throw bad("body is not valid JSON"); } }
        else if (r.optionalBody) body = {};
        else if (r.bodySchema) throw bad("JSON body required");
        if (r.bodySchema && body !== undefined) {
          const v = validate(r.bodySchema, body);
          if (!v.ok) throw bad(`body does not match ${r.bodySchema}`, { errors: v.errors });
        }
      }
      const result = await r.handler({ params: m.slice(1).map(decodeURIComponent), query: url.searchParams, body, req, res });
      if (result !== STREAMED) sendJson(req, res, 200, result);
    } catch (e) {
      if (res.headersSent) return void res.end();
      if (e instanceof HttpError) sendJson(req, res, e.status, { code: e.code, message: e.message, ...(e.details ? { details: e.details } : {}) });
      else { console.error(e); sendJson(req, res, 500, { code: "internal", message: String(e) }); }
    }
  });

  const ws = attachWebSocket(server, state, { path: `${API_PREFIX}/ws`, tokenOk: (req) => {
    const q = new URL(req.url ?? "/", "http://x").searchParams.get("token");
    const sub = String(req.headers["sec-websocket-protocol"] ?? "").split(",").map((s) => s.trim()).find((s) => s.startsWith("bearer."));
    return tokenOk(req) || (!!q && state.tokens.has(q)) || (!!sub && state.tokens.has(sub.slice(7)));
  } });
  broadcast = ws.broadcast;

  await new Promise<void>((resolve, reject) => { server.once("error", reject); server.listen(opts.port ?? 47100, opts.host ?? "127.0.0.1", resolve); });
  const port = (server.address() as AddressInfo).port;

  let discoveryFile: string | null = null;
  if (opts.discoveryDir !== false) {
    discoveryFile = discoveryPath(opts.discoveryDir);
    mkdirSync(join(discoveryFile, ".."), { recursive: true });
    const tmp = `${discoveryFile}.${process.pid}.tmp`;
    writeFileSync(tmp, JSON.stringify({ port, pid: process.pid, mock: true }) + "\n");
    renameSync(tmp, discoveryFile);
  }

  return {
    port, url: `http://127.0.0.1:${port}`, state, discoveryFile,
    async close() {
      state.close(); ws.close();
      server.closeAllConnections();
      await new Promise<void>((r) => server.close(() => r()));
      if (discoveryFile) {
        try { if (JSON.parse(readFileSync(discoveryFile, "utf8")).pid === process.pid) rmSync(discoveryFile); } catch { /* already gone */ }
      }
    },
  };
}
