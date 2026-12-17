/** 6J strategy 3: minimal HLS playlist parsing for in-frame segment fetching. */

export interface HlsKey { method: "NONE" | "AES-128" | "SAMPLE-AES" | string; uri?: string; iv?: string }
export interface HlsSegment { url: string; seq: number; duration?: number; key?: HlsKey; range?: { offset: number; length: number } }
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
export interface MasterChoice { video: string; audio?: Rendition; audios?: Rendition[]; subtitles: Rendition[] }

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
  const audios = group("AUDIO", v.audio).filter((a) => a.URI);
  const def = audios.find((a) => a.DEFAULT === "YES") ?? audios[0];
  const ordered = def ? [def, ...audios.filter((a) => a !== def)].slice(0, 6).map(rend) : [];
  return {
    video: v.url,
    ...(ordered[0] ? { audio: ordered[0] } : {}),
    ...(ordered.length > 1 ? { audios: ordered } : {}),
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
  let pendingDur: number | undefined;
  let prevEnd = 0;
  for (const raw of text.split(/\r?\n/)) {
    const l = raw.trim();
    if (!l) continue;
    if (l.startsWith("#EXT-X-MEDIA-SEQUENCE:")) seq = Number(l.slice(22));
    else if (l.startsWith("#EXTINF:")) {
      const d = parseFloat(l.slice(8).split(",")[0] ?? "");
      if (Number.isFinite(d) && d > 0) pendingDur = d;
    } else if (l.startsWith("#EXT-X-KEY:")) {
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
      out.segments.push({ url: abs(l, base), seq: seq++, ...(pendingDur !== undefined ? { duration: pendingDur } : {}), ...(key ? { key } : {}), ...(r ? { range: r } : {}) });
      pendingRange = undefined;
      pendingDur = undefined;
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

/** True when a segment key can be fetched over HTTP(S) and decrypted (AES-128 in JS, or SAMPLE-AES by ffmpeg). */
export function isSupportedKey(key: HlsKey | undefined): boolean {
  if (!key || key.method === "NONE") return true;
  if (key.method === "AES-128") return true;
  return key.method === "SAMPLE-AES" && /^https?:\/\//.test(key.uri ?? "");
}

/**
 * Local VOD playlist for ffmpeg when a track uses SAMPLE-AES: references the downloaded `init.seg`, `kN.bin` key
 * files and `000000.seg`.. segments in the same directory so ffmpeg can decrypt and remux offline.
 */
export function buildLocalM3u8(pl: MediaPlaylist, keyFiles: Map<string, string>): string {
  const maxDur = Math.ceil(Math.max(4, ...pl.segments.map((s) => s.duration ?? 0)));
  const firstSeq = pl.segments[0]?.seq ?? 0;
  const out = ["#EXTM3U", "#EXT-X-VERSION:4", `#EXT-X-TARGETDURATION:${maxDur}`, `#EXT-X-MEDIA-SEQUENCE:${firstSeq}`, "#EXT-X-PLAYLIST-TYPE:VOD"];
  if (pl.init) out.push('#EXT-X-MAP:URI="init.seg"');
  let curKey = "";
  for (const [i, s] of pl.segments.entries()) {
    let kLine = "#EXT-X-KEY:METHOD=NONE";
    if (s.key?.method === "SAMPLE-AES" && s.key.uri) {
      const kf = keyFiles.get(s.key.uri);
      if (kf) kLine = `#EXT-X-KEY:METHOD=SAMPLE-AES,URI="${kf}"${s.key.iv ? `,IV=${s.key.iv}` : ""}`;
    }
    if (kLine !== curKey && (curKey || s.key?.method === "SAMPLE-AES")) out.push(kLine);
    curKey = kLine;
    out.push(`#EXTINF:${(s.duration ?? 4).toFixed(3)},`);
    out.push(`${String(i).padStart(6, "0")}.seg`);
  }
  out.push("#EXT-X-ENDLIST", "");
  return out.join("\n");
}
