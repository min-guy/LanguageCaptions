/**
 * Final links from the page's player: some sites serve their HLS playlists scrambled and let their own player
 * unscramble them (flixcloud.cc, used by reanime.cz, 2026-12-16), so the stream's URL is no use to us. Once hls.js
 * has loaded them it holds the plain lists: every segment's address, length and AES-128 key address and IV. Those
 * are written back out as ordinary playlists here, and the in-page downloader (fetcher.ts runIngest) takes them from
 * there as if it had fetched them: pieces fetched in parallel, decrypted, handed to the engine, resumable. Nothing
 * of the site's own scrambling is undone; this only reads what the player already decoded.
 */

/** The parts of an hls.js fragment used here (hls.js 1.x). */
interface HlsFrag {
  url?: string;
  relurl?: string;
  baseurl?: string;
  sn?: number | string;
  duration?: number;
  byteRange?: number[];
  decryptdata?: { method?: string; uri?: string; iv?: Uint8Array | null; keyFormat?: string } | null;
  initSegment?: { url?: string; byteRange?: number[] } | null;
}
interface HlsDetails { fragments?: HlsFrag[]; url?: string; live?: boolean; targetduration?: number }
interface HlsLevel { bitrate?: number; height?: number; width?: number; url?: string | string[]; uri?: string; details?: HlsDetails }
interface HlsTrack { name?: string; lang?: string; url?: string; details?: HlsDetails }
export interface HlsPlayer {
  levels?: HlsLevel[];
  loadLevel?: number;
  audioTracks?: HlsTrack[];
  audioTrack?: number;
}

/** What the isolated side gets: a master playlist and the media playlists it names, by URL. */
export interface PlayerLists { master: string; playlists: Record<string, string> }

export const LISTS_URL = "https://player.lla.invalid/master.m3u8";
const MAX_LIST = 4 * 1024 * 1024;

