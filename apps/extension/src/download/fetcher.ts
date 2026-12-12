import { isMaster, ivFor, parseMediaPlaylist, pickVariant, type HlsSegment } from "./hls.js";

export interface IngestDeps {
  fetchText(url: string): Promise<string>;
  fetchBytes(url: string, range?: { offset: number; length: number }): Promise<ArrayBuffer>;
  begin(info: { segments: number; hasInit: boolean }): Promise<string>;
  put(ingestId: string, index: number, data: ArrayBuffer): Promise<void>;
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

/** Fetch every segment of an HLS stream from inside the page's frame and hand it to the engine (A6.5 strategy 3). */
export async function runIngest(url: string, d: IngestDeps, concurrency = 4): Promise<{ jobId: string; mediaId: string }> {
  let playlistUrl = url;
  let text = await retry(() => d.fetchText(url));
  if (isMaster(text)) {
    const v = pickVariant(text, url);
    if (!v) throw new Error("no playable variant in the master playlist");
    playlistUrl = v;
    text = await retry(() => d.fetchText(v));
  }
  const pl = parseMediaPlaylist(text, playlistUrl);
  if (pl.live) throw new Error("live streams can't be saved");
  if (!pl.segments.length) throw new Error("empty playlist");
  if (pl.segments.some((s) => s.key && s.key.method !== "AES-128")) throw new Error("SAMPLE-AES/DRM streams can't be saved");
  const keys = new Map<string, Promise<ArrayBuffer>>();
  const keyFor = (uri: string) => { let k = keys.get(uri); if (!k) { k = retry(() => d.fetchBytes(uri)); keys.set(uri, k); } return k; };
  const decrypt = d.decrypt ?? webDecrypt;
  const id = await d.begin({ segments: pl.segments.length, hasInit: !!pl.init });
  try {
    if (pl.init) { const init = pl.init; await d.put(id, -1, await retry(() => d.fetchBytes(init.url, init.range))); }
    let next = 0;
    let done = 0;
    const one = async (i: number, s: HlsSegment) => {
      let data = await retry(() => d.fetchBytes(s.url, s.range));
      if (s.key?.uri) data = await decrypt(data, await keyFor(s.key.uri), ivFor(s.seq, s.key.iv));
      await retry(() => d.put(id, i, data));
      d.progress?.(++done, pl.segments.length);
    };
    await Promise.all(Array.from({ length: Math.min(concurrency, pl.segments.length) }, async () => {
      while (next < pl.segments.length) { const i = next++; await one(i, pl.segments[i]!); }
    }));
    const r = await d.end(id, true);
    if (!r) throw new Error("engine refused the download");
    return r;
  } catch (e) {
    await d.end(id, false).catch(() => null);
    throw e;
  }
}
