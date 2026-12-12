import { classify, langFromUrl, maybeInteresting } from "./classify.js";
import { dashSubtitleRenditions, hlsSubtitleRenditions } from "./manifests.js";

/**
 * 6J "test corpus mode": what the extension saw on one page (subtitle/manifest responses), saved as a fixture
 * bundle and replayed offline in adapter tests (`fixtures/sites/*.json`).
 */
export interface CorpusRequest { url: string; contentType?: string; body: string }
export interface CorpusBundle {
  version: 1;
  site: string;
  pageUrl: string;
  capturedAt: string;
  requests: CorpusRequest[];
  /** What a replay must find (written by hand or from the live run). */
  expect?: { subtitles?: { format: string; lang?: string }[]; renditions?: number };
}

export interface ReplayResult {
  subtitles: { url: string; format: string; lang?: string }[];
  renditions: { url: string; lang?: string }[];
}

/** Feed a bundle through the same classification the capture hook uses. */
export function replayBundle(b: CorpusBundle): ReplayResult {
  const out: ReplayResult = { subtitles: [], renditions: [] };
  for (const r of b.requests) {
    if (!maybeInteresting(r.url, r.contentType ?? "")) continue;
    const c = classify(r.url, r.contentType ?? "", r.body);
    if (c.kind === "subtitle") {
      const lang = langFromUrl(r.url);
      out.subtitles.push({ url: r.url, format: c.format, ...(lang ? { lang } : {}) });
    } else if (c.kind === "manifest") {
      const rs = c.manifest === "hls" ? hlsSubtitleRenditions(r.body, r.url) : dashSubtitleRenditions(r.body, r.url);
      for (const x of rs) out.renditions.push({ url: x.url, ...(x.lang ? { lang: x.lang } : {}) });
    }
  }
  return out;
}

/** Recorder used by the background in corpus mode (bounded per tab). */
export class CorpusRecorder {
  private byTab = new Map<number, CorpusRequest[]>();
  add(tabId: number, r: CorpusRequest): void {
    const list = this.byTab.get(tabId) ?? [];
    if (list.length >= 200 || list.some((x) => x.url === r.url)) return;
    list.push({ url: r.url, ...(r.contentType ? { contentType: r.contentType } : {}), body: r.body.slice(0, 2_000_000) });
    this.byTab.set(tabId, list);
  }
  bundle(tabId: number, pageUrl: string): CorpusBundle {
    let site = "unknown";
    try { site = new URL(pageUrl).hostname; } catch { /* keep */ }
    return { version: 1, site, pageUrl, capturedAt: new Date().toISOString(), requests: this.byTab.get(tabId) ?? [] };
  }
  clear(tabId: number): void { this.byTab.delete(tabId); }
}
