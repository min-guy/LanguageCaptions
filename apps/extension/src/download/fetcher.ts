import { isMaster, ivFor, parseMaster, parseMediaPlaylist, type HlsSegment, type MediaPlaylist, type Rendition } from "./hls.js";

/** A playlist kept apart from the video: "a" = the audio, "s0".."s11" = subtitle tracks. */
export interface IngestTrack { id: string; segments: number; hasInit: boolean; lang?: string; name?: string }

export interface IngestDeps {
  fetchText(url: string): Promise<string>;
  fetchBytes(url: string, range?: { offset: number; length: number }): Promise<ArrayBuffer>;
  begin(info: { segments: number; hasInit: boolean; tracks?: IngestTrack[] }): Promise<string>;
  /** track: "v" (video, the default), "a" or "sN" */
  put(ingestId: string, index: number, data: ArrayBuffer, track?: string): Promise<void>;
  end(ingestId: string, ok: boolean): Promise<{ jobId: string; mediaId: string } | null>;
  progress?(done: number, total: number): void;
  decrypt?(data: ArrayBuffer, key: ArrayBuffer, iv: Uint8Array): Promise<ArrayBuffer>;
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

async function mediaPlaylist(d: IngestDeps, url: string): Promise<MediaPlaylist> {
  const pl = parseMediaPlaylist(await retry(() => d.fetchText(url)), url);
  if (pl.live) throw new Error("live streams can't be saved");
  if (!pl.segments.length) throw new Error("empty playlist");
  if (pl.segments.some((s) => s.key && s.key.method !== "AES-128")) throw new Error("SAMPLE-AES/DRM streams can't be saved");
  return pl;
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
  let subs: Rendition[] = [];
  if (isMaster(text)) {
    const m = parseMaster(text, url);
    if (!m) throw new Error("no playable variant in the master playlist");
    videoUrl = m.video; audio = m.audio; subs = m.subtitles;
    text = await retry(() => d.fetchText(videoUrl));
  }
  const pl = parseMediaPlaylist(text, videoUrl);
  if (pl.live) throw new Error("live streams can't be saved");
  if (!pl.segments.length) throw new Error("empty playlist");
  if (pl.segments.some((s) => s.key && s.key.method !== "AES-128")) throw new Error("SAMPLE-AES/DRM streams can't be saved");
  const parts: { id: string; pl: MediaPlaylist; optional: boolean; info?: Rendition }[] = [{ id: "v", pl, optional: false }];
  if (audio) parts.push({ id: "a", pl: await mediaPlaylist(d, audio.url), optional: false, info: audio });
  for (const [i, s] of subs.entries()) {
    const spl = await mediaPlaylist(d, s.url).catch(() => null);
    if (spl) parts.push({ id: `s${i}`, pl: spl, optional: true, info: s });
  }
  const tracks: IngestTrack[] = parts.slice(1).map((p) => ({ id: p.id, segments: p.pl.segments.length, hasInit: !!p.pl.init, ...(p.info?.lang ? { lang: p.info.lang } : {}), ...(p.info?.name ? { name: p.info.name } : {}) }));
  const keys = new Map<string, Promise<ArrayBuffer>>();
  const keyFor = (uri: string) => { let k = keys.get(uri); if (!k) { k = retry(() => d.fetchBytes(uri)); keys.set(uri, k); } return k; };
  const decrypt = d.decrypt ?? webDecrypt;
  const id = await d.begin({ segments: pl.segments.length, hasInit: !!pl.init, ...(tracks.length ? { tracks } : {}) });
  try {
    const work: { track: string; i: number; s?: HlsSegment; init?: MediaPlaylist["init"]; optional: boolean }[] = [];
    for (const p of parts) {
      if (p.pl.init) work.push({ track: p.id, i: -1, init: p.pl.init, optional: p.optional });
      p.pl.segments.forEach((s, i) => work.push({ track: p.id, i, s, optional: p.optional }));
    }
    const failed = new Set<string>();
    let next = 0;
    let done = 0;
    const one = async (w: (typeof work)[number]) => {
      if (failed.has(w.track)) return;
      try {
        let data: ArrayBuffer;
        if (w.init) { const init = w.init; data = await retry(() => d.fetchBytes(init.url, init.range)); }
        else {
          const s = w.s!;
          data = await retry(() => d.fetchBytes(s.url, s.range));
          if (s.key?.uri) data = await decrypt(data, await keyFor(s.key.uri), ivFor(s.seq, s.key.iv));
        }
        await retry(() => (w.track === "v" ? d.put(id, w.i, data) : d.put(id, w.i, data, w.track)));
      } catch (e) {
        if (!w.optional) throw e;
        failed.add(w.track); // the engine leaves an incomplete subtitle track out
      }
      d.progress?.(++done, work.length);
    };
    await Promise.all(Array.from({ length: Math.min(concurrency, work.length) }, async () => {
      while (next < work.length) { const w = work[next++]!; await one(w); }
    }));
    const r = await d.end(id, true);
    if (!r) throw new Error("engine refused the download");
    return r;
  } catch (e) {
    await d.end(id, false).catch(() => null);
    throw e;
  }
}
