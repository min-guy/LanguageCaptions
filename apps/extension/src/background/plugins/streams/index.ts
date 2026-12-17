import { isYouTube } from "@lla/adapter-youtube";
import { mergeSubtitles, subtitleFormat, type ListedSubtitle } from "../../../download/pagesubs.js";
import { proxiedStream } from "../../../download/proxy.js";
import { env } from "../../../shared/protocol.js";
import type { BackgroundContext } from "../../context.js";
import { panelEvent } from "../../router.js";

/**
 * 6J: remember stream requests (HLS/DASH manifests, progressive video) per tab together with the request
 * headers the site needs (Referer/Origin/Cookie/UA, E9), for "Save for offline" strategy 2; and DRM pages
 * (EME use reported by the MAIN world), where download is disabled.
 */
export interface StreamCandidate { url: string; kind: "hls" | "dash" | "file"; headers: Record<string, string>; at: number; frameId?: number }

const KEEP = new Set(["referer", "origin", "cookie", "user-agent", "authorization"]);

export function streamKind(url: string): StreamCandidate["kind"] | null {
  const path = url.split(/[?#]/)[0]!.toLowerCase();
  if (path.endsWith(".m3u8")) return "hls";
  if (path.endsWith(".mpd")) return "dash";
  if (/\.(mp4|webm|mkv|m4v)$/.test(path)) return "file";
  return null;
}

/**
 * URLs that are never a whole stream, whatever Content-Type the server sends: subtitle files and pieces, media
 * segments, keys, images, scripts. amasian.tv (2026-12-16) labels each of a film's 1,375 WebVTT pieces
 * `application/vnd.apple.mpegurl`; taken as streams they pushed the real master playlist out of the list, and a
 * subtitle piece was handed to the engine as the video.
 */
export function notAStream(url: string): boolean {
  const path = url.split(/[?#]/)[0]!.toLowerCase();
  return /\.(vtt|webvtt|srt|ass|ssa|ttml|dfxp|ts|m4s|m4a|aac|mp3|key|bin|jpe?g|png|webp|gif|avif|js|css|json|html?|woff2?)$/.test(path);
}

/** Stream kind from a response Content-Type, for URLs that don't say what they are (`/manifest?id=…`). */
export function kindFromContentType(ct: string | undefined): StreamCandidate["kind"] | null {
  const t = (ct ?? "").split(";")[0]!.trim().toLowerCase();
  if (/^(application\/(vnd\.apple\.mpegurl|x-mpegurl)|audio\/(x-)?mpegurl)$/.test(t)) return "hls";
  if (t === "application/dash+xml") return "dash";
  if (/^video\/(mp4|webm|x-matroska|quicktime)$/.test(t)) return "file";
  return null;
}

/** Best first: master playlists over media playlists, manifests over files, newest first. */
export function rankCandidates(list: StreamCandidate[]): StreamCandidate[] {
  const score = (c: StreamCandidate) => (c.kind === "file" ? 0 : 2) + (/master|playlist|index|manifest/i.test(c.url) ? 1 : 0) - (/(chunk|seg|frag|audio|subtitle|_\d{3,4}p)/i.test(c.url) ? 1 : 0);
  return [...list].sort((a, b) => score(b) - score(a) || b.at - a.at);
}

interface IngestRun { tabId: number; frameId: number; pageUrl: string; capture?: "reloading" | "running"; player?: boolean; mediaId?: string; title?: string; ingestId?: string; done?: number; total?: number; resolve(r: IngestResult): void }
export interface IngestResult { ok: boolean; jobId?: string; mediaId?: string; error?: string; paused?: boolean; retry?: boolean; ingestId?: string; done?: number }

/** The same page, for resuming: the fragment never matters. */
export const samePage = (a: string | undefined, b: string | undefined): boolean => !!a && !!b && a.split("#")[0] === b.split("#")[0];

const pct = (r: IngestRun) => (r.total ? ` at ${Math.floor((100 * (r.done ?? 0)) / r.total)}%` : "");
/** A run that stopped after the engine-side download existed is paused, not lost. */
export function stoppedResult(r: Pick<IngestRun, "ingestId" | "done" | "total">, why: string): IngestResult {
  return r.ingestId
    ? { ok: false, paused: true, ingestId: r.ingestId, done: r.done ?? 0, error: `${why} Paused${pct(r as IngestRun)}: open this page again and play the video to continue.` }
    : { ok: false, error: why };
}

export function setup({ router, engine }: BackgroundContext): void {
  const byTab = new Map<number, StreamCandidate[]>();
  const subsByTab = new Map<number, Map<string, ListedSubtitle>>(); // subtitle files each tab loaded
  const drm = new Set<number>();
  const remember = (tabId: number, url: string, kind: StreamCandidate["kind"], headers: Record<string, string>, frameId?: number) => {
    const list = (byTab.get(tabId) ?? []).filter((c) => c.url !== url);
    list.push({ url, kind, headers, at: Date.now(), ...(frameId !== undefined ? { frameId } : {}) });
    byTab.set(tabId, list.slice(-30));
    if (kind === "hls") void maybeResume(tabId);
  };
  // Requests whose URL doesn't reveal a stream wait here (bounded) until the response's Content-Type does.
  const pending = new Map<string, { tabId: number; url: string; headers: Record<string, string>; frameId?: number }>();
  const filter = { urls: ["<all_urls>"], types: ["xmlhttprequest", "media", "other"] as chrome.webRequest.ResourceType[] };
  chrome.webRequest?.onBeforeSendHeaders?.addListener((d) => {
    if (d.tabId < 0) return;
    const headers: Record<string, string> = {};
    for (const h of d.requestHeaders ?? []) if (h.value && KEEP.has(h.name.toLowerCase())) headers[h.name] = h.value;
    const kind = streamKind(d.url);
    if (kind) { remember(d.tabId, d.url, kind, headers, d.frameId); return undefined; }
    const sub = subtitleFormat(d.url);
    if (sub) {
      const seen = subsByTab.get(d.tabId) ?? new Map<string, ListedSubtitle>();
      if (seen.size < 200) seen.set(d.url, { url: d.url, format: sub });
      subsByTab.set(d.tabId, seen);
    }
    if (notAStream(d.url)) return undefined;
    pending.set(d.requestId, { tabId: d.tabId, url: d.url, headers, frameId: d.frameId });
    if (pending.size > 500) pending.delete(pending.keys().next().value!);
  }, filter, ["requestHeaders", "extraHeaders"]);
  /** What the network saw for recent requests (status, CORS header, or net error): an in-page fetch that throws a bare
   *  "Failed to fetch" asks here why (net.why), since the page can't tell a CORS refusal from a dropped connection. */
  const netLog = new Map<string, { status?: number; acao?: string; error?: string }>();
  const note = (url: string, v: { status?: number; acao?: string; error?: string }) => {
    netLog.delete(url); netLog.set(url, { ...v });
    if (netLog.size > 300) netLog.delete(netLog.keys().next().value!);
  };
  chrome.webRequest?.onHeadersReceived?.addListener((d) => {
    if (d.tabId >= 0) note(d.url, { status: d.statusCode, acao: d.responseHeaders?.find((h) => h.name.toLowerCase() === "access-control-allow-origin")?.value ?? "(none)" });
    const p = pending.get(d.requestId);
    pending.delete(d.requestId);
    if (!p) return;
    const kind = kindFromContentType(d.responseHeaders?.find((h) => h.name.toLowerCase() === "content-type")?.value);
    if (kind) remember(p.tabId, p.url, kind, p.headers, p.frameId);
  }, filter, ["responseHeaders"]);
  chrome.webRequest?.onErrorOccurred?.addListener((d) => {
    pending.delete(d.requestId);
    if (d.tabId >= 0) note(d.url, { ...netLog.get(d.url), error: d.error });
  }, filter);
  router.on("net.why", (m, from) => (from.kind === "frame" ? netLog.get((m.payload as { url: string }).url) ?? null : null));
  chrome.webNavigation?.onCommitted?.addListener((d) => {
    if (d.frameId === 0) { byTab.delete(d.tabId); subsByTab.delete(d.tabId); drm.delete(d.tabId); resumeChecked.delete(d.tabId); mseFrames.delete(d.tabId); stopRuns(d.tabId, "The page was left."); return; }
    mseFrames.get(d.tabId)?.delete(d.frameId);
    for (const [token, r] of runs) {
      if (r.tabId === d.tabId && r.frameId === d.frameId && r.capture === "running") { runs.delete(token); r.resolve(stoppedResult(r, "The player's frame moved on to another page.")); }
    }
  });
  // A site that changes page in place (history.pushState): a save of the old page ends there, as on a page load.
  chrome.webNavigation?.onHistoryStateUpdated?.addListener((d) => { if (d.frameId === 0) void dropStale(d.tabId); });
  chrome.tabs?.onRemoved?.addListener((t) => { byTab.delete(t); subsByTab.delete(t); drm.delete(t); resumeChecked.delete(t); mseFrames.delete(t); stopRuns(t, "The tab was closed."); });

  router.on("page.isDrm", (m, from) => (from.kind === "background" ? drm.has((m.payload as { tabId: number }).tabId) : false));
  router.on("page.drm", (_m, from) => { if (from.kind === "frame" && from.tabId !== undefined) drm.add(from.tabId); return { ok: true }; });
  /** The HLS stream to save on a tab: the frames that loaded playlists read them and name the master one. */
  const pickHls = async (tabId: number): Promise<StreamCandidate | undefined> => {
    const hls = rankCandidates(byTab.get(tabId) ?? []).filter((c) => c.kind === "hls");
    let media: StreamCandidate | undefined;
    for (const f of [...new Set(hls.map((c) => c.frameId ?? 0))]) {
      const urls = hls.filter((c) => (c.frameId ?? 0) === f).map((c) => c.url);
      const r = (await router.handle(env("stream.pick", { urls }, { kind: "frame", tabId, frameId: f }), { kind: "background" }).catch(() => null)) as { url?: string; kind?: string } | null;
      const c = r?.url ? hls.find((x) => x.url === r.url) : undefined;
      if (c && r?.kind === "master") return c;
      media ??= c;
    }
    return media ?? hls[0];
  };
  /** The page's subtitle files (download/pagesubs.ts): every frame's `<track>` elements and inline player data, then
   *  the files the tab loaded. A frame that doesn't answer within 2 s is skipped. */
  const pageSubtitleList = async (tabId: number): Promise<ListedSubtitle[]> => {
    const frames = (await Promise.resolve(chrome.webNavigation?.getAllFrames?.({ tabId })).catch(() => null)) ?? [{ frameId: 0 }];
    const lists = await Promise.all(frames.slice(0, 20).map((f) => Promise.race([
      router.handle(env("subs.list", {}, { kind: "frame", tabId, frameId: f.frameId }), { kind: "background" }).catch(() => null),
      new Promise((r) => setTimeout(() => r(null), 2000)),
    ]).then((r) => (Array.isArray(r) ? (r as ListedSubtitle[]) : []))));
    return mergeSubtitles(...lists, [...(subsByTab.get(tabId)?.values() ?? [])]);
  };
  const withSubs = (list: ListedSubtitle[]) => (list.length ? { subtitles: list } : {});
  router.on("download.plan", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId: number }).tabId;
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    const pageUrl = tab?.url ?? "";
    if (drm.has(tabId)) return { ok: false, drm: true, error: "This video is DRM-protected; it can't be saved." };
    const title = tab?.title ? { title: tab.title } : {};
    if (isYouTube(pageUrl)) return { ok: true, strategy: "url", pageUrl, ...title };
    const subs = withSubs(await pageSubtitleList(tabId));
    let best = rankCandidates(byTab.get(tabId) ?? [])[0];
    if (best?.kind === "hls") best = (await pickHls(tabId)) ?? best;
    if (!best) return { ok: true, strategy: "url", pageUrl, ...title, ...subs }; // let yt-dlp try the page itself
    return { ok: true, strategy: "captured", pageUrl, streamUrl: best.url, headers: best.headers, ...title, ...subs };
  });

  // ---- strategy 3: in-frame segment fetch (A6.5) — the panel starts it, the frame that loaded the stream runs it
  const runs = new Map<string, IngestRun>();
  const client = () => (engine.status.state === "open" ? engine.client : null);
  const runFor = (m: { payload?: unknown }, from: { kind: string; tabId?: number; frameId?: number }): IngestRun | null => {
    const token = (m.payload as { token?: string } | undefined)?.token;
    const r = token ? runs.get(token) : undefined;
    return r && from.kind === "frame" && from.tabId === r.tabId && (from.frameId ?? 0) === r.frameId ? r : null;
  };
  /** Run an in-page download on a tab; resolves when it finishes, fails or is paused (tab closed / page left). */
  const startRun = async (tabId: number, opts: { mediaId?: string; title?: string }): Promise<IngestResult> => {
    if (drm.has(tabId)) return { ok: false, error: "This video is DRM-protected; it can't be saved." };
    const hls = await pickHls(tabId);
    if (!hls) return { ok: false, error: "No HLS stream seen on this page yet — play the video for a few seconds first." };
    await dropStale(tabId);
    if ([...runs.values()].some((r) => r.tabId === tabId)) return { ok: false, error: "This page is already being saved." };
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    const token = crypto.randomUUID();
    const title = opts.title ?? tab?.title;
    const done = new Promise<IngestResult>((resolve) => runs.set(token, { tabId, frameId: hls.frameId ?? 0, pageUrl: tab?.url ?? "", ...(opts.mediaId ? { mediaId: opts.mediaId } : {}), ...(title ? { title } : {}), resolve }));
    const started = (await router.handle(env("ingest.run", { url: hls.url, token, ...withSubs(await pageSubtitleList(tabId)) }, { kind: "frame", tabId, frameId: hls.frameId ?? 0 }), { kind: "background" }).catch(() => null)) as { ok?: boolean } | null;
    if (!started?.ok) { runs.delete(token); return { ok: false, error: "The video's frame didn't answer (reload the page?)" }; }
    const r = await done;
    runs.delete(token);
    return r;
  };
  /**
   * Saves of this tab that can no longer be running: the site moved to another page without loading a new one
   * (2026-12-16: tsukuyomi.tv goes from episode 1 to 2 in place, so "already being saved" stuck), or the frame
   * that was saving is gone. Those end now, as when the page is left.
   */
  const dropStale = async (tabId: number) => {
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    for (const [token, r] of runs) {
      if (r.tabId !== tabId) continue;
      const frame = await chrome.webNavigation?.getFrame({ tabId, frameId: r.frameId }).catch(() => null);
      const moved = !!r.pageUrl && !!tab?.url && !samePage(r.pageUrl, tab.url);
      if (moved || frame === null) { runs.delete(token); r.resolve(stoppedResult(r, "The page was left.")); }
    }
  };
  const stopRuns = (tabId: number, why: string) => {
    for (const [token, r] of runs) if (r.tabId === tabId) { runs.delete(token); r.resolve(stoppedResult(r, why)); }
  };
  /** A capture that can't work on this page (wrong format, no player…): what reached the engine is thrown away. */
  const stopCapture = async (r: IngestRun, why: string) => {
    const c = client();
    if (r.ingestId && c) await c.request("POST", `/downloads/ingest/${r.ingestId}/end`, { body: { ok: false } }).catch(() => undefined);
    r.resolve({ ok: false, error: why });
  };

  // ---- save from the player (MSE capture, download/capture.ts): frames whose player uses a MediaSource
  const mseFrames = new Map<number, Map<number, number>>(); // tabId → frameId → when its player started
  router.on("capture.hello", async (_m, from) => {
    if (from.kind !== "frame" || from.tabId === undefined) return null;
    const tabId = from.tabId;
    const frameId = from.frameId ?? 0;
    const run = [...runs.entries()].find(([, r]) => r.capture && r.tabId === tabId && r.frameId === frameId);
    if (run) { run[1].capture = "running"; return { token: run[0] }; }
    const m = mseFrames.get(tabId) ?? new Map<number, number>();
    m.set(frameId, Date.now());
    mseFrames.set(tabId, m);
    // An unfinished save from the player of this page continues now: the recorder has kept everything since
    // the player started, so no reload is needed.
    const resume = await unfinishedCapture(tabId);
    if (!resume && !drm.has(tabId) && ![...runs.values()].some((r) => r.tabId === tabId)) {
      const saved = await unfinishedPlayerSave(tabId);
      if (saved) { // a save from the player's lists stopped half way: continue it the same way (the rest only)
        router.toPanels(panelEvent("ingest.resuming", { done: saved.done, total: saved.total, title: saved.title }), tabId);
        void startPlayerRun(tabId, frameId, { ...(saved.title ? { title: saved.title } : {}) }).then((r) => router.toPanels(panelEvent("ingest.finished", r), tabId));
      }
      return null;
    }
    if (!resume || drm.has(tabId) || [...runs.values()].some((r) => r.tabId === tabId)) return null;
    const token = newCapture(tabId, frameId, "running", { title: resume.title });
    router.toPanels(panelEvent("ingest.resuming", { done: resume.done, total: resume.total, title: resume.title, capture: true }), tabId);
    void finishCapture(token).then((r) => router.toPanels(panelEvent("ingest.finished", r), tabId));
    return { token };
  });
  const unfinishedCapture = async (tabId: number) => {
    const c = client();
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    if (!c || !tab?.url) return null;
    const list = await c.request<{ ingests: { pageUrl?: string; title?: string; done: number; total: number; capture?: boolean }[] }>("GET", "/downloads/ingest").catch(() => null);
    return list?.ingests.find((x) => x.capture && samePage(x.pageUrl, tab.url)) ?? null;
  };
  const unfinishedPlayerSave = async (tabId: number) => {
    const c = client();
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    if (!c || !tab?.url) return null;
    const list = await c.request<{ ingests: { pageUrl?: string; title?: string; done: number; total: number; player?: boolean }[] }>("GET", "/downloads/ingest").catch(() => null);
    return list?.ingests.find((x) => x.player && samePage(x.pageUrl, tab.url)) ?? null;
  };
  const done = new Map<string, Promise<IngestResult>>();
  const newCapture = (tabId: number, frameId: number, state: "reloading" | "running", opts: { mediaId?: string; title?: string; pageUrl?: string }) => {
    const token = crypto.randomUUID();
    done.set(token, new Promise<IngestResult>((resolve) => runs.set(token, { tabId, frameId, capture: state, pageUrl: opts.pageUrl ?? "", ...(opts.mediaId ? { mediaId: opts.mediaId } : {}), ...(opts.title ? { title: opts.title } : {}), resolve })));
    void chrome.tabs.get(tabId).then((t) => { const r = runs.get(token); if (r && !r.pageUrl) { r.pageUrl = t.url ?? ""; r.title ??= t.title; } }).catch(() => undefined);
    return token;
  };
  const finishCapture = async (token: string) => { const r = await done.get(token)!; runs.delete(token); done.delete(token); return r; };
  // The reloaded frame is told to start as soon as its document exists (a player that waits for "play" never
  // says hello on its own).
  chrome.webNavigation?.onDOMContentLoaded?.addListener((d) => {
    for (const [token, r] of runs) {
      if (r.tabId === d.tabId && r.frameId === d.frameId && r.capture === "reloading") {
        r.capture = "running";
        void router.handle(env("capture.start", { token, ...(drm.has(d.tabId) ? { drm: true } : {}) }, { kind: "frame", tabId: d.tabId, frameId: d.frameId }), { kind: "background" }).catch(() => undefined);
      }
    }
  });
  /** Reload the player's frame with the recorder armed, then let the frame drive the player and upload. */
  const startCapture = async (tabId: number, opts: { mediaId?: string; title?: string }): Promise<IngestResult> => {
    const frames = [...(mseFrames.get(tabId) ?? new Map<number, number>()).entries()].sort((a, b) => b[1] - a[1]);
    const isDrm = drm.has(tabId);
    if (!frames.length && !isDrm) return { ok: false, error: "No player seen on this page yet — start the video, then save it." };
    await dropStale(tabId);
    if ([...runs.values()].some((r) => r.tabId === tabId)) return { ok: false, error: "This page is already being saved." };
    const frameId = frames[0]?.[0] ?? 0;
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    const title = opts.title ?? tab?.title;
    const token = newCapture(tabId, frameId, "reloading", { ...(opts.mediaId ? { mediaId: opts.mediaId } : {}), ...(title ? { title } : {}), pageUrl: tab?.url ?? "" });
    mseFrames.get(tabId)?.delete(frameId);
    const ok = (await router.handle(env("capture.reload", {}, { kind: "frame", tabId, frameId }), { kind: "background" }).catch(() => null)) as { ok?: boolean } | null;
    if (!ok?.ok) { runs.delete(token); done.delete(token); return { ok: false, error: "The player's frame didn't answer (reload the page?)" }; }
    const timer = setTimeout(() => {
      const r = runs.get(token);
      if (r?.capture === "reloading") r.resolve({ ok: false, error: "The player didn't come back after reloading it." });
    }, 45_000);
    const r = await finishCapture(token);
    clearTimeout(timer);
    return r;
  };
  /**
   * Save from the player's own lists (download/playerlists.ts): the frame reads the playlists hls.js decoded and
   * fetches the segments itself, in parallel, without playing the video. `retry` in the result: this player can't
   * give them, or that download failed; the caller saves from the player by capturing instead.
   */
  const startPlayerRun = async (tabId: number, frameId: number, opts: { mediaId?: string; title?: string }): Promise<IngestResult> => {
    await dropStale(tabId);
    if ([...runs.values()].some((r) => r.tabId === tabId)) return { ok: false, error: "This page is already being saved." };
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    const token = crypto.randomUUID();
    const title = opts.title ?? tab?.title;
    const done = new Promise<IngestResult>((resolve) => runs.set(token, { tabId, frameId, player: true, pageUrl: tab?.url ?? "", ...(opts.mediaId ? { mediaId: opts.mediaId } : {}), ...(title ? { title } : {}), resolve }));
    const started = (await router.handle(env("ingest.run", { token, fromPlayer: true, ...withSubs(await pageSubtitleList(tabId)) }, { kind: "frame", tabId, frameId }), { kind: "background" }).catch(() => null)) as { ok?: boolean; error?: string } | null;
    if (!started?.ok) { runs.delete(token); return { ok: false, retry: true, error: started?.error ?? "The player's frame didn't answer." }; }
    const r = await done;
    runs.delete(token);
    return r;
  };
  /**
   * In the page, fastest first: the player's own lists (hls.js); the stream's segments fetched with the page's
   * cookies (a plain HLS stream: amasian.tv); capturing from the player (it plays muted and fast). A save that
   * stopped half way (paused) is not replaced: it continues when the page is opened again.
   */
  const savePlayer = async (tabId: number, opts: { mediaId?: string; title?: string }): Promise<IngestResult> => {
    const frames = [...(mseFrames.get(tabId) ?? new Map<number, number>()).entries()].sort((a, b) => b[1] - a[1]);
    if (frames.length && !drm.has(tabId)) {
      const r = await startPlayerRun(tabId, frames[0]![0], opts);
      if (!r.retry) return r;
      console.warn("[lla] player's lists:", r.error);
    }
    if (await pickHls(tabId)) {
      const r = await startRun(tabId, opts);
      if (r.ok || (r.paused && (r.done ?? 0) > 0)) return r;
      // refused from the first piece: nothing worth continuing later
      if (r.ingestId) await client()?.request("POST", `/downloads/ingest/${r.ingestId}/end`, { body: { ok: false } }).catch(() => undefined);
      console.warn("[lla] the stream's segments:", r.error);
    }
    return startCapture(tabId, opts);
  };
  // Resume: when a page with an unfinished in-page download plays its stream again, continue it automatically
  // (only the missing segments are fetched; the engine kept the rest). Checked once per page load.
  const resumeChecked = new Map<number, string>();
  const maybeResume = async (tabId: number) => {
    const c = client();
    if (!c || drm.has(tabId) || [...runs.values()].some((r) => r.tabId === tabId)) return;
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    if (!tab?.url || resumeChecked.get(tabId) === tab.url) return;
    resumeChecked.set(tabId, tab.url);
    const list = await c.request<{ ingests: { pageUrl?: string; title?: string; done: number; total: number }[] }>("GET", "/downloads/ingest").catch(() => null);
    const u = list?.ingests.find((x) => !(x as { capture?: boolean }).capture && !(x as { player?: boolean }).player && samePage(x.pageUrl, tab.url));
    if (!u) return;
    router.toPanels(panelEvent("ingest.resuming", { done: u.done, total: u.total, title: u.title }), tabId);
    const r = await startRun(tabId, {});
    router.toPanels(panelEvent("ingest.finished", r), tabId);
  };
  router.on("download.ingest", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; mediaId?: string; title?: string; direct?: boolean };
    const opts = { ...(p.mediaId ? { mediaId: p.mediaId } : {}), ...(p.title ? { title: p.title } : {}) };
    // The stream goes through the site's own proxy (often far slower than the video host): the engine fetches it
    // from the host instead, which is also faster than playing it. If that fails the panel asks again with
    // direct: false and the page saves it as below.
    const hls = p.direct === false ? undefined : await pickHls(p.tabId);
    const c = client();
    if (hls && c && proxiedStream(hls.url)) {
      const tab = await chrome.tabs.get(p.tabId).catch(() => undefined);
      try {
        const r = await c.request<{ jobId: string }>("POST", "/downloads", { body: { strategy: "captured", pageUrl: tab?.url ?? "", streamUrl: hls.url, headers: hls.headers ?? {}, quality: "best", ...(p.mediaId ? { mediaId: p.mediaId } : {}) } });
        return { ok: true, jobId: r.jobId, direct: true };
      } catch { /* the engine refused: save it in the page */ }
    }
    // A page whose player uses a MediaSource is saved from the player (works whatever the site does to its
    // stream URLs); otherwise the stream's segments are fetched in the page (or captureStream on DRM).
    if ((mseFrames.get(p.tabId)?.size ?? 0) === 0) return drm.has(p.tabId) ? startCapture(p.tabId, opts) : startRun(p.tabId, opts);
    // An in-page segment download that resumed by itself (it may never finish: sites like this one hand the
    // segments out only to their player) makes way for the capture.
    for (const [token, r] of runs) if (r.tabId === p.tabId && !r.capture && !r.player) { runs.delete(token); r.resolve(stoppedResult(r, "Replaced by saving from the player.")); }
    return savePlayer(p.tabId, opts);
  });
  router.on("ingest.begin", async (m, from) => {
    const r = runFor(m, from); const c = client();
    if (!r || !c) return { ok: false, error: r ? "engine offline" : "forbidden" };
    const p = m.payload as { segments: number; hasInit: boolean; tracks?: unknown[]; key?: unknown; duration?: unknown; sampleAes?: unknown; webm?: unknown };
    // a capture says which stream it is (key) and how long, so a stopped one can be matched and continued
    const capture = r?.capture ? { capture: true, ...(p.webm ? { webm: true } : {}), ...(typeof p.key === "string" ? { key: p.key.slice(0, 300) } : {}), ...(typeof p.duration === "number" && Number.isFinite(p.duration) ? { duration: p.duration } : {}) } : {};
    try {
      const res = await c.request<{ ingestId: string; received?: Record<string, number[]>; tracks?: Record<string, string>; covered?: number[][] }>("POST", "/downloads/ingest", { body: { segments: p.segments, hasInit: p.hasInit, ...capture, ...(Array.isArray(p.tracks) ? { tracks: p.tracks.slice(0, 41) } : {}), ...(p.sampleAes ? { sampleAes: p.sampleAes } : {}), ...(r.player ? { player: true } : {}), pageUrl: r.pageUrl, ...(r.mediaId ? { mediaId: r.mediaId } : {}), ...(r.title ? { title: r.title } : {}) } });
      r.ingestId = res.ingestId;
      return { ok: true, ingestId: res.ingestId, ...(res.received ? { received: res.received } : {}), ...(res.tracks ? { tracks: res.tracks } : {}), ...(res.covered?.length ? { covered: res.covered } : {}) };
    } catch (e) { return { ok: false, error: (e as Error).message }; }
  });
  router.on("ingest.segment", async (m, from) => {
    const r = runFor(m, from); const c = client();
    const p = m.payload as { ingestId: string; index: number; dataB64: string; track?: string };
    if (!r || !c || p.ingestId !== r.ingestId) return { ok: false, error: "forbidden" };
    const track = p.track ?? "v";
    if (!/^(v|a|s\d{1,2})$/.test(track)) return { ok: false, error: "bad track" };
    try { await c.request("POST", `/downloads/ingest/${p.ingestId}/segments/${p.index}?track=${track}`, { body: { dataB64: p.dataB64 } }); return { ok: true }; } catch (e) { return { ok: false, error: (e as Error).message }; }
  });
  router.on("ingest.end", async (m, from) => {
    const r = runFor(m, from); const c = client();
    const p = m.payload as { ingestId: string; ok: boolean };
    if (!r || !c || p.ingestId !== r.ingestId) return null;
    try { return await c.request<{ jobId: string; mediaId: string }>("POST", `/downloads/ingest/${p.ingestId}/end`, { body: { ok: p.ok } }); } catch { return null; }
  });
  router.on("ingest.progress", (m, from) => {
    const r = runFor(m, from);
    const p = m.payload as { done: number; total: number };
    if (r) { r.done = p.done; r.total = p.total; router.toPanels(panelEvent("ingest.progress", m.payload), r.tabId); }
    return { ok: true };
  });
  router.on("ingest.done", (m, from) => {
    const r = runFor(m, from);
    const p = m.payload as IngestResult;
    if (r?.capture && !p.ok && !p.paused) void stopCapture(r, p.error ?? "The capture stopped.");
    else if (r?.player && !p.ok) r.resolve({ ok: false, retry: true, error: p.error ?? "The download stopped." });
    else if (r) r.resolve(p.ok ? p : stoppedResult(r, p.error ?? "The download stopped."));
    return { ok: true };
  });
}
