import { buildLocalM3u8, classifyPlaylist, isMaster, isSupportedKey, ivFor, parseMaster, parseMediaPlaylist, type HlsSegment, type MediaPlaylist, type Rendition } from "./hls.js";

/** Local playlist + base64 keys when a track uses SAMPLE-AES (decrypted offline by ffmpeg). */
export interface SampleAesInfo { playlist: string; keys: Record<string, string> }

/** A playlist kept apart from the video: "a" = the audio, "s0".."s11" = subtitle tracks. */
export interface IngestTrack { id: string; segments: number; hasInit: boolean; lang?: string; name?: string; format?: string; sampleAes?: SampleAesInfo }

/** A whole subtitle file the page lists (not an HLS playlist): saved beside the video as it is. */
export interface SubtitleFile { url: string; lang?: string; name?: string; format: "vtt" | "srt" | "ass" }

export interface IngestDeps {
  fetchText(url: string): Promise<string>;
  fetchBytes(url: string, range?: { offset: number; length: number }): Promise<ArrayBuffer>;
  /** Starts (or, for the same page and stream, resumes) the engine-side download; `received` lists the segments
   *  the engine already has per track, which are skipped. */
  begin(info: { segments: number; hasInit: boolean; tracks?: IngestTrack[]; sampleAes?: SampleAesInfo }): Promise<string | { ingestId: string; received?: Record<string, number[]>; tracks?: Record<string, string> }>;
  /** track: "v" (video, the default), "a" or "sN" */
  put(ingestId: string, index: number, data: ArrayBuffer, track?: string): Promise<void>;
  end(ingestId: string, ok: boolean): Promise<{ jobId: string; mediaId: string } | null>;
  /** Called once the engine-side download exists: after this, a failure leaves a partial download to resume. */
  started?(ingestId: string, done: number, total: number): void;
  progress?(done: number, total: number): void;
  decrypt?(data: ArrayBuffer, key: ArrayBuffer, iv: Uint8Array): Promise<ArrayBuffer>;
  /** The page's subtitle files, fetched besides the stream (best effort, like its subtitle playlists). */
  files?: SubtitleFile[];
}

const webDecrypt = async (data: ArrayBuffer, key: ArrayBuffer, iv: Uint8Array): Promise<ArrayBuffer> => {
  const k = await crypto.subtle.importKey("raw", key, { name: "AES-CBC" }, false, ["decrypt"]);
  return crypto.subtle.decrypt({ name: "AES-CBC", iv: iv as BufferSource }, k, data);
};

async function retry<T>(fn: () => Promise<T>, tries = 3): Promise<T> {
  let last: unknown;
  for (let i = 0; i < tries; i++) {
    try { return await fn(); } catch (e) { last = e; await new Promise((r) => setTimeout(r, 400 * (i + 1))); }
  }
  throw last;
}

/**
 * Of the HLS playlists a page loaded (best first), the one to save: the first master playlist (it lists video,
 * audio and subtitles), else the first media playlist that isn't subtitles. Null when none can be read.
 */
export async function pickStream(urls: string[], fetchText: (url: string) => Promise<string>): Promise<{ url: string; kind: "master" | "media" } | null> {
  const kinds = await Promise.all(urls.slice(0, 8).map(async (u) => {
    const t = await fetchText(u).catch(() => "");
    return classifyPlaylist(t, u);
  }));
  const at = (k: string) => kinds.indexOf(k as never);
  const i = at("master") >= 0 ? at("master") : at("media");
  return i >= 0 ? { url: urls[i]!, kind: kinds[i] as "master" | "media" } : null;
}

/**
 * A playlist with neither an end tag nor PLAYLIST-TYPE:VOD may still be a finished video (some hosts leave both
 * out). A live one grows: fetch it again after one target duration (1–10 s), and only call it live if new
 * segments appeared or the media sequence moved on. The error says what the playlist held, for diagnosis.
 */
