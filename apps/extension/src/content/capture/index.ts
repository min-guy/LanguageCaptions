import { trackElements } from "../../download/pagesubs.js";
import { addRanges, CAPTURE_CHANNEL, firstGap, hasFragment, nextStep, pageSubtitles, parseCaptureOut, savable, seconds, trackFor, type CaptureCmd, type CaptureOut, type PageSubtitle, type Ranges } from "../../download/capture.js";
import { toBase64 } from "../../shared/base64.js";
import type { ContentContext } from "../index.js";

/** Chunks waiting for the engine: above HIGH the player is paused until they're below LOW. */
const HIGH = 192 * 1024 * 1024;
const LOW = 64 * 1024 * 1024;
// Stopped when nothing new reached the player for this long. Some sites send the video through a slow server of
// their own (about a minute per piece was seen), so this is generous: anything that arrives counts.
const STALL_MS = 180_000;
/** Times a player may start over (recovering from an error) before the save pauses instead. */
const MAX_RESTARTS = 5;
const MAX_SUBS = 40; // the engine keeps the languages you study or read, so all of the page's go

const cmd = (type: CaptureCmd["type"]) => window.postMessage({ channel: CAPTURE_CHANNEL, dir: "cmd", type } satisfies CaptureCmd, "*");

/** The page's main video: the biggest <video> (open shadow roots included) that plays from a MediaSource. */
function mainVideo(doc: Document): HTMLVideoElement | null {
  const found: HTMLVideoElement[] = [];
  const walk = (root: Document | ShadowRoot) => {
    found.push(...root.querySelectorAll("video"));
    for (const el of root.querySelectorAll("*")) if (el.shadowRoot) walk(el.shadowRoot);
  };
  walk(doc);
  const area = (v: HTMLVideoElement) => v.clientWidth * v.clientHeight + (v.currentSrc.startsWith("blob:") ? 1e9 : 0);
  return found.sort((a, b) => area(b) - area(a))[0] ?? null;
}

const ranges = (tr: TimeRanges): Ranges => Array.from({ length: tr.length }, (_, i) => [tr.start(i), tr.end(i)] as [number, number]);
const clock = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** Subtitles for the saved video: the files the page lists, plus any the player loaded that the list missed. */
function subtitlesOf(doc: Document, loaded: Map<string, { format: string; lang?: string }>): PageSubtitle[] {
  const listed: PageSubtitle[] = [
    ...trackElements(doc, doc.baseURI).map((t) => ({ url: t.url, label: t.label ?? t.lang ?? "", lang: t.lang ?? "", format: t.format ?? "vtt" })),
    ...pageSubtitles(doc.documentElement?.innerHTML ?? ""),
  ];
  const urls = new Set(listed.map((s) => s.url));
  for (const [url, s] of loaded) {
    if (urls.has(url) || !["vtt", "srt", "ass"].includes(s.format) || !s.lang) continue;
    listed.push({ url, label: s.lang, lang: s.lang, format: s.format as PageSubtitle["format"] });
  }
  return listed.slice(0, MAX_SUBS);
}

/**
 * Save from the player, isolated side (see download/capture.ts). The background reloads this frame for a capture
 * (or, for a resume, answers the player's first hello), so the MAIN-world recorder has everything from the
 * player's first byte; this side plays the video muted and fast, skips ahead inside the buffer, goes back to
 * any gap, and streams each chunk to the engine together with the page's subtitle files.
 */
