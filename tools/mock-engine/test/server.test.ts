import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import WebSocket from "ws";
import { startMockEngine, type RunningMockEngine } from "../src/index.js";
import { validate } from "../src/schemas.js";

let eng: RunningMockEngine;
let token = "";
const dir = mkdtempSync(join(tmpdir(), "lla-mock-"));

async function api(method: string, path: string, body?: unknown, auth = true) {
  const res = await fetch(`${eng.url}/api/v1${path}`, { method, headers: { ...(body !== undefined ? { "Content-Type": "application/json" } : {}), ...(auth ? { Authorization: `Bearer ${token}` } : {}) }, body: body !== undefined ? JSON.stringify(body) : undefined });
  const text = await res.text();
  return { status: res.status, json: text && res.headers.get("content-type")?.includes("json") ? JSON.parse(text) : text, res };
}
function ok(schema: string, data: unknown) {
  const r = validate(schema, data);
  expect(r.errors, `${schema} validation`).toEqual([]);
}

class Client {
  events: any[] = [];
  constructor(public ws: WebSocket) { ws.on("message", (d, bin) => { if (!bin) this.events.push(JSON.parse(d.toString())); }); }
  static async open(url: string, tok: string) {
    const ws = new WebSocket(url.replace("http", "ws") + "/api/v1/ws", { headers: { Authorization: `Bearer ${tok}` } });
    await new Promise((res, rej) => { ws.once("open", res); ws.once("error", rej); });
    return new Client(ws);
  }
  async next(type: string, pred: (p: any) => boolean = () => true, ms = 3000): Promise<any> {
    const t0 = Date.now();
    for (;;) {
      const i = this.events.findIndex((e) => e.type === type && pred(e.payload));
      if (i >= 0) return this.events.splice(i, 1)[0];
      if (Date.now() - t0 > ms) throw new Error(`timeout waiting for ${type}; have ${JSON.stringify(this.events.map((e) => e.type))}`);
      await new Promise((r) => setTimeout(r, 10));
    }
  }
}

beforeAll(async () => { eng = await startMockEngine({ port: 0, discoveryDir: dir, jobTickMs: 15, explainChunkDelayMs: 1 }); });
afterAll(async () => { await eng.close(); });

describe("schema validator sanity", () => {
  it("rejects bad data", () => {
    expect(validate("Token", { surface: "x" }).ok).toBe(false);
    expect(validate("SubtitleTrack", { id: "a", lang: "xx", kind: "human" }).ok).toBe(false);
  });
});

describe("discovery + auth", () => {
  it("writes engine.json", () => {
    const f = JSON.parse(readFileSync(join(dir, "engine.json"), "utf8"));
    expect(f).toEqual({ port: eng.port, pid: process.pid, mock: true });
  });
  it("requires a token everywhere except /pair", async () => {
    expect((await api("GET", "/health", undefined, false)).status).toBe(401);
    expect((await api("POST", "/pair", { code: "12ab56" }, false)).status).toBe(400);
    const r = await api("POST", "/pair", { code: "123456", clientKind: "other" }, false);
    expect(r.status).toBe(200);
    ok("PairResponse", r.json);
    token = r.json.token;
    expect((await api("GET", "/health")).status).toBe(200);
  });
});

