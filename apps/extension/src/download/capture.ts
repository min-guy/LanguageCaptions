/**
 * Save from the player (MSE capture): what a page's own player appends to its MediaSource is copied as it is
 * appended. The player has already done everything a site can make hard (cookies, Cloudflare, signed or opaque
 * segment URLs, its own decryption of AES), so this works where fetching the segments ourselves doesn't.
 *
 * - MAIN world (`createRecorder`): wraps MediaSource/SourceBuffer. From a player's first SourceBuffer it keeps
 *   what is appended, for a short while, until the isolated side says whether this frame is being captured
 *   ("arm": hand everything over and keep handing over) or not ("release": drop it and stop).
 * - Isolated world (content/capture): drives the player — muted, fast, jumping to the end of what's buffered, back
 *   to any gap — and streams the chunks to the engine, which puts them back in time order (engine fmp4.py).
 * - DRM (EME) players append encrypted data: those pages are refused before a capture starts.
 */

import { checkLists, playerLists, type HlsPlayer, type PlayerLists } from "./playerlists.js";

export const CAPTURE_CHANNEL = "lla.capture";
/** Kept before the isolated side decides, at most: a page that is never captured holds nothing for long. */
export const PENDING_MS = 20_000;
export const PENDING_BYTES = 256 * 1024 * 1024;
export const MAX_CHUNK = 64 * 1024 * 1024;

/** MAIN → isolated. */
export type CaptureOut =
  | { channel: typeof CAPTURE_CHANNEL; dir: "out"; type: "mse"; buffers: { sb: number; mime: string }[] }
  | { channel: typeof CAPTURE_CHANNEL; dir: "out"; type: "chunk"; sb: number; mime: string; data: ArrayBuffer; tso?: number }
  | { channel: typeof CAPTURE_CHANNEL; dir: "out"; type: "restart" }
  | { channel: typeof CAPTURE_CHANNEL; dir: "out"; type: "lists"; id: string; lists: PlayerLists | "wait" | null };
/** isolated → MAIN. "lists": the player's decoded playlists (playerlists.ts), answered with the same id. */
export interface CaptureCmd { channel: typeof CAPTURE_CHANNEL; dir: "cmd"; type: "arm" | "release" | "lists"; id?: string }

type Win = Pick<Window, "postMessage" | "addEventListener" | "setTimeout"> & { MediaSource?: typeof MediaSource; SourceBuffer?: typeof SourceBuffer };

/** hls.js, as far as a capture uses it: its quality levels and the manual quality switch. */
interface HlsLike { levels?: { bitrate?: number; height?: number }[]; loadLevel?: number }

/**
 * Players built on a global hls.js (`window.Hls`, very common): note each player instance, so a capture can hold
 * it at its best quality (no switching down mid-capture, which would mean re-encoding). Pages that bundle hls.js
 * privately are unaffected.
 */
function watchHls(win: object, players: Set<HlsLike>): void {
  const w = win as { Hls?: unknown };
  const note = (H: unknown) => {
    const proto = (H as { prototype?: Record<string, unknown> } | null)?.prototype;
    const attach = proto?.attachMedia;
    if (typeof attach !== "function" || (attach as { lla?: boolean }).lla) return;
    const patched = function (this: HlsLike, ...a: unknown[]) { players.add(this); return (attach as (...x: unknown[]) => unknown).apply(this, a); };
    Object.defineProperty(patched, "lla", { value: true });
    try { Object.defineProperty(proto, "attachMedia", { value: patched, configurable: true, writable: true }); } catch { /* frozen */ }
  };
  try {
    if (w.Hls) { note(w.Hls); return; }
    let H: unknown;
    Object.defineProperty(win, "Hls", { configurable: true, enumerable: true, get: () => H, set: (v) => { H = v; try { note(v); } catch { /* ignore */ } } });
  } catch { /* the page made it unwritable */ }
}

/** Index of an hls.js player's best level (highest bitrate, then height), or -1. */
export function bestLevel(levels: { bitrate?: number; height?: number }[] | undefined): number {
  let best = -1;
  for (const [i, l] of (levels ?? []).entries()) {
    const b = levels![best];
    if (best < 0 || (l.bitrate ?? 0) > (b!.bitrate ?? 0) || ((l.bitrate ?? 0) === (b!.bitrate ?? 0) && (l.height ?? 0) > (b!.height ?? 0))) best = i;
  }
  return best;
}