export default function captureModule(ctx: ContentContext): void {
  let run: ReturnType<typeof capture> | null = null;
  let asked = false;
  const loaded = new Map<string, { format: string; lang?: string }>(); // subtitles the player fetched
  ctx.onMain((type, payload) => {
    const p = payload as { url?: string; format?: string; lang?: string } | null;
    if (type === "capture.subtitle" && p?.url && p.format && loaded.size < 50) loaded.set(p.url, { format: p.format, ...(p.lang ? { lang: p.lang } : {}) });
  });
  window.addEventListener("message", (ev) => {
    const m = parseCaptureOut(ev, window);
    if (!m) return;
    if (m.type === "mse" && !asked) {
      asked = true;
      void ctx.send("capture.hello", { buffers: m.buffers }).then((r) => {
        const token = (r as { token?: string } | undefined)?.token;
        if (token) start(token);
        else if (!run) cmd("release");
      });
    }
    run?.on(m);
  });
  const start = (token: string, drm?: boolean) => {
    if (run) return;
    if (drm) { run = { on: () => undefined }; startDrmCapture(token, ctx); return; }
    run = capture(ctx, token, () => subtitlesOf(document, loaded));
    cmd("arm");
  };
  ctx.onMessage((type, payload) => {
    if (type === "capture.reload") { setTimeout(() => location.reload(), 50); return { ok: true }; }
    if (type === "capture.start") { const p = payload as { token: string; drm?: boolean }; start(p.token, p.drm); return { ok: true }; }
    return undefined;
  });
}

interface Begun { ok: boolean; ingestId?: string; error?: string; received?: Record<string, number[]>; tracks?: Record<string, string>; covered?: [number, number][] }

