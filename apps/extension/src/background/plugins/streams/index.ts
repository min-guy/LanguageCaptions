import { isYouTube } from "@lla/adapter-youtube";
import type { BackgroundContext } from "../../context.js";

/**
 * 6J: remember stream requests (HLS/DASH manifests, progressive video) per tab together with the request
 * headers the site needs (Referer/Origin/Cookie/UA, E9), for "Save for offline" strategy 2; and DRM pages
 * (EME use reported by the MAIN world), where download is disabled.
 */
export interface StreamCandidate { url: string; kind: "hls" | "dash" | "file"; headers: Record<string, string>; at: number }

const KEEP = new Set(["referer", "origin", "cookie", "user-agent", "authorization"]);

export function streamKind(url: string): StreamCandidate["kind"] | null {
  const path = url.split(/[?#]/)[0]!.toLowerCase();
  if (path.endsWith(".m3u8")) return "hls";
  if (path.endsWith(".mpd")) return "dash";
  if (/\.(mp4|webm|mkv|m4v)$/.test(path)) return "file";
  return null;
}

/** Best first: master playlists over media playlists, manifests over files, newest first. */
export function rankCandidates(list: StreamCandidate[]): StreamCandidate[] {
  const score = (c: StreamCandidate) => (c.kind === "file" ? 0 : 2) + (/master|playlist|index|manifest/i.test(c.url) ? 1 : 0) - (/(chunk|seg|frag|audio|subtitle|_\d{3,4}p)/i.test(c.url) ? 1 : 0);
  return [...list].sort((a, b) => score(b) - score(a) || b.at - a.at);
}

export function setup({ router }: BackgroundContext): void {
  const byTab = new Map<number, StreamCandidate[]>();
  const drm = new Set<number>();
  chrome.webRequest?.onBeforeSendHeaders?.addListener((d) => {
    if (d.tabId < 0) return;
    const kind = streamKind(d.url);
    if (!kind) return;
    const headers: Record<string, string> = {};
    for (const h of d.requestHeaders ?? []) if (h.value && KEEP.has(h.name.toLowerCase())) headers[h.name] = h.value;
    const list = (byTab.get(d.tabId) ?? []).filter((c) => c.url !== d.url);
    list.push({ url: d.url, kind, headers, at: Date.now() });
    byTab.set(d.tabId, list.slice(-30));
  }, { urls: ["<all_urls>"], types: ["xmlhttprequest", "media", "other"] }, ["requestHeaders", "extraHeaders"]);
  chrome.webNavigation?.onCommitted?.addListener((d) => { if (d.frameId === 0) { byTab.delete(d.tabId); drm.delete(d.tabId); } });
  chrome.tabs?.onRemoved?.addListener((t) => { byTab.delete(t); drm.delete(t); });

  router.on("page.drm", (_m, from) => { if (from.kind === "frame" && from.tabId !== undefined) drm.add(from.tabId); return { ok: true }; });
  router.on("download.plan", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId: number }).tabId;
    const tab = await chrome.tabs.get(tabId).catch(() => undefined);
    const pageUrl = tab?.url ?? "";
    if (drm.has(tabId)) return { ok: false, drm: true, error: "This video is DRM-protected; it can't be saved." };
    if (isYouTube(pageUrl)) return { ok: true, strategy: "url", pageUrl };
    const best = rankCandidates(byTab.get(tabId) ?? [])[0];
    if (!best) return { ok: true, strategy: "url", pageUrl }; // let yt-dlp try the page itself
    return { ok: true, strategy: "captured", pageUrl, streamUrl: best.url, headers: best.headers };
  });
}