describe("REST", () => {
  it("health / hardware / models / settings / jobs / stats / offline / vocab / media", async () => {
    const checks: [string, string, string][] = [
      ["/health", "HealthResponse", ""], ["/hardware", "HardwareProfile", ""], ["/models", "ModelsResponse", ""], ["/settings", "Settings", ""],
      ["/jobs", "JobsResponse", ""], ["/stats", "StatsResponse", ""], ["/offline/status", "OfflineStatus", ""], ["/vocab", "VocabResponse", ""],
      ["/vocab?lang=ja&state=learning&sort=alpha&limit=3", "VocabResponse", ""], ["/media", "MediaListResponse", ""], ["/media/ko-ep1", "MediaDetail", ""], ["/media/ja-ep2", "MediaDetail", ""],
    ];
    for (const [p, s] of checks) { const r = await api("GET", p); expect(r.status, p).toBe(200); ok(s, r.json); }
    const hw = (await api("GET", "/hardware")).json;
    expect(hw.profile).toBe("low");
    const models = (await api("GET", "/models")).json.models;
    const status = Object.fromEntries(models.map((m: any) => [m.entry.id, m.availability.status]));
    expect(new Set(Object.values(status))).toEqual(new Set(["recommended", "full_gpu", "slower", "unavailable"]));
    expect((await api("GET", "/vocab?lang=ja&limit=3")).json.items).toHaveLength(3);
    expect((await api("GET", "/media/nope")).status).toBe(404);
    expect((await api("GET", "/vocab?sort=bogus")).status).toBe(400);
  });

  it("sessions, tracks, lookup, explain", async () => {
    const media = (await api("GET", "/media/ja-ep1")).json.media;
    const s = await api("POST", "/sessions", { media, helpLang: "en" });
    ok("CreateSessionResponse", s.json);
    const up = await api("POST", "/sessions/" + s.json.sessionId + "/tracks", { format: "srt", lang: "en", kind: "user_file", body: "1\n00:00:01,000 --> 00:00:02,000\nHello\n" });
    ok("UploadTrackResponse", up.json);
    expect((await api("POST", "/sessions/none/tracks", { format: "srt", kind: "user_file", body: "" })).status).toBe(404);
    const detail = (await api("GET", "/media/ja-ep1")).json;
    const cue = detail.tracks[0].cues[1];
    const idx = cue.tokens.findIndex((t: any) => t.isWord);
    const l = await api("POST", "/lookup", { lang: "ja", cueText: cue.text, tokenIndex: idx, helpLang: "de" });
    ok("LookupResult", l.json);
    expect(l.json.entries[0].senses.map((x: any) => x.glossLang)).toEqual(["en", "de"]);
    const ex = await fetch(`${eng.url}/api/v1/explain`, { method: "POST", headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }, body: JSON.stringify({ lang: "ja", cueText: cue.text, helpLang: "en", mode: "ask", question: "why?" }) });
    expect(ex.headers.get("content-type")).toContain("text/event-stream");
    const chunks = (await ex.text()).split("\n\n").filter(Boolean).map((b) => JSON.parse(b.replace(/^data: /, "")));
    expect(chunks.length).toBeGreaterThan(2);
    chunks.forEach((c) => ok("ExplainChunk", c));
    expect(chunks.at(-1).done).toBe(true);
    const a = await api("POST", `/sessions/${s.json.sessionId}/autosync`, { trackId: "x", method: "whisper" });
    ok("AutosyncResponse", a.json);
  });

  it("cards and review", async () => {
    const media = (await api("GET", "/media/de-ep1")).json.media;
    const c = await api("POST", "/cards", { template: "sentence", sentence: "Hallo", media, startMs: 0, endMs: 1000, audioBase64: "AAAA" });
    ok("CreateCardResponse", c.json);
    const n = await api("GET", "/review/next");
    ok("ReviewNextResponse", n.json);
    expect(n.json.card).not.toBeNull();
    const r = await api("POST", `/review/${n.json.card.id}`, { rating: "good" });
    ok("ReviewAnswerResponse", r.json);
    expect((await api("POST", "/review/unknown", { rating: "good" })).status).toBe(404);
  });

  it("media link, settings, models", async () => {
    const l = await api("POST", "/media/ja-ep1/link", { otherMediaId: "ja-ep2", relation: "mirror" });
    ok("MediaLinkResponse", l.json);
    const st = (await api("PUT", "/settings", { user: { fontScale: 1.2 } })).json;
    ok("Settings", st);
    expect(st.user.fontScale).toBe(1.2);
    expect(st.targetLangs).toHaveLength(6);
    expect((await api("POST", "/models/llm-qwen-32b-q4/download", {})).status).toBe(409);
    expect((await api("POST", "/models/asr-whisper-large-v3-int8/select", {})).status).toBe(409);
    const sel = await api("POST", "/models/asr-whisper-small-int8/select", {});
    ok("ModelSelectResponse", sel.json);
    expect(sel.json.selected.asr).toBe("asr-whisper-small-int8");
  });
});

