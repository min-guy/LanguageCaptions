import { toBase64 } from "../../shared/base64.js";
import { pickStream, runIngest } from "../../download/fetcher.js";
import type { ContentContext } from "../index.js";

/** 6J strategy 3 (any frame): fetch the stream's segments here — same cookies/origin/referer as the player. */
export default function ingestModule(ctx: ContentContext): void {
  /** Request options matching the player's own requests. The browser sets Sec-Fetch-* itself; the Referer should be the page
   *  that started playback (full URL including search params), which CF may check against the player's origin. `Referer` is a
   *  forbidden header name (fetch silently drops it from `headers`), so it is set with `referrer` + `referrerPolicy` instead:
   *  "unsafe-url" sends the full URL also cross-origin (the default policy would cut it to the origin). */
  const reqInit = (headers?: Record<string, string>): RequestInit => ({
    credentials: "include",
    referrer: window.location.href,
    referrerPolicy: "unsafe-url",
    ...(headers ? { headers } : {}),
  });

  /** Inspect a non-OK response for Cloudflare challenge markers or CDN error pages; log diagnostics and return a descriptive error message that flows back through ingest.done.error so we can tell exactly which request failed first (playlist vs init segment vs later segments) and why. */
  async function diagnoseFailure(r: Response, u: string): Promise<string> {
    let host = "?", path = "";
    try { const loc = new URL(u); host = loc.hostname; path = loc.pathname.split("/").slice(-2).join("/") || "/"; } catch { /* keep "?" */ }
    const ct = r.headers.get("content-type") || "(none)";
    // Grab a short body snippet only when the response is text-ish or an HTML error page (CDNs return JSON errors, CF returns "Just a moment..." HTML on challenges). Never dump large binary payloads.
    let snippet = "";
    if (/text|json|html/i.test(ct)) { try { snippet = ((await r.clone().text()).slice(0, 180) || "").replace(/\s+/g, " "); } catch { /* body unreadable */ } }
    const isCfChallenge = /just a moment|cf-chl|challenge-platform/i.test(snippet);
    console.error(`[CF DIAG] ${r.status} from ${host}/${path.replace(/^\//, "")} | content-type=${ct}${isCfChallenge ? " | CLOUDFLARE CHALLENGE PAGE: segment fetch hit CF bot-check" : ""}${snippet ? ` | body="${snippet}"` : ""}`);
    if (isCfChallenge) return `${host}:${r.status} Cloudflare challenge page on ${path} — in-page fetch blocked`;
    return `${host}:${r.status} fetching ${path}`;
  }

  const fetchText = async (u: string) => { const r = await fetch(u, reqInit()); if (!r.ok) throw new Error(await diagnoseFailure(r, u)); return r.text(); };
  ctx.onMessage((type, payload) => {
    if (type === "stream.pick") return pickStream((payload as { urls: string[] }).urls ?? [], fetchText).then((r) => r ?? {});
    if (type !== "ingest.run") return undefined;
    const { url, token } = payload as { url: string; token: string };
    void runIngest(url, {
      fetchText,
      fetchBytes: async (u, range) => {
        const r = await fetch(u, reqInit(range ? { Range: `bytes=${range.offset}-${range.offset + range.length - 1}` } : undefined));
        if (!r.ok) throw new Error(await diagnoseFailure(r, u));
        return r.arrayBuffer();
      },
      begin: async (info) => {
        const r = (await ctx.send("ingest.begin", { token, ...info })) as { ok: boolean; ingestId?: string; received?: Record<string, number[]>; tracks?: Record<string, string>; error?: string };
        if (!r?.ok || !r.ingestId) throw new Error(r?.error ?? "engine unavailable");
        return { ingestId: r.ingestId, ...(r.received ? { received: r.received } : {}), ...(r.tracks ? { tracks: r.tracks } : {}) };
      },
      put: async (id, index, data, track) => {
        const r = (await ctx.send("ingest.segment", { token, ingestId: id, index, dataB64: toBase64(data), ...(track ? { track } : {}) })) as { ok: boolean; error?: string };
        if (!r?.ok) throw new Error(r?.error ?? "segment upload failed");
      },
      end: async (id, ok) => (await ctx.send("ingest.end", { token, ingestId: id, ok })) as { jobId: string; mediaId: string } | null,
      progress: (done, total) => void ctx.send("ingest.progress", { token, done, total }),
    })
      .then((r) => ctx.send("ingest.done", { token, ok: true, ...r }))
      .catch((e: Error) => ctx.send("ingest.done", { token, ok: false, error: e.message }));
    return { ok: true };
  });
}
