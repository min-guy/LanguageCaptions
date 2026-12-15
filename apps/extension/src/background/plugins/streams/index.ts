import { isYouTube } from "@lla/adapter-youtube";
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

interface IngestRun { tabId: number; frameId: number; pageUrl: string; mediaId?: string; title?: string; ingestId?: string; done?: number; total?: number; resolve(r: IngestResult): void }
export interface IngestResult { ok: boolean; jobId?: string; mediaId?: string; error?: string; paused?: boolean }

/** The same page, for resuming: the fragment never matters. */
export const samePage = (a: string | undefined, b: string | undefined): boolean => !!a && !!b && a.split("#")[0] === b.split("#")[0];

const pct = (r: IngestRun) => (r.total ? ` at ${Math.floor((100 * (r.done ?? 0)) / r.total)}%` : "");
/** A run that stopped after the engine-side download existed is paused, not lost. */
export function stoppedResult(r: Pick<IngestRun, "ingestId" | "done" | "total">, why: string): IngestResult {
  return r.ingestId
    ? { ok: false, paused: true, error: `${why} Paused${pct(r as IngestRun)}: open this page again and play the video to continue.` }
    : { ok: false, error: why };
}

export function setup({ router, engine }: BackgroundContext): void {
  const byTab = new Map<number, StreamCandidate[]>();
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
    pending.set(d.requestId, { tabId: d.tabId, url: d.url, headers, frameId: d.frameId });
    if (pending.size > 500) pending.delete(pending.keys().next().value!);
  }, filter, ["requestHeaders", "extraHeaders"]);
  chrome.webRequest?.onHeadersReceived?.addListener((d) => {
    const p = pending.get(d.requestId);
    pending.delete(d.requestId);
    if (!p) return;
    const kind = kindFromContentType(d.responseHeaders?.find((h) => h.name.toLowerCase() === "content-type")?.value);
    if (kind) remember(p.tabId, p.url, kind, p.headers, p.frameId);
  }, filter, ["responseHeaders"]);
  chrome.webRequest?.onErrorOccurred?.addListener((d) => { pending.delete(d.requestId); }, filter);
  chrome.webNavigation?.onCommitted?.addListener((d) => { if (d.frameId === 0) { byTab.delete(d.tabId); drm.delete(d.tabId); resumeChecked.delete(d.tabId); stopRuns(d.tabId, "The page was left."); } });
  chrome.tabs?.onRemoved?.addListener((t) => { byTab.delete(t); drm.delete(t); resumeChecked.delete(t); stopRuns(t, "The tab was closed."); });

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
  router.on("download.plan", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId: number }).tabId;
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    const pageUrl = tab?.url ?? "";
    if (drm.has(tabId)) return { ok: false, drm: true, error: "This video is DRM-protected; it can't be saved." };
    if (isYouTube(pageUrl)) return { ok: true, strategy: "url", pageUrl };
    let best = rankCandidates(byTab.get(tabId) ?? [])[0];
    if (best?.kind === "hls") best = (await pickHls(tabId)) ?? best;
    if (!best) return { ok: true, strategy: "url", pageUrl }; // let yt-dlp try the page itself
    return { ok: true, strategy: "captured", pageUrl, streamUrl: best.url, headers: best.headers };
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
    if ([...runs.values()].some((r) => r.tabId === tabId)) return { ok: false, error: "This page is already being saved." };
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    const token = crypto.randomUUID();
    const title = opts.title ?? tab?.title;
    const done = new Promise<IngestResult>((resolve) => runs.set(token, { tabId, frameId: hls.frameId ?? 0, pageUrl: tab?.url ?? "", ...(opts.mediaId ? { mediaId: opts.mediaId } : {}), ...(title ? { title } : {}), resolve }));
    const started = (await router.handle(env("ingest.run", { url: hls.url, token }, { kind: "frame", tabId, frameId: hls.frameId ?? 0 }), { kind: "background" }).catch(() => null)) as { ok?: boolean } | null;
    if (!started?.ok) { runs.delete(token); return { ok: false, error: "The video's frame didn't answer (reload the page?)" }; }
    const r = await done;
    runs.delete(token);
    return r;
  };
  const stopRuns = (tabId: number, why: string) => {
    for (const [token, r] of runs) if (r.tabId === tabId) { runs.delete(token); r.resolve(stoppedResult(r, why)); }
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
    const u = list?.ingests.find((x) => samePage(x.pageUrl, tab.url));
    if (!u) return;
    router.toPanels(panelEvent("ingest.resuming", { done: u.done, total: u.total, title: u.title }), tabId);
    const r = await startRun(tabId, {});
    router.toPanels(panelEvent("ingest.finished", r), tabId);
  };
  router.on("download.ingest", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; mediaId?: string; title?: string };
    return startRun(p.tabId, { ...(p.mediaId ? { mediaId: p.mediaId } : {}), ...(p.title ? { title: p.title } : {}) });
  });
  router.on("ingest.begin", async (m, from) => {
    const r = runFor(m, from); const c = client();
    if (!r || !c) return { ok: false, error: r ? "engine offline" : "forbidden" };
    const p = m.payload as { segments: number; hasInit: boolean; tracks?: unknown[] };
    try {
      const res = await c.request<{ ingestId: string; received?: Record<string, number[]>; tracks?: Record<string, string> }>("POST", "/downloads/ingest", { body: { segments: p.segments, hasInit: p.hasInit, ...(Array.isArray(p.tracks) ? { tracks: p.tracks.slice(0, 13) } : {}), pageUrl: r.pageUrl, ...(r.mediaId ? { mediaId: r.mediaId } : {}), ...(r.title ? { title: r.title } : {}) } });
      r.ingestId = res.ingestId;
      return { ok: true, ingestId: res.ingestId, ...(res.received ? { received: res.received } : {}), ...(res.tracks ? { tracks: res.tracks } : {}) };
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
    if (r) r.resolve(p.ok ? p : stoppedResult(r, p.error ?? "The download stopped."));
    return { ok: true };
  });
}
