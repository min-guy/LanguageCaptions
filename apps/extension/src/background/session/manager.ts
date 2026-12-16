/**
 * 5B: one engine session per tab's main video. Tracks which frame holds the main video (frame tree, nested
 * cross-origin iframes included), the page's media identity (site adapter or URL fallback), uploads captured
 * subtitles to the session, forwards PlaybackState to the engine and to the tab's panels, and routes panel
 * player commands to the video frame.
 */
import type { CapturedSubtitle, VideoReport } from "@lla/adapters-capture";
import { langFromUrl, pickMainFrame } from "@lla/adapters-capture";
import { siteFor } from "@lla/adapter-official";
import { isTimedText, isYouTube, timedTextInfo, wantedTracks, type CaptionTrack } from "@lla/adapter-youtube";
import type { EngineClient } from "@lla/engine-client";
import type { MediaRef, PlaybackState, UploadTrackRequest } from "@lla/shared-types";

/** Languages the app supports; used when the user has not picked any yet. */
const ALL_TARGETS = ["ja", "ko", "zh", "vi", "de", "ru"] as const;

export interface TabSession {
  tabId: number;
  frames: Map<number, VideoReport>;
  mainFrame?: number;
  media?: MediaRef;
  /** media identity came from a site adapter (YouTube): never replaced by the URL fallback */
  adapter?: boolean;
  ytTracks?: CaptionTrack[];
  sessionId?: string;
  creating?: Promise<string | undefined>;
  uploaded: Set<string>;
  pending: CapturedSubtitle[];
  lastState?: PlaybackState;
  /** wall-clock anchor of the last playing state (media time → wall time for clip cutting) */
  anchor?: { wall: number; mediaMs: number; rate: number };
  /** the page URL whose `#lla-t=` start time was applied ("Watch in context" from the app) */
  startedAt?: string;
}