/** Install the MSE hook in a page (MAIN world). Keeps the methods' names and toString as the page sees them. */
export function createRecorder(win: Win): void {
  const MS = win.MediaSource;
  const SB = win.SourceBuffer;
  if (!MS || !SB) return;
  let state: "idle" | "pending" | "armed" | "off" = "idle";
  let kept: { sb: number; mime: string; data: ArrayBuffer; tso: number }[] = [];
  let keptBytes = 0;
  const ids = new WeakMap<object, { sb: number; mime: string }>();
  const sources = new WeakSet<object>();
  let hadSource = false;
  const players = new Set<HlsLike>();
  watchHls(win, players);
  let next = 0;
  const out = (m: Record<string, unknown>, transfer?: Transferable[]) => win.postMessage({ channel: CAPTURE_CHANNEL, dir: "out", ...m }, "*", transfer);
  const known: { sb: number; mime: string }[] = [];
  const drop = () => { kept = []; keptBytes = 0; };

  const wrap = <T extends (...a: never[]) => unknown>(proto: object, name: string, make: (orig: T) => T) => {
    const orig = (proto as Record<string, T>)[name];
    if (typeof orig !== "function") return;
    const patched = make(orig);
    try {
      Object.defineProperty(patched, "name", { value: orig.name });
      const str = Function.prototype.toString.call(orig);
      Object.defineProperty(patched, "toString", { value: () => str, configurable: true, writable: true });
      Object.defineProperty(proto, name, { value: patched, configurable: true, writable: true });
    } catch { /* leave as is */ }
  };

  wrap<(this: MediaSource, mime: string) => SourceBuffer>(MS.prototype, "addSourceBuffer", (orig) => function (this: MediaSource, mime: string) {
    const sb = orig.call(this, mime);
    try {
      if (!sources.has(this)) {
        sources.add(this);
        if (state === "armed" && hadSource) out({ type: "restart" }); // the player started over (another video, or recovering)
        hadSource = true;
      }
      const info = { sb: next++, mime: String(mime).slice(0, 200) };
      ids.set(sb, info);
      known.push(info);
      if (state === "idle") { state = "pending"; win.setTimeout(() => { if (state === "pending") { state = "off"; drop(); } }, PENDING_MS); }
      if (state !== "off") out({ type: "mse", buffers: known });
    } catch { /* never break the player */ }
    return sb;
  });

  wrap<(this: SourceBuffer, data: BufferSource) => void>(SB.prototype, "appendBuffer", (orig) => function (this: SourceBuffer, data: BufferSource) {
    try {
      const info = ids.get(this);
      if (info && (state === "pending" || state === "armed")) {
        const u8 = data instanceof ArrayBuffer ? new Uint8Array(data) : new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
        if (u8.byteLength <= MAX_CHUNK) {
          const copy = u8.slice().buffer;
          const tso = Number.isFinite(this.timestampOffset) ? this.timestampOffset : 0;
          if (state === "armed") out({ type: "chunk", sb: info.sb, mime: info.mime, data: copy, tso }, [copy]);
          else if ((keptBytes += copy.byteLength) > PENDING_BYTES) { state = "off"; drop(); }
          else kept.push({ ...info, data: copy, tso });
        }
      }
    } catch { /* never break the player */ }
    return orig.call(this, data);
  });

  win.addEventListener("message", (ev: MessageEvent) => {
    if (ev.source !== (win as unknown)) return;
    const d = ev.data as Partial<CaptureCmd> | null;
    if (d?.channel !== CAPTURE_CHANNEL || d.dir !== "cmd") return;
    if (d.type === "release") { state = "off"; drop(); return; }
    if (d.type === "lists" && typeof d.id === "string") {
      let lists: PlayerLists | "wait" | null = null;
      for (const p of [...players].reverse()) { // the newest player first (an older one may be torn down)
        try { const r = playerLists(p as HlsPlayer, bestLevel(p.levels)); if (r) { lists = r; if (r !== "wait") break; } } catch { /* not hls.js after all */ }
      }
      out({ type: "lists", id: d.id.slice(0, 64), lists });
      return;
    }
    if (d.type === "arm" && state !== "armed") {
      if (state === "off") { out({ type: "restart" }); return; } // too late: what was appended is gone
      state = "armed";
      out({ type: "mse", buffers: known });
      for (const k of kept) out({ type: "chunk", sb: k.sb, mime: k.mime, data: k.data, tso: k.tso }, [k.data]);
      drop();
      for (const p of players) {
        try { const i = bestLevel(p.levels); if (i >= 0) p.loadLevel = i; } catch { /* not hls.js after all */ }
      }
    }
  });
}