function capture(ctx: ContentContext, token: string, subtitles: () => PageSubtitle[]) {
  let buffers: { sb: number; mime: string }[] = [];
  const taken = new Map<number, string>();
  const index: Record<string, number> = { v: 0, a: 0 };
  let ingestId: Promise<string> | null = null;
  let queue: Promise<void> = Promise.resolve();
  let queued = 0;
  let chunks = 0;
  let covered: Ranges = [];
  let saved: Ranges | null = null; // a resumed capture: what the engine has (the stream's clock)
  let tso: number | null = null; // the player's offset from the stream's clock to the video's time
  let grewAt = Date.now();
  let lastPct = -1;
  let held = false; // paused for the engine to catch up
  let over = false;
  let v: HTMLVideoElement | null = null;
  const startedAt = Date.now();
  let before: { muted: boolean; volume: number } | null = null;
  let duration: (d: number) => void = () => undefined;
  let known: number | null = null; // the video's length: another length after a restart is another video
  const durationKnown = new Promise<number>((ok) => { duration = ok; });

  /** keep: what reached the engine stays, and opening the page again continues from there. */
  const fail = (error: string, keep = false) => {
    if (over) return;
    over = true;
    console.error(`[CAPTURE] ${error}`);
    restore();
    void ctx.send("ingest.done", { token, ok: false, error, ...(keep ? { paused: true } : {}) });
  };
  const restore = () => {
    clearInterval(timer);
    if (!v) return;
    try { v.pause(); v.playbackRate = 1; if (before) { v.muted = before.muted; v.volume = before.volume; } } catch { /* gone */ }
  };

  const begin = async (webm = false): Promise<string> => {
    if (!webm) {
      const bad = buffers.find((b) => !savable(b.mime));
      if (bad) throw new Error(`This player sends ${bad.mime.split(";")[0]}; only MP4 streams can be saved from the player.`);
    }
    const audio = !webm && buffers.some((b) => /^audio\//i.test(b.mime)) && buffers.some((b) => !/^audio\//i.test(b.mime));
    const d = await durationKnown;
    const subs = subtitles();
    const video = webm ? "video/webm" : (buffers.find((b) => !/^audio\//i.test(b.mime))?.mime ?? "");
    const tracks = [...(audio ? [{ id: "a", segments: 0 }] : []), ...subs.map((s, i) => ({ id: `s${i}`, segments: 1, lang: s.lang, name: s.label, format: s.format }))];
    const key = d === Infinity ? `${video}|live` : `${video}|${Math.round(d)}`;
    const b = (await ctx.send("ingest.begin", { token, capture: true, segments: 0, hasInit: false, key, duration: d === Infinity ? 0 : d, tracks, ...(webm ? { webm: true } : {}) })) as Begun | undefined;
    if (!b?.ok || !b.ingestId) throw new Error(b?.error ?? "engine unavailable");
    for (const [t, have] of Object.entries(b.received ?? {})) if (t in index) index[t] = Math.max(index[t]!, ...have.map((i) => i + 1));
    if (b.covered?.length) saved = b.covered;
    void sendSubtitles(b.ingestId, subs, b.tracks ?? {}, b.received ?? {});
    return b.ingestId;
  };

  /** Best effort: a subtitle that can't be fetched never stops the video. */
  const sendSubtitles = async (id: string, subs: PageSubtitle[], ids: Record<string, string>, have: Record<string, number[]>) => {
    for (const [i, s] of subs.entries()) {
      const tid = ids[`s${i}`];
      if (!tid || have[tid]?.length) continue;
      try {
        const r = await fetch(s.url, { credentials: s.url.startsWith(location.origin) ? "include" : "omit" });
        if (!r.ok) { console.warn(`[CAPTURE] subtitle ${s.label}: HTTP ${r.status}`); continue; }
        const data = await r.arrayBuffer();
        queue = queue.then(() => upload(id, tid, 0, data)).catch((e: Error) => console.warn(`[CAPTURE] subtitle ${s.label}: ${e.message}`));
      } catch (e) { console.warn(`[CAPTURE] subtitle ${s.label}: ${(e as Error).message}`); }
    }
  };

  const upload = async (id: string, track: string, i: number, data: ArrayBuffer) => {
    for (let attempt = 0; ; attempt++) {
      const r = (await ctx.send("ingest.segment", { token, ingestId: id, index: i, dataB64: toBase64(data), ...(track === "v" ? {} : { track }) })) as { ok?: boolean; error?: string } | undefined;
      if (r?.ok) return;
      if (attempt >= 2) throw new Error(`The engine didn't take a chunk: ${r?.error ?? "no answer"}`);
      await new Promise((ok) => setTimeout(ok, 500 * (attempt + 1)));
    }
  };

  /**
   * The player attached a new MediaSource. Players do this to recover from a playback error or a stall
   * (2026-12-16: tsukuyomi.tv's player, 10% into an episode), not only for another video: the save goes on in the
   * same ingest (the engine orders the chunks by time and takes the new init segment like a quality change), and
   * any part the player skipped is gone back to like any other gap. A different video (other length), or a
   * player that keeps starting over, still pauses the save.
   */
  let restarts = 0;
  const restarted = () => {
    if (++restarts > MAX_RESTARTS) {
      fail("The player keeps starting over. Saved so far is kept; open the page again to continue the save.", true);
      return;
    }
    console.warn(`[CAPTURE] the player started over (${restarts}); the save goes on`);
    taken.clear(); // the new MediaSource has new buffers
    v = null; // and maybe a new <video>
    grewAt = Date.now();
  };
  const on = (m: CaptureOut) => {
    if (over) return;
    if (m.type === "restart") { restarted(); return; }
    if (m.type === "mse") { buffers = m.buffers; return; }
    if (m.type === "lists") return; // answers for the in-page downloader (content/ingest)
    const track = trackFor(m.mime, taken, m.sb);
    if (!track) return;
    if (tso === null && track === "v" && hasFragment(m.data)) tso = m.tso ?? 0;
    if (!ingestId) { ingestId = begin(); ingestId.catch((e: Error) => fail(e.message)); }
    const id = ingestId;
    chunks++;
    grewAt = Date.now(); // the player got more of the video, even if it doesn't play yet
    queued += m.data.byteLength;
    const data = m.data;
    // numbered once begin() is answered: a resumed capture numbers on from what the engine has
    queue = queue.then(async () => { const ingest = await id; const i = index[track]!++; await upload(ingest, track, i, data); queued -= data.byteLength; })
      .catch((e: Error) => fail(e.message, true));
  };

  const finish = async () => {
    over = true;
    restore();
    try {
      await queue;
      const id = await ingestId!;
      const r = (await ctx.send("ingest.end", { token, ingestId: id, ok: true })) as { jobId: string; mediaId: string } | null;
      if (!r) throw new Error("The engine refused the saved video.");
      await ctx.send("ingest.done", { token, ok: true, ...r });
    } catch (e) { over = false; fail((e as Error).message, true); }
  };

  let busy = false;
  const tick = async () => {
    if (over || busy) return;
    busy = true;
    try {
      v ??= mainVideo(document);
      if (!v) { if (Date.now() - startedAt > 30_000) fail("No video player was found in this frame."); return; }
      if (!before) {
        before = { muted: v.muted, volume: v.volume };
        v.muted = true; // the player then may autoplay; above 4× the browser silences it anyway
      }
      if (!v.muted) v.muted = true; // players restore their own mute setting: keep it silent while capturing
      const d = v.duration;
      if ((Number.isNaN(d) || d <= 0) && d !== Infinity) {
        if (v.paused) void v.play().catch(() => undefined);
        return;
      }
      if (known !== null && (d === Infinity) !== (known === Infinity) || (known !== null && Number.isFinite(d) && Math.abs(d - known) > 2)) {
        fail("The player started another video. Saved so far is kept; open the first video's page again to continue.", true);
        return;
      }
      known ??= d;
      duration(d);
      if (saved && tso !== null) { covered = addRanges(covered, saved.map(([s, e]) => [s + tso!, e + tso!] as [number, number])); saved = null; }
      const had = seconds(covered);
      covered = addRanges(covered, ranges(v.buffered));
      if (seconds(covered) > had + 0.5) grewAt = Date.now();
      if (!chunks && seconds(covered) > 30) { fail("This player hands the video over in a way that can't be captured (from a worker)."); return; }
      if (d === Infinity) {
        const sec = Math.round(seconds(covered));
        if (sec !== lastPct) { lastPct = sec; void ctx.send("ingest.progress", { token, done: sec, total: 0, capture: true }); }
        if (v.ended && chunks > 0) { await finish(); return; }
        if (Date.now() - grewAt > STALL_MS) {
          if (chunks > 0) await finish();
          else fail("The live stream stopped sending data.");
          return;
        }
        if (v.playbackRate !== 1) v.playbackRate = 1;
        if (v.paused) void v.play().catch(() => undefined);
        return;
      }
      const pct = Math.floor((100 * Math.min(seconds(covered), d)) / d);
      if (pct !== lastPct) { lastPct = pct; void ctx.send("ingest.progress", { token, done: Math.min(Math.round(seconds(covered)), Math.floor(d)), total: Math.ceil(d), capture: true }); }
      const step = nextStep({ covered, buffered: ranges(v.buffered), t: v.currentTime, duration: d });
      if (step.done) { await finish(); return; }
      if (queued > HIGH || (held && queued > LOW)) { held = true; v.pause(); grewAt = Date.now(); return; }
      held = false;
      if (Date.now() - grewAt > STALL_MS) {
        fail(`The player got nothing new for 3 minutes (at ${clock(firstGap(covered, d) ?? 0)}): the site is sending the video very slowly or stopped. Saved so far is kept; play the video again to continue.`, true);
        return;
      }
      if (step.seek !== undefined && !v.seeking && Math.abs(v.currentTime - step.seek) > 0.25) v.currentTime = step.seek;
      if (v.playbackRate !== step.rate) v.playbackRate = step.rate;
      if (v.paused || v.ended) void v.play().catch(() => undefined);
    } finally { busy = false; }
  };
  // Timers are throttled in background tabs; media events keep coming.
  const timer = setInterval(() => void tick(), 250);
  let last = 0;
  const onMedia = () => { const now = Date.now(); if (now - last > 100) { last = now; void tick(); } };
  for (const e of ["progress", "timeupdate", "seeked", "ended"]) document.addEventListener(e, onMedia, true);

  return { on };
}

/** EME/DRM fallback: records the decoded <video> via captureStream() + MediaRecorder into WebM chunks. */
function startDrmCapture(token: string, ctx: ContentContext): void {
  let over = false;
  let mr: MediaRecorder | null = null;
  let v: HTMLVideoElement | null = null;
  let before: { muted: boolean; volume: number } | null = null;
  let queue = Promise.resolve();
  let idx = 0;
  let bytes = 0;
  let ingestId: string | null = null;
  const startedAt = Date.now();
  const cleanup = () => {
    clearInterval(timer);
    try { if (mr && mr.state !== "inactive") mr.stop(); } catch { /* ignore */ }
    if (v && before) { try { v.pause(); v.muted = before.muted; v.volume = before.volume; } catch { /* ignore */ } }
  };
  const fail = (error: string) => {
    if (over) return;
    over = true;
    cleanup();
    void ctx.send("ingest.done", { token, ok: false, error });
  };
  const finish = () => {
    if (over) return;
    over = true;
    cleanup();
    void queue.then(async () => {
      if (!ingestId || bytes === 0) throw new Error("This DRM stream is hardware-protected and can't be captured.");
      const r = (await ctx.send("ingest.end", { token, ingestId, ok: true })) as { jobId: string; mediaId: string } | null;
      if (!r) throw new Error("The engine refused the saved video.");
      await ctx.send("ingest.done", { token, ok: true, ...r });
    }).catch((e: Error) => void ctx.send("ingest.done", { token, ok: false, error: e.message }));
  };
  const timer = setInterval(() => {
    if (over) return;
    v ??= mainVideo(document);
    if (!v) { if (Date.now() - startedAt > 30_000) fail("No video player was found in this frame."); return; }
    if (!before) { before = { muted: v.muted, volume: v.volume }; v.muted = true; }
    if (!mr) {
      const cs = (v as HTMLVideoElement & { captureStream?: () => MediaStream }).captureStream;
      if (typeof cs !== "function") { fail("Browser does not support captureStream() for DRM capture."); return; }
      try {
        const stream = cs.call(v);
        const mime = ["video/webm;codecs=vp8,opus", "video/webm"].find((m) => MediaRecorder.isTypeSupported(m)) ?? "video/webm";
        mr = new MediaRecorder(stream, { mimeType: mime });
        mr.ondataavailable = (ev) => {
          if (!ev.data || ev.data.size === 0) return;
          bytes += ev.data.size;
          const blob = ev.data;
          queue = queue.then(async () => {
            if (!ingestId) {
              const d = Number.isFinite(v!.duration) ? v!.duration : 0;
              const b = (await ctx.send("ingest.begin", { token, capture: true, webm: true, segments: 0, hasInit: false, key: `drm|${Math.round(d)}`, duration: d, tracks: [] })) as Begun | undefined;
              if (!b?.ok || !b.ingestId) throw new Error(b?.error ?? "engine unavailable");
              ingestId = b.ingestId;
            }
            const buf = await blob.arrayBuffer();
            const r = (await ctx.send("ingest.segment", { token, ingestId, index: idx++, track: "v", dataB64: toBase64(buf) })) as { ok: boolean; error?: string };
            if (!r?.ok) throw new Error(r?.error ?? "segment upload failed");
          }).catch((e: Error) => fail(e.message));
        };
        mr.onstop = () => { if (!over) finish(); };
        mr.start(1000);
      } catch {
        fail("This DRM stream is hardware-protected and can't be captured.");
        return;
      }
    }
    if (v.paused) void v.play().catch(() => undefined);
    const d = v.duration;
    if (Number.isFinite(d) && d > 0) {
      void ctx.send("ingest.progress", { token, done: Math.round(v.currentTime), total: Math.ceil(d), capture: true });
      if (v.ended || v.currentTime >= d - 0.3) finish();
    } else if (v.ended) finish();
    if (bytes === 0 && Date.now() - startedAt > 15_000) fail("This DRM stream is hardware-protected and can't be captured.");
  }, 500);
}
