/** 6J strategy 3: minimal HLS playlist parsing for in-frame segment fetching. */

export interface HlsKey { method: "NONE" | "AES-128" | "SAMPLE-AES" | string; uri?: string; iv?: string }
export interface HlsSegment { url: string; seq: number; key?: HlsKey; range?: { offset: number; length: number } }
export interface MediaPlaylist { init?: { url: string; range?: { offset: number; length: number } }; segments: HlsSegment[]; live: boolean }

const attrs = (s: string): Record<string, string> => {
  const out: Record<string, string> = {};
  for (const m of s.matchAll(/([A-Z0-9-]+)=("([^"]*)"|[^,]*)/g)) out[m[1]!] = m[3] ?? m[2]!;
  return out;
};
const abs = (u: string, base: string) => new URL(u, base).href;

export const isMaster = (text: string): boolean => /#EXT-X-STREAM-INF/.test(text);

/**
 * What a playlist is: a player loads the master first, then the video/audio/subtitle playlists it lists, so the
 * most recent .m3u8 request is often a subtitle or audio playlist. Only the content tells them apart.
 */
export function classifyPlaylist(text: string, base: string): "master" | "media" | "subtitles" | null {
  if (!text.trimStart().startsWith("#EXTM3U")) return null;
  if (isMaster(text)) return "master";
  const first = parseMediaPlaylist(text, base).segments[0]?.url.split(/[?#]/)[0]!.toLowerCase();
  if (!first) return null;
  return /\.(vtt|webvtt|srt|ttml|dfxp)$/.test(first) ? "subtitles" : "media";
}

/** A separate audio or subtitle playlist (#EXT-X-MEDIA) that goes with the chosen variant. */
export interface Rendition { url: string; lang?: string; name?: string }
export interface MasterChoice { video: string; audio?: Rendition; subtitles: Rendition[] }

/** Highest-bandwidth variant (≤ maxHeight when RESOLUTION is given). */
export function pickVariant(master: string, base: string, maxHeight = 1080): string | null {
  return bestVariant(master, base, maxHeight)?.url ?? null;
}

/**
 * Everything to fetch for one video: the best variant, plus the audio and subtitle playlists the site keeps
 * apart from it (common with modern players: video-only variants + an AUDIO group, WebVTT SUBTITLES groups).
 * A rendition without URI is muxed into the variant itself, so there's nothing separate to fetch.
 */
export function parseMaster(master: string, base: string, maxHeight = 1080): MasterChoice | null {
  const v = bestVariant(master, base, maxHeight);
  if (!v) return null;
  const media = master.split(/\r?\n/).filter((l) => l.startsWith("#EXT-X-MEDIA:")).map((l) => attrs(l.slice(13)));
  const rend = (a: Record<string, string>): Rendition => ({ url: abs(a.URI!, base), ...(a.LANGUAGE ? { lang: a.LANGUAGE } : {}), ...(a.NAME ? { name: a.NAME } : {}) });
  const group = (type: string, id?: string) => (id ? media.filter((a) => a.TYPE === type && a["GROUP-ID"] === id) : []);
  const audios = group("AUDIO", v.audio);
  const audio = audios.find((a) => a.DEFAULT === "YES") ?? audios[0];
  return {
    video: v.url,
    ...(audio?.URI ? { audio: rend(audio) } : {}),
    subtitles: group("SUBTITLES", v.subtitles).filter((a) => a.URI).slice(0, 12).map(rend),
  };
}

function bestVariant(master: string, base: string, maxHeight: number): { url: string; bw: number; audio?: string; subtitles?: string } | null {
  const lines = master.split(/\r?\n/);
  let best: { url: string; bw: number; audio?: string; subtitles?: string } | null = null;
  for (let i = 0; i < lines.length; i++) {
    const l = lines[i]!;
    if (!l.startsWith("#EXT-X-STREAM-INF:")) continue;
    const a = attrs(l.slice(18));
    const uri = lines.slice(i + 1).find((x) => x.trim() && !x.startsWith("#"));
    if (!uri) continue;
    const h = Number(a.RESOLUTION?.split("x")[1] ?? 0);
    if (h && h > maxHeight) continue;
    const bw = Number(a.BANDWIDTH ?? 0);
    if (!best || bw > best.bw) best = { url: abs(uri.trim(), base), bw, ...(a.AUDIO ? { audio: a.AUDIO } : {}), ...(a.SUBTITLES ? { subtitles: a.SUBTITLES } : {}) };
  }
  return best;
}

function range(v: string | undefined, prevEnd: number): { offset: number; length: number } | undefined {
  if (!v) return undefined;
  const [len, off] = v.split("@");
  return { length: Number(len), offset: off !== undefined ? Number(off) : prevEnd };
}

export function parseMediaPlaylist(text: string, base: string): MediaPlaylist {
  // Finished: an end tag, or declared VOD (some hosts send VOD playlists without the end tag).
  const out: MediaPlaylist = { segments: [], live: !/#EXT-X-ENDLIST|#EXT-X-PLAYLIST-TYPE:\s*VOD/.test(text) };
  let seq = 0;
  let key: HlsKey | undefined;
  let pendingRange: string | undefined;
  let prevEnd = 0;
  for (const raw of text.split(/\r?\n/)) {
    const l = raw.trim();
    if (!l) continue;
    if (l.startsWith("#EXT-X-MEDIA-SEQUENCE:")) seq = Number(l.slice(22));
    else if (l.startsWith("#EXT-X-KEY:")) {
      const a = attrs(l.slice(11));
      key = a.METHOD === "NONE" ? undefined : { method: a.METHOD ?? "NONE", ...(a.URI ? { uri: abs(a.URI, base) } : {}), ...(a.IV ? { iv: a.IV } : {}) };
    } else if (l.startsWith("#EXT-X-MAP:")) {
      const a = attrs(l.slice(11));
      const r = range(a.BYTERANGE, 0);
      out.init = { url: abs(a.URI ?? "", base), ...(r ? { range: r } : {}) };
    } else if (l.startsWith("#EXT-X-BYTERANGE:")) pendingRange = l.slice(17);
    else if (!l.startsWith("#")) {
      const r = range(pendingRange, prevEnd);
      if (r) prevEnd = r.offset + r.length;
      out.segments.push({ url: abs(l, base), seq: seq++, ...(key ? { key } : {}), ...(r ? { range: r } : {}) });
      pendingRange = undefined;
    }
  }
  return out;
}

/** AES-128 IV: explicit IV attribute, else the media sequence number as a 128-bit big-endian integer. */
export function ivFor(seq: number, ivHex?: string): Uint8Array {
  const iv = new Uint8Array(16);
  if (ivHex) {
    const h = ivHex.replace(/^0x/i, "").padStart(32, "0");
    for (let i = 0; i < 16; i++) iv[i] = parseInt(h.slice(i * 2, i * 2 + 2), 16);
    return iv;
  }
  let n = seq;
  for (let i = 15; i >= 0 && n > 0; i--) { iv[i] = n & 0xff; n = Math.floor(n / 256); }
  return iv;
}