/** A message from the MAIN-world recorder, checked (the page can post anything on this channel). */
export function parseCaptureOut(ev: { source: unknown; data: unknown }, win: unknown): CaptureOut | null {
  if (ev.source !== win) return null;
  const d = ev.data as Record<string, unknown> | null;
  if (!d || d.channel !== CAPTURE_CHANNEL || d.dir !== "out") return null;
  if (d.type === "restart") return d as CaptureOut;
  if (d.type === "mse") {
    const b = d.buffers;
    if (!Array.isArray(b) || b.length > 8 || !b.every((x) => Number.isInteger(x?.sb) && typeof x?.mime === "string")) return null;
    return d as CaptureOut;
  }
  if (d.type === "lists") {
    if (typeof d.id !== "string") return null;
    const lists = d.lists === "wait" || d.lists === null ? d.lists : checkLists(d.lists);
    if (lists === null && d.lists !== null) return null;
    return { channel: CAPTURE_CHANNEL, dir: "out", type: "lists", id: d.id, lists };
  }
  if (d.type === "chunk") {
    if (!Number.isInteger(d.sb) || typeof d.mime !== "string" || !(d.data instanceof ArrayBuffer) || d.data.byteLength > MAX_CHUNK) return null;
    if (d.tso !== undefined && !Number.isFinite(d.tso)) return null;
    return d as CaptureOut;
  }
  return null;
}

/** The engine's track for a SourceBuffer: "a" for audio-only, "v" for the first other one; null = not saved. */
export function trackFor(mime: string, taken: Map<number, string>, sb: number): "v" | "a" | null {
  const have = taken.get(sb);
  if (have) return have as "v" | "a";
  const t = /^audio\//i.test(mime) ? "a" : "v";
  if ([...taken.values()].includes(t)) return null;
  taken.set(sb, t);
  return t;
}

/** Which formats can be saved: fragmented MP4 (what hls.js, Shaka, dash.js and most players append). */
export const savable = (mime: string): boolean => /^(video|audio)\/mp4/i.test(mime);

export type Ranges = [number, number][];

/** Union of time ranges, merged (touching or within `join` seconds). */
export function addRanges(a: Ranges, b: Ranges, join = 0.05): Ranges {
  const all = [...a, ...b].filter(([s, e]) => e > s).sort((x, y) => x[0] - y[0]);
  const out: Ranges = [];
  for (const [s, e] of all) {
    const last = out[out.length - 1];
    if (last && s <= last[1] + join) last[1] = Math.max(last[1], e);
    else out.push([s, e]);
  }
  return out;
}

export const seconds = (r: Ranges): number => r.reduce((n, [s, e]) => n + (e - s), 0);

/** Start of the first part of [0, duration] not covered (null: all of it), ignoring up to `tol` s at the edges. */
export function firstGap(covered: Ranges, duration: number, tol = 0.5): number | null {
  let at = 0;
  for (const [s, e] of covered) {
    if (s > at + tol) break;
    at = Math.max(at, e);
  }
  return at >= duration - tol ? null : at;
}

export interface Step { seek?: number; rate: number; done?: boolean }

/**
 * What to do with the player next. The player only loads ahead of where it plays, so the fastest way through is
 * to keep playing near the end of what it has buffered (jumping there, inside the buffer, costs no new request)
 * and, once past a gap (the start was skipped, the user seeked), to go back to it.
 */
export function nextStep(s: { covered: Ranges; buffered: Ranges; t: number; duration: number }): Step {
  if (s.duration === Infinity) return { rate: 1 };
  const gap = firstGap(s.covered, s.duration);
  if (gap === null) return { rate: 1, done: true };
  const here = s.buffered.find(([a, b]) => a - 0.3 <= s.t && s.t <= b + 0.3);
  const reach = here ? here[1] : s.t;
  const rate = s.t > s.duration - 10 ? 1 : 16; // slow down near the end: never run into "ended" (sites move on)
  if (gap < s.t - 1 || gap > reach + 1) return { seek: Math.max(0, gap - 0.5), rate };
  if (here && here[1] - s.t > 3) return { seek: Math.min(here[1] - 1.5, s.duration - 1.5), rate };
  return { rate };
}