/** Start time (ms) the app asked for in a page URL's `#lla-t=<ms>` (from "Watch in context"). */
export function startFromUrl(url: string | undefined): number | undefined {
  const m = /[#&]lla-t=(\d+)/.exec(url ?? "");
  return m ? Number(m[1]) : undefined;
}

export interface SessionDeps {
  client(): EngineClient | null;
  sendToFrame(tabId: number, frameId: number, type: string, payload?: unknown): Promise<unknown>;
  toPanels(tabId: number, type: string, payload?: unknown): void;
  getTab(tabId: number): Promise<{ url?: string; title?: string } | undefined>;
}

export interface PublicSession { tabId: number; sessionId?: string; media?: MediaRef; mainFrame?: number; hasVideo: boolean }

const hash = (s: string): string => {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return (h >>> 0).toString(36);
};

/** Fallback identity for a page without a site adapter: origin + path (query/hash dropped). */
export function genericMediaRef(url: string, title?: string): MediaRef {
  let key = url;
  let site: string | undefined;
  try { const u = new URL(url); key = u.origin + u.pathname; site = u.hostname; if (/lla-t=/.test(u.hash)) { u.hash = ""; url = u.href; } } catch { /* keep raw */ }
  return { mediaId: `site:${hash(key)}`, source: "site", ...(site ? { site } : {}), url, ...(title ? { title } : {}) };
}

export class SessionManager {
  readonly tabs = new Map<number, TabSession>();
  private settings: { targets: string[]; help: string } | null = null;
  private settingsAt = 0;

  constructor(private readonly deps: SessionDeps) {}

  tab(tabId: number): TabSession {
    let t = this.tabs.get(tabId);
    if (!t) { t = { tabId, frames: new Map(), uploaded: new Set(), pending: [] }; this.tabs.set(tabId, t); }
    return t;
  }

  info(tabId: number): PublicSession {
    const t = this.tabs.get(tabId);
    return { tabId, ...(t?.sessionId ? { sessionId: t.sessionId } : {}), ...(t?.media ? { media: t.media } : {}), ...(t?.mainFrame !== undefined ? { mainFrame: t.mainFrame } : {}), hasVideo: t?.mainFrame !== undefined };
  }

  removeTab(tabId: number): void { this.tabs.delete(tabId); }

  removeFrame(tabId: number, frameId: number): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    if (frameId === 0) { this.tabs.delete(tabId); this.announce(tabId); return; }
    t.frames.delete(frameId);
    this.updateMain(t);
  }

  /** A frame reports its best video (or null when it has none). */
  async onVideo(tabId: number, frameId: number, report: VideoReport | null): Promise<void> {
    const t = this.tab(tabId);
    if (report) t.frames.set(frameId, report); else t.frames.delete(frameId);
    this.updateMain(t);
    if (t.mainFrame === undefined) return;
    const needsMedia = !t.media;
    const wantsStart = report !== null && frameId === t.mainFrame && (report.duration || 0) > 0;
    if (!needsMedia && !wantsStart) return;
    const tab = await this.deps.getTab(tabId);
    // pages with a site adapter announce their own identity (page.media)
    if (needsMedia && tab?.url && !t.media && !t.adapter && !isYouTube(tab.url) && !officialWatchPage(tab.url)) await this.setMedia(tabId, genericMediaRef(tab.url, tab.title), false);
    const start = startFromUrl(tab?.url);
    if (wantsStart && start !== undefined && t.startedAt !== tab?.url) {
      t.startedAt = tab?.url;
      await this.command(tabId, { op: "seek", value: start / 1000 });
    }
  }

  private updateMain(t: TabSession): void {
    const main = pickMainFrame(t.frames);
    if (main !== t.mainFrame) {
      t.mainFrame = main;
      this.announce(t.tabId);
    }
  }

  /** Site adapter (top frame) announces the page's media; null = no video page (SPA left the watch page). */
  async onPageMedia(tabId: number, media: MediaRef | null, ytTracks?: CaptionTrack[]): Promise<void> {
    const t = this.tab(tabId);
    if (!media) {
      if (t.adapter) { t.media = undefined; t.sessionId = undefined; t.uploaded.clear(); t.pending = []; t.adapter = false; this.announce(tabId); }
      return;
    }
    if (ytTracks) t.ytTracks = ytTracks;
    await this.setMedia(tabId, media, true);
    if (ytTracks?.length) await this.requestYouTubeTracks(t);
  }

  private async requestYouTubeTracks(t: TabSession): Promise<void> {
    const s = await this.loadSettings();
    const wanted = wantedTracks(t.ytTracks ?? [], s.targets, s.help);
    if (wanted.length) {
      await this.deps.sendToFrame(t.tabId, 0, "yt.loadCaptions", {
        tracks: wanted.map((w) => ({ baseUrl: w.track.baseUrl, lang: w.track.lang, ...(w.tlang ? { tlang: w.tlang } : {}) })),
      }).catch(() => undefined);
    }
  }

  private async loadSettings(): Promise<{ targets: string[]; help: string }> {
    if (this.settings && Date.now() - this.settingsAt < 30_000) return this.settings; // picks up changes made in the app
    const c = this.deps.client();
    try {
      const s = c ? await c.getSettings() : null;
      const targets = (s?.targetLangs as string[] | undefined) ?? [];
      this.settings = { targets: targets.length ? targets : [...ALL_TARGETS], help: (s?.helpLang as string | undefined) ?? "en" };
      this.settingsAt = Date.now();
    } catch {
      return { targets: [...ALL_TARGETS], help: "en" };
    }
    return this.settings;
  }

  invalidateSettings(): void { this.settings = null; }

  private async setMedia(tabId: number, media: MediaRef, adapter: boolean): Promise<void> {
    const t = this.tab(tabId);
    if (t.media?.mediaId === media.mediaId) { if (adapter) t.adapter = true; return; }
    t.media = media;
    t.adapter = adapter;
    t.sessionId = undefined;
    t.creating = undefined;
    t.uploaded.clear();
    // drop captured YouTube tracks of another video
    t.pending = t.pending.filter((p) => !isTimedText(p.url) || !timedTextInfo(p.url).videoId || `youtube:${timedTextInfo(p.url).videoId}` === media.mediaId);
    await this.ensureSession(t);
  }

  async ensureSession(t: TabSession): Promise<string | undefined> {
    if (t.sessionId) return t.sessionId;
    if (!t.media) return undefined;
    const client = this.deps.client();
    if (!client) return undefined;
    const media = t.media;
    t.creating ??= client.createSession({ media }).then((r) => {
      if (t.media?.mediaId !== media.mediaId) return undefined;
      t.sessionId = r.sessionId;
      this.announce(t.tabId);
      void this.flush(t);
      return r.sessionId;
    }, () => { t.creating = undefined; return undefined; });
    return t.creating;
  }

  /** The engine connection (re)opened: sessions must be recreated. */
  onEngineOpen(): void {
    this.settings = null;
    for (const t of this.tabs.values()) this.renew(t.tabId);
  }

  /** Recreate a tab's engine session (the engine restarted and no longer knows the old id). */
  renew(tabId: number): void {
    const t = this.tabs.get(tabId);
    if (!t) return;
    t.sessionId = undefined; t.creating = undefined; t.uploaded.clear();
    void this.ensureSession(t);
  }

  async onSubtitle(tabId: number, sub: CapturedSubtitle): Promise<void> {
    const t = this.tab(tabId);
    if (isTimedText(sub.url)) {
      const vid = timedTextInfo(sub.url).videoId;
      if (vid && t.media && t.media.mediaId !== `youtube:${vid}`) return;
    }
    if (t.pending.length > 40) t.pending.shift();
    t.pending.push(sub);
    if (!t.sessionId && t.mainFrame !== undefined) await this.ensureSession(t);
    await this.flush(t);
  }

  private async flush(t: TabSession): Promise<void> {
    const client = this.deps.client();
    if (!client || !t.sessionId) return;
    const items = t.pending;
    t.pending = [];
    for (const sub of items) {
      const key = hash(`${sub.url.replace(/[&?](pot|signature|sig|expire|ei|sparams|c|cver)=[^&]*/g, "")}|${sub.body.length}`);
      if (t.uploaded.has(key)) continue;
      t.uploaded.add(key);
      try { await client.uploadTrack(t.sessionId, uploadFor(sub)); } catch { t.uploaded.delete(key); }
    }
  }

  /** PlaybackState from a frame: only the main video's frame counts. */
  onPlayback(tabId: number, frameId: number, s: { timeMs: number; rate: number; paused: boolean; durationMs?: number }): void {
    const t = this.tabs.get(tabId);
    if (!t || frameId !== t.mainFrame || !t.sessionId) return;
    const state: PlaybackState = { sessionId: t.sessionId, timeMs: Math.round(s.timeMs), rate: s.rate, paused: s.paused };
    t.lastState = state;
    if (!s.paused && s.rate > 0) t.anchor = { wall: Date.now(), mediaMs: s.timeMs, rate: s.rate };
    this.deps.client()?.sendPlayback(state);
    this.deps.toPanels(tabId, "player.state", state);
  }

  /** Wall-clock ms at which media time `mediaMs` played (from the last playing anchor). */
  wallFor(tabId: number, mediaMs: number): number | undefined {
    const a = this.tabs.get(tabId)?.anchor;
    return a ? a.wall + (mediaMs - a.mediaMs) / a.rate : undefined;
  }

  mainRect(tabId: number): { frameId: number; rect: VideoReport["rect"] } | undefined {
    const t = this.tabs.get(tabId);
    const r = t?.mainFrame !== undefined ? t.frames.get(t.mainFrame) : undefined;
    return r && t?.mainFrame !== undefined ? { frameId: t.mainFrame, rect: r.rect } : undefined;
  }

  /** Panel → video frame. */
  async command(tabId: number, cmd: { op: "seek" | "play" | "pause" | "setRate"; value?: number }): Promise<unknown> {
    const t = this.tabs.get(tabId);
    if (t?.mainFrame === undefined) return { ok: false, error: "no video on this tab" };
    return this.deps.sendToFrame(tabId, t.mainFrame, "player.cmd", cmd);
  }

  private announce(tabId: number): void { this.deps.toPanels(tabId, "session.changed", this.info(tabId)); }
}

export function uploadFor(sub: CapturedSubtitle): UploadTrackRequest {
  if (isTimedText(sub.url)) {
    const info = timedTextInfo(sub.url);
    return { format: "json3", body: sub.body, kind: info.kind, ...(info.lang ? { lang: info.lang } : {}), label: `YouTube ${info.kind === "auto" ? "auto-captions" : info.kind === "mt" ? "translation" : "captions"}` } as UploadTrackRequest;
  }
  const lang = sub.lang ?? langFromUrl(sub.url);
  return { format: sub.format === "json" ? "other" : sub.format, body: sub.body, kind: "human", ...(lang ? { lang } : {}) } as UploadTrackRequest;
}

/** 6I: official site watch pages get their identity from the site adapter, not a generic one. */
function officialWatchPage(url: string): boolean {
  const s = siteFor(url);
  try { return !!s && !!s.videoId(new URL(url)); } catch { return false; }
}