const q = (s: string) => s.replace(/["\r\n]/g, "");
const hex = (iv: Uint8Array) => "0x" + Array.from(iv, (b) => b.toString(16).padStart(2, "0")).join("");
const urlOf = (x: { url?: string | string[]; uri?: string } | undefined, fallback: string) => {
  const u = Array.isArray(x?.url) ? x!.url[0] : x?.url ?? x?.uri;
  return typeof u === "string" && /^https?:\/\//.test(u) ? u : fallback;
};
const fragUrl = (f: HlsFrag) => f.url ?? (f.relurl && f.baseurl ? new URL(f.relurl, f.baseurl).href : undefined);

/** One hls.js media playlist written out (VOD, absolute URLs, an explicit IV per key). Null if it can't be. */
export function mediaPlaylist(details: HlsDetails | undefined): string | null {
  const frags = details?.fragments ?? [];
  if (!frags.length || details!.live) return null;
  const target = Math.ceil(Math.max(details!.targetduration ?? 0, ...frags.map((f) => f.duration ?? 0)));
  const out = ["#EXTM3U", "#EXT-X-VERSION:4", `#EXT-X-TARGETDURATION:${target || 10}`, `#EXT-X-MEDIA-SEQUENCE:${Number(frags[0]!.sn) || 0}`, "#EXT-X-PLAYLIST-TYPE:VOD"];
  let key = "", init = "";
  for (const f of frags) {
    const u = fragUrl(f);
    if (!u || !Number.isFinite(f.duration)) return null;
    const d = f.decryptdata;
    const method = d?.method && d.method !== "NONE" ? d.method : "NONE";
    const sampleAesHttp = method === "SAMPLE-AES" && /^https?:\/\//.test(d?.uri ?? "");
    if (method !== "NONE" && method !== "AES-128" && !sampleAesHttp) return null; // FairPlay/Widevine DRM: not saved
    const k = method === "NONE" ? "#EXT-X-KEY:METHOD=NONE" : `#EXT-X-KEY:METHOD=${method},URI="${q(d!.uri ?? "")}"${d!.iv ? `,IV=${hex(d!.iv)}` : ""}`;
    if (k !== key && (key || method !== "NONE")) out.push(k);
    key = k;
    const is = f.initSegment;
    if (is?.url) {
      const m = `#EXT-X-MAP:URI="${q(is.url)}"${is.byteRange?.length === 2 ? `,BYTERANGE="${is.byteRange[1]! - is.byteRange[0]!}@${is.byteRange[0]}"` : ""}`;
      if (m !== init) out.push(m);
      init = m;
    }
    out.push(`#EXTINF:${f.duration!.toFixed(3)},`);
    if (f.byteRange?.length === 2 && f.byteRange[1]! > f.byteRange[0]!) out.push(`#EXT-X-BYTERANGE:${f.byteRange[1]! - f.byteRange[0]!}@${f.byteRange[0]}`);
    out.push(u);
  }
  out.push("#EXT-X-ENDLIST", "");
  return out.join("\n");
}

/**
 * The best quality and the selected audio of an hls.js player as plain playlists. "wait" while hls.js hasn't
 * loaded them yet (it loads the best quality's list once asked to switch to it, which this does); null when this
 * isn't a player that can give them (no levels, live, DRM).
 */
export function playerLists(p: HlsPlayer, best: number): PlayerLists | "wait" | null {
  const levels = p.levels ?? [];
  const lv = levels[best];
  if (!lv) return null;
  if (!lv.details?.fragments?.length) {
    try { if (p.loadLevel !== best) p.loadLevel = best; } catch { /* not hls.js after all */ }
    return "wait";
  }
  const video = mediaPlaylist(lv.details);
  if (!video) return null;
  const videoUrl = urlOf(lv, "https://player.lla.invalid/video.m3u8");
  const playlists: Record<string, string> = { [videoUrl]: video };
  const tracks = p.audioTracks ?? [];
  const sel = tracks[p.audioTrack ?? -1] ?? (tracks.length === 1 ? tracks[0] : undefined);
  const withUrl = tracks.filter((t) => t.url);
  const ordered = sel?.url ? [sel, ...withUrl.filter((t) => t !== sel)] : withUrl;
  const master = ["#EXTM3U"];
  let audioAttr = "";
  for (const [i, at] of ordered.slice(0, 6).entries()) {
    if (!at.details?.fragments?.length) {
      if (i === 0) return "wait";
      continue; // secondary dub not loaded yet: don't block saving the selected audio
    }
    const audio = mediaPlaylist(at.details);
    if (!audio) {
      if (i === 0) return null;
      continue;
    }
    const audioUrl = urlOf(at, `https://player.lla.invalid/audio${i || ""}.m3u8`);
    playlists[audioUrl] = audio;
    const isDef = i === 0 ? "YES" : "NO";
    master.push(`#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="${q(at.name ?? `audio${i || ""}`)}",${at.lang ? `LANGUAGE="${q(at.lang)}",` : ""}DEFAULT=${isDef},AUTOSELECT=${isDef},URI="${q(audioUrl)}"`);
    audioAttr = ',AUDIO="a"';
  }
  master.push(`#EXT-X-STREAM-INF:BANDWIDTH=${Math.round(lv.bitrate ?? 1) || 1}${lv.width && lv.height ? `,RESOLUTION=${lv.width}x${lv.height}` : ""}${audioAttr}`, videoUrl, "");
  return { master: master.join("\n"), playlists };
}

/** Lists from the page (the page can post anything): plain strings of sane size, http(s) URLs only. */
export function checkLists(x: unknown): PlayerLists | null {
  const l = x as Partial<PlayerLists> | null;
  if (!l || typeof l.master !== "string" || !l.master.startsWith("#EXTM3U") || l.master.length > MAX_LIST) return null;
  if (!l.playlists || typeof l.playlists !== "object") return null;
  const entries = Object.entries(l.playlists);
  if (!entries.length || entries.length > 12) return null;
  for (const [u, t] of entries) if (!/^https?:\/\//.test(u) || typeof t !== "string" || !t.startsWith("#EXTM3U") || t.length > MAX_LIST) return null;
  return { master: l.master, playlists: Object.fromEntries(entries) as Record<string, string> };
}