/** Whether an appended chunk holds a media fragment (a top-level `moof` box), not only an init segment. */
export function hasFragment(data: ArrayBuffer): boolean {
  const v = new DataView(data);
  for (let o = 0; o + 8 <= data.byteLength;) {
    const size = v.getUint32(o);
    if (String.fromCharCode(v.getUint8(o + 4), v.getUint8(o + 5), v.getUint8(o + 6), v.getUint8(o + 7)) === "moof") return true;
    if (size < 8) return false;
    o += size;
  }
  return false;
}

/** A subtitle file a page lists for its player. */
export interface PageSubtitle { url: string; label: string; lang: string; format: "vtt" | "srt" | "ass" }

const LANG_NAMES: Record<string, string> = {
  english: "en", japanese: "ja", french: "fr", german: "de", spanish: "es", italian: "it", portuguese: "pt", russian: "ru",
  arabic: "ar", hindi: "hi", indonesian: "id", malay: "ms", thai: "th", vietnamese: "vi", korean: "ko", chinese: "zh",
  turkish: "tr", polish: "pl", dutch: "nl", swedish: "sv", czech: "cs", ukrainian: "uk", hebrew: "he", greek: "el",
};

/** Language of a listed subtitle: its label's first word ("English (SRT / Main)"), else a code in the file name
 *  (`…_eng_5.srt`, `.ja.vtt`). The engine normalises codes (`eng` → `en`). */
export function subtitleLang(label: string, url: string): string {
  const word = /^\s*([A-Za-z]+)/.exec(label)?.[1]?.toLowerCase();
  if (word && LANG_NAMES[word]) return LANG_NAMES[word]!;
  const file = url.split(/[?#]/)[0]!.split("/").pop() ?? "";
  return /[_.-]([a-z]{2,3})(?:[_.-]\d+)?\.(?:vtt|srt|ass|ssa)$/i.exec(file)?.[1]?.toLowerCase() ?? "";
}

/**
 * Subtitle files listed in a page's inline data (players keep `{url: "…/x_eng_3.ass", language: "English
 * (ASS / Main)"}` lists in their config). One per language and variant: the main text track — forced, signs-only
 * and machine-made (AI) tracks and picture subtitles (PGS/SUP) are left out — SRT/VTT before ASS (ASS adds
 * styling and on-screen signs, which aren't dialogue).
 */
export function pageSubtitles(text: string): PageSubtitle[] {
  const found: PageSubtitle[] = [];
  const obj = /\{[^{}]{0,600}?\}/g;
  for (const m of text.matchAll(obj)) {
    const o = m[0];
    const url = /["']?(?:url|file|src)["']?\s*:\s*["'](https?:[^"']+?\.(vtt|srt|ass|ssa)(?:\?[^"']*)?)["']/i.exec(o);
    if (!url) continue;
    const label = /["']?(?:language|label|name|lang|title)["']?\s*:\s*["']([^"']{1,80})["']/i.exec(o)?.[1] ?? "";
    const u = url[1]!.replace(/\\u002F/gi, "/").replace(/\\\//g, "/");
    const ext = url[2]!.toLowerCase();
    if (/forced|signs?\b|songs?\b|\bai\b|dubtitle|commentary/i.test(label)) continue;
    found.push({ url: u, label, lang: subtitleLang(label, u), format: ext === "ssa" ? "ass" : (ext as PageSubtitle["format"]) });
  }
  const rank = { srt: 0, vtt: 1, ass: 2 };
  // "English (SRT / Main)" and "English (ASS / Main)" are the same track in two formats; "Main (Brazilian)" isn't.
  const variant = (s: PageSubtitle) => `${s.lang}|${s.label.replace(/\b(ass|ssa|srt|vtt|webvtt)\b\s*\/?\s*/gi, "").replace(/\s+/g, " ").trim().toLowerCase()}`;
  const best = new Map<string, PageSubtitle>();
  for (const s of found) {
    if (!s.lang) continue;
    const k = variant(s);
    const old = best.get(k);
    if (!old || rank[s.format] < rank[old.format]) best.set(k, s);
  }
  return [...best.values()];
}