describe("WebSocket + jobs", () => {
  it("rejects unauthenticated sockets", async () => {
    const ws = new WebSocket(eng.url.replace("http", "ws") + "/api/v1/ws");
    await expect(new Promise((res, rej) => { ws.once("open", res); ws.once("error", rej); })).rejects.toBeTruthy();
  });

  it("attach, playback, audio.pcm (JSON+binary and base64), ocr, vocab.changed, jobs, models, offline", async () => {
    const media = (await api("GET", "/media/ko-ep1")).json.media;
    const sid = (await api("POST", "/sessions", { media })).json.sessionId;
    const c = await Client.open(eng.url, token);
    const send = (o: unknown) => c.ws.send(JSON.stringify(o));

    send({ type: "session.attach", payload: { sessionId: sid, clientKind: "other", host: "desktop" } });
    const tracks = await c.next("session.tracks");
    ok("WsServerEvent", tracks);
    expect(tracks.payload.tracks[0].lang).toBe("ko");
    expect(tracks.payload.tracks[0].cues.length).toBeGreaterThan(10);
    ok("WsServerEvent", await c.next("session.cueUpdate", (p) => p.live === false));

    send({ type: "session.playback", payload: { sessionId: sid, timeMs: 5000, rate: 1, paused: false } });

    const before = (await api("GET", "/_mock/stats")).json;
    send({ type: "audio.pcm", payload: { sessionId: sid, seq: 0, timestampMs: 100, sampleRate: 16000, channels: 1, format: "s16le", byteLength: 6400 } });
    c.ws.send(Buffer.alloc(6400), { binary: true });
    const live = await c.next("session.cueUpdate", (p) => p.live === true);
    ok("WsServerEvent", live);
    send({ type: "audio.pcm", payload: { sessionId: sid, seq: 1, timestampMs: 300, sampleRate: 16000, channels: 1, format: "s16le", dataBase64: Buffer.alloc(100).toString("base64") } });
    send({ type: "ocr.frame", payload: { sessionId: sid, seq: 0, timestampMs: 100, mime: "image/jpeg", byteLength: 10 } });
    c.ws.send(Buffer.alloc(10), { binary: true });
    expect((await c.next("session.cueUpdate", (p) => p.trackId.endsWith("-ocr"))).payload.live).toBe(true);
    await new Promise((r) => setTimeout(r, 50));
    const after = (await api("GET", "/_mock/stats")).json;
    expect(after.pcmChunks - before.pcmChunks).toBe(2);
    expect(after.pcmBytes - before.pcmBytes).toBe(6500);
    expect(after.ocrFrames - before.ocrFrames).toBe(1);
    expect(after.playbackEvents).toBeGreaterThan(before.playbackEvents - 1);

    // vocab.changed after PUT /words
    const lemmaId = tracks.payload.tracks[0].cues[0].tokens.find((t: any) => t.lemmaId).lemmaId;
    const put = await api("PUT", `/words/${lemmaId}`, { state: "known" });
    ok("WordStateResponse", put.json);
    const vc = await c.next("vocab.changed");
    ok("WsServerEvent", vc);
    expect(vc.payload.states[lemmaId]).toBe("known");
    expect((await api("PUT", "/words/999999", { state: "known" })).status).toBe(404);

    // job.progress via /media/import
    const imp = await api("POST", "/media/import", { path: "/tmp/video.mkv", lang: "ja" });
    ok("ImportMediaResponse", imp.json);
    const done = await c.next("job.progress", (p) => p.id === imp.json.jobId && p.status === "done");
    ok("WsServerEvent", done);
    expect((await api("GET", "/media")).json.items.some((m: any) => m.media.mediaId === imp.json.mediaId)).toBe(true);
    expect((await api("POST", "/media/import", {})).status).toBe(400);

    // job.progress via /downloads (url) and ingest segments
    const dl = await api("POST", "/downloads", { strategy: "url", pageUrl: "https://example.test/v" });
    ok("DownloadResponse", dl.json);
    await c.next("job.progress", (p) => p.id === dl.json.jobId && p.status === "done");
    const ing = await api("POST", "/downloads", { strategy: "ingest" });
    send({ type: "ingest.segment", payload: { jobId: ing.json.jobId, seq: 0, kind: "muxed", byteLength: 4 } });
    c.ws.send(Buffer.alloc(4), { binary: true });
    await c.next("job.progress", (p) => p.id === ing.json.jobId && p.progress > 0);
    send({ type: "ingest.segment", payload: { jobId: ing.json.jobId, seq: 1, kind: "muxed", byteLength: 0, last: true } });
    await c.next("job.progress", (p) => p.id === ing.json.jobId && p.status === "done");

    // models.changed + offline.changed
    const md = await api("POST", "/models/asset-spacy-de-core-news-lg/download", {});
    ok("JobRef", md.json);
    expect((await c.next("models.changed", (p) => p.reason === "download"))).toBeTruthy();
    const off = await c.next("offline.changed");
    ok("WsServerEvent", off);
    expect(off.payload.features.find((f: any) => f.feature === "tokenize.de").available).toBe(true);
    await api("PUT", "/settings", { offlineMode: true });
    expect((await c.next("offline.changed", (p) => p.offlineMode === true))).toBeTruthy();

    const all = await api("POST", "/assets/download-all", {});
    ok("AssetsDownloadAllResponse", all.json);
    c.ws.close();
  });
});
