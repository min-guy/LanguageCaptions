import { toBase64 } from "../../shared/base64.js";
import { CAPTURE_CHANNEL, parseCaptureOut } from "../../download/capture.js";
import { pickStream, runIngest, type SubtitleFile } from "../../download/fetcher.js";
import { documentSubtitles, type ListedSubtitle } from "../../download/pagesubs.js";
import { LISTS_URL, type PlayerLists } from "../../download/playerlists.js";
import type { ContentContext } from "../index.js";

/** 6J strategy 3 (any frame): fetch the stream's segments here — same cookies/origin/referer as the player. */
export default function ingestModule(ctx: ContentContext): void {
  /** Request options matching the player's own requests: cookies, and the browser's default referrer (the frame's
   *  origin cross-site, e.g. "https://flixcloud.cc/", as captured from the player). Sending the full page URL instead
   *  ("unsafe-url") was in use when fetch8.flixcloud.cc refused segment requests with 403 that it served to the player. */
  const reqInit = (headers?: Record<string, string>): RequestInit => ({
    credentials: "include",
    ...(headers ? { headers } : {}),
  });

  /** Inspect a non-OK response for Cloudflare challenge markers or CDN error pages; log diagnostics and return a descriptive error message that flows back through ingest.done.error so we can tell exactly which request failed first (playlist vs init segment vs later segments) and why. */
  async function diagnoseFailure(r: Response, u: string): Promise<string> {
    const { host, path } = where(u);
    const ct = r.headers.get("content-type") || "(none)";
    // Grab a short body snippet only when the response is text-ish or an HTML error page (CDNs return JSON errors, CF returns "Just a moment..." HTML on challenges). Never dump large binary payloads.
    let snippet = "";
    if (/text|json|html/i.test(ct)) { try { snippet = ((await r.clone().text()).slice(0, 180) || "").replace(/\s+/g, " "); } catch { /* body unreadable */ } }
    const isCfChallenge = /just a moment|cf-chl|challenge-platform/i.test(snippet);
    console.error(`[CF DIAG] ${r.status} from ${host}/${path.replace(/^\//, "")} | content-type=${ct}${isCfChallenge ? " | CLOUDFLARE CHALLENGE PAGE: segment fetch hit CF bot-check" : ""}${snippet ? ` | body="${snippet}"` : ""}`);
    if (isCfChallenge) return `${host}:${r.status} Cloudflare challenge page on ${path} — in-page fetch blocked`;
    return `${host}:${r.status} fetching ${path}`;
  }

  /** Host and the last two path parts of a URL (enough to tell playlist, init segment and segments apart). */
  function where(u: string): { host: string; path: string } {
    try { const loc = new URL(u); return { host: loc.hostname, path: loc.pathname.split("/").slice(-2).join("/") || "/" }; } catch { return { host: "?", path: "" }; }
  }

  /** Origins whose CORS answer is `Access-Control-Allow-Origin: *`: the browser withholds any response to a request
   *  sent with cookies, so those hosts are asked without them, as the site's own player does (found on
   *  fetch8.flixcloud.cc: same request, 200 without cookies, "Failed to fetch" with them). */
  const noCookies = new Set<string>();
  const originOf = (u: string) => { try { return new URL(u).origin; } catch { return u; } };

  /** fetch() that, when no response arrives at all (it throws a bare "Failed to fetch"), asks once more without
   *  cookies, and if that fails too names the URL: a network error, or a CORS refusal. */
  async function send(u: string, init: RequestInit): Promise<Response> {
    const origin = originOf(u);
    const bare: RequestInit = { ...init, credentials: "same-origin" };
    if (noCookies.has(origin)) init = bare;
    try { return await fetch(u, init); } catch (first) {
      let e = first;
      if (init.credentials === "include") {
        try {
          const r = await fetch(u, bare);
          noCookies.add(origin);
          console.warn(`[CF DIAG] ${where(u).host} refuses cross-site requests with cookies; fetching from it without them`);
          return r;
        } catch (second) { e = second; }
      }
      const { host, path } = where(u);
      const net = (await ctx.send("net.why", { url: u }).catch(() => null)) as { status?: number; acao?: string; error?: string } | null;
      const seen = net ? [net.status !== undefined ? `HTTP ${net.status}` : "", net.acao ? `allow-origin ${net.acao}` : "", net.error ?? ""].filter(Boolean).join(", ") : "";
      const why = ((e as Error)?.message || String(e)) + (seen ? `; network saw: ${seen}` : "");
      console.error(`[CF DIAG] no response from ${host}/${path} | ${why} | network error, or the browser blocked a cross-site (CORS) response`);
      throw new Error(`${host}: no response fetching ${path} (${why}): network error, or the browser blocked a cross-site response`);
    }
  }

  const fetchText = async (u: string) => { const r = await send(u, reqInit()); if (!r.ok) throw new Error(await diagnoseFailure(r, u)); return r.text(); };

  /** The page's player's own decoded playlists (download/playerlists.ts), once it has loaded them: asked of the
   *  MAIN-world hook every half second for up to `ms`; a player that hasn't started is started (muted). */
  async function playerListsWithin(ms: number): Promise<PlayerLists | null> {
    const until = Date.now() + ms;
    let nudged = false;
    let none = 0; // answers "no hls.js player here": after ~5 s of them, this isn't such a player
    while (Date.now() < until && none < 10) {
      const id = crypto.randomUUID();
      const answer = await new Promise<PlayerLists | "wait" | null>((resolve) => {
        const timer = setTimeout(() => { removeEventListener("message", on); resolve("wait"); }, 1000);
        function on(ev: MessageEvent) {
          const m = parseCaptureOut(ev, window);
          if (m?.type !== "lists" || m.id !== id) return;
          clearTimeout(timer); removeEventListener("message", on); resolve(m.lists);
        }
        addEventListener("message", on);
        window.postMessage({ channel: CAPTURE_CHANNEL, dir: "cmd", type: "lists", id }, "*");
      });
      if (answer && answer !== "wait") return answer;
      if (answer === null) none++;
      const v = document.querySelector("video");
      if (v && !nudged && (v.paused || answer === null)) { nudged = true; v.muted = true; void v.play().catch(() => undefined); }
      await new Promise((r) => setTimeout(r, 500));
    }
    return null;
  }
  /** The page's subtitle files, as the background gathered them from every frame (download/pagesubs.ts), else this
   *  frame's own: the engine keeps the languages you study or read. */
  const subtitleFiles = (listed?: ListedSubtitle[]): SubtitleFile[] => (listed ?? (typeof document === "undefined" ? [] : documentSubtitles(document)))
    .slice(0, 40).map((t) => ({ url: t.url, format: t.format ?? "vtt", ...(t.label ? { name: t.label } : {}), ...(t.lang ? { lang: t.lang } : {}) }));
  ctx.onMessage((type, payload) => {
    if (type === "stream.pick") return pickStream((payload as { urls: string[] }).urls ?? [], fetchText).then((r) => r ?? {});
    if (type === "subs.list") return documentSubtitles(document);
    if (type !== "ingest.run") return undefined;
    const { url, token, fromPlayer, subtitles } = payload as { url?: string; token: string; fromPlayer?: boolean; subtitles?: ListedSubtitle[] };
    if (fromPlayer) {
      // the stream's own playlists are unreadable here (scrambled for the player): take the player's decoded ones
      return playerListsWithin(20_000).then((lists) => {
        if (!lists) return { ok: false, error: "The player didn't list its video (not hls.js, or it never started)." };
        const lookup = (u: string) => (u === LISTS_URL ? lists.master : lists.playlists[u]);
        run(LISTS_URL, token, async (u) => lookup(u) ?? fetchText(u), subtitleFiles(subtitles), 8); // the video hosts take 8 at once well
        return { ok: true };
      });
    }
    if (!url) return { ok: false, error: "no stream" };
    run(url, token, fetchText, subtitleFiles(subtitles));
    return { ok: true };
  });

  function run(url: string, token: string, text: (u: string) => Promise<string>, files?: SubtitleFile[], parallel = 4): void {
    void runIngest(url, {
      ...(files?.length ? { files } : {}),
      fetchText: text,
      fetchBytes: async (u, range) => {
        const r = await send(u, reqInit(range ? { Range: `bytes=${range.offset}-${range.offset + range.length - 1}` } : undefined));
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
    }, parallel)
      .then((r) => ctx.send("ingest.done", { token, ok: true, ...r }))
      .catch((e: Error) => ctx.send("ingest.done", { token, ok: false, error: e.message }));
  }
}