export async function finishedPlaylist(d: Pick<IngestDeps, "fetchText">, url: string, text: string, wait = (ms: number) => new Promise((r) => setTimeout(r, ms))): Promise<MediaPlaylist> {
  const pl = parseMediaPlaylist(text, url);
  if (!pl.live) return pl;
  const target = Number(/#EXT-X-TARGETDURATION:\s*(\d+(?:\.\d+)?)/.exec(text)?.[1] ?? 4);
  await wait(Math.min(10, Math.max(1, target)) * 1000);
  const again = parseMediaPlaylist(await retry(() => d.fetchText(url)), url);
  const seq = (p: MediaPlaylist) => p.segments[0]?.seq ?? -1;
  if (again.segments.length === pl.segments.length && seq(again) === seq(pl)) return { ...again, live: false };
  const type = /#EXT-X-PLAYLIST-TYPE:\s*(\w+)/.exec(text)?.[1] ?? "none";
  console.error(`[CF DIAG] live playlist ${url.split(/[?#]/)[0]!.split("/").slice(-2).join("/")} | segments ${pl.segments.length}→${again.segments.length} | first seq ${seq(pl)}→${seq(again)} | type=${type} | no ENDLIST`);
  throw new Error(`live streams can't be saved (playlist grew from ${pl.segments.length} to ${again.segments.length} segments, first ${seq(pl)}→${seq(again)}; type=${type}, no end tag)`);
}

async function mediaPlaylist(d: IngestDeps, url: string): Promise<MediaPlaylist> {
  const pl = await finishedPlaylist(d, url, await retry(() => d.fetchText(url)));
  if (!pl.segments.length) throw new Error("empty playlist");
  if (pl.segments.some((s) => !isSupportedKey(s.key))) throw new Error("DRM streams can't be saved");
  return pl;
}

function bytesToB64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function prepareSampleAes(pl: MediaPlaylist, keyFor: (uri: string) => Promise<ArrayBuffer>): Promise<SampleAesInfo | undefined> {
  const uris = [...new Set(pl.segments.filter((s) => s.key?.method === "SAMPLE-AES" && s.key.uri).map((s) => s.key!.uri!))];
  if (!uris.length) return undefined;
  const keyFiles = new Map<string, string>();
  const keys: Record<string, string> = {};
  for (const [i, uri] of uris.entries()) {
    const name = `k${i}.bin`;
    keyFiles.set(uri, name);
    keys[name] = bytesToB64(await keyFor(uri));
  }
  return { playlist: buildLocalM3u8(pl, keyFiles), keys };
}

/**
 * Fetch every segment of an HLS stream from inside the page's frame and hand it to the engine (A6.5 strategy 3):
 * the video playlist, the separate audio playlist when the site has one (else the file would be silent) and,
 * best effort, its subtitle playlists (a subtitle that fails never fails the video).
 */
export async function runIngest(url: string, d: IngestDeps, concurrency = 4): Promise<{ jobId: string; mediaId: string }> {
  let text = await retry(() => d.fetchText(url));
  let videoUrl = url;
  let audio: Rendition | undefined;
  let extraAudios: Rendition[] = [];
  let subs: Rendition[] = [];
  if (isMaster(text)) {
    const m = parseMaster(text, url);
    if (!m) throw new Error("no playable variant in the master playlist");
    videoUrl = m.video; audio = m.audio; extraAudios = (m.audios ?? []).slice(1); subs = m.subtitles;
    text = await retry(() => d.fetchText(videoUrl));
  }
  const pl = await finishedPlaylist(d, videoUrl, text);
  if (!pl.segments.length) throw new Error("empty playlist");
  if (pl.segments.some((s) => !isSupportedKey(s.key))) throw new Error("DRM streams can't be saved");
  const parts: { id: string; pl: MediaPlaylist; optional: boolean; info?: Rendition; sampleAes?: SampleAesInfo }[] = [{ id: "v", pl, optional: false }];
  if (audio) parts.push({ id: "a", pl: await mediaPlaylist(d, audio.url), optional: false, info: audio });
  for (const [i, ea] of extraAudios.entries()) {
    const apl = await mediaPlaylist(d, ea.url).catch(() => null);
    if (apl) parts.push({ id: `a${i + 1}`, pl: apl, optional: true, info: ea });
  }
  for (const [i, s] of subs.entries()) {
    const spl = await mediaPlaylist(d, s.url).catch(() => null);
    if (spl) parts.push({ id: `s${i}`, pl: spl, optional: true, info: s });
  }
  const files = (d.files ?? []).slice(0, Math.max(0, 40 - subs.length)).map((f, i) => ({ ...f, id: `s${subs.length + i}` }));
  const keys = new Map<string, Promise<ArrayBuffer>>();
  const keyFor = (uri: string) => { let k = keys.get(uri); if (!k) { k = retry(() => d.fetchBytes(uri)); keys.set(uri, k); } return k; };
  const vSampleAes = await prepareSampleAes(pl, keyFor);
  for (const p of parts.slice(1)) {
    if (p.id.startsWith("a")) p.sampleAes = await prepareSampleAes(p.pl, keyFor);
  }
  const tracks: IngestTrack[] = [
    ...parts.slice(1).map((p) => ({ id: p.id, segments: p.pl.segments.length, hasInit: !!p.pl.init, ...(p.info?.lang ? { lang: p.info.lang } : {}), ...(p.info?.name ? { name: p.info.name } : {}), ...(p.sampleAes ? { sampleAes: p.sampleAes } : {}) })),
    ...files.map((f) => ({ id: f.id, segments: 1, hasInit: false, format: f.format, ...(f.lang ? { lang: f.lang } : {}), ...(f.name ? { name: f.name } : {}) })),
  ];
  const decrypt = d.decrypt ?? webDecrypt;
  const begun = await d.begin({ segments: pl.segments.length, hasInit: !!pl.init, ...(tracks.length ? { tracks } : {}), ...(vSampleAes ? { sampleAes: vSampleAes } : {}) });
  const id = typeof begun === "string" ? begun : begun.ingestId;
  const have = typeof begun === "string" ? {} : begun.received ?? {};
  // After a resume the engine may file a track under another id (the site's subtitle list changed since): upload
  // under the engine's id; a track it has no room for is left out.
  const ids = typeof begun === "string" ? undefined : begun.tracks;
  if (ids) {
    for (const p of parts.slice(1)) if (ids[p.id]) p.id = ids[p.id]!;
    for (let i = parts.length - 1; i > 0; i--) if (!Object.values(ids).includes(parts[i]!.id)) parts.splice(i, 1);
    for (const f of files) f.id = ids[f.id] ?? ""; // "": a language you neither study nor read, not fetched
  }
  // No try/finally abort: whatever reached the engine stays there, so closing the tab or losing the network only
  // pauses the download — begin() on the same page later continues from here.
  const all: { track: string; i: number; s?: HlsSegment; init?: MediaPlaylist["init"]; file?: string; optional: boolean }[] = [];
  for (const p of parts) {
    if (p.pl.init) all.push({ track: p.id, i: -1, init: p.pl.init, optional: p.optional });
    p.pl.segments.forEach((s, i) => all.push({ track: p.id, i, s, optional: p.optional }));
  }
  for (const f of files) if (f.id) all.push({ track: f.id, i: 0, file: f.url, optional: true });
  const skip = new Set(Object.entries(have).flatMap(([t, idx]) => idx.map((i) => `${t}:${i}`)));
  const work = all.filter((w) => !skip.has(`${w.track}:${w.i}`));
  const failed = new Set<string>();
  let next = 0;
  let done = all.length - work.length;
  d.started?.(id, done, all.length);
  const one = async (w: (typeof work)[number]) => {
    if (failed.has(w.track)) return;
    try {
      let data: ArrayBuffer;
      if (w.init) { const init = w.init; data = await retry(() => d.fetchBytes(init.url, init.range)); }
      else if (w.file) { const u = w.file; data = await retry(() => d.fetchBytes(u)); }
      else {
        const s = w.s!;
        data = await retry(() => d.fetchBytes(s.url, s.range));
        if (s.key?.method === "AES-128" && s.key.uri) data = await decrypt(data, await keyFor(s.key.uri), ivFor(s.seq, s.key.iv));
      }
      await retry(() => (w.track === "v" ? d.put(id, w.i, data) : d.put(id, w.i, data, w.track)));
    } catch (e) {
      if (!w.optional) throw e;
      failed.add(w.track); // the engine leaves an incomplete subtitle track out
    }
    d.progress?.(++done, all.length);
  };
  await Promise.all(Array.from({ length: Math.min(concurrency, work.length) }, async () => {
    while (next < work.length) { const w = work[next++]!; await one(w); }
  }));
  const r = await d.end(id, true);
  if (!r) throw new Error("engine refused the download");
  return r;
}
