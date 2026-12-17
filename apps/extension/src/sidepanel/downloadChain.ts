/**
 * The Download button tries every way of saving a video, easiest first, until one works:
 *
 * 1. original — the video host hands out the uploader's file (FlixCloud: engine app/media/hosts.py). Best quality,
 *    one request, no page.
 * 2. engine — the engine downloads it: yt-dlp on the page (sites it knows), the stream the browser played (the
 *    site's proxy unwrapped to the video host first), then ffmpeg with the browser's headers.
 * 3. button — the site's own Download button, or the host's download page (buttons pressed, its wait waited out,
 *    ads and pop-ups blocked); the browser's download is moved into the library.
 * 4. inBrowser — inside the page: the player's own lists, a capture from the player, or the stream's segments
 *    fetched with the page's cookies. Needs the tab to stay open.
 *
 * The In-browser button runs step 4 alone.
 */

export type Method = "original" | "engine" | "button" | "inBrowser";

export const METHOD_LABEL: Record<Method, string> = {
  original: "the host's original file",
  engine: "a direct download",
  button: "the site's download button",
  inBrowser: "saving in the page",
};

/** What the page offers (hostdl.available): a host download page or the site's own button. */
export interface HostOffer { host: string; kind?: "page" | "button"; verified?: boolean }

/** Hosts whose download page the engine reads directly (engine app/media/hosts.py). */
const ORIGINAL_FILE_HOSTS = new Set(["FlixCloud"]);

export function methodsFor(offer: HostOffer | null): Method[] {
  const original = !!offer && offer.kind !== "button" && ORIGINAL_FILE_HOSTS.has(offer.host);
  return [
    ...(original ? (["original"] as const) : []),
    "engine",
    ...(offer && !original ? (["button"] as const) : []),
    "inBrowser",
  ];
}

/**
 * How one method went. "job": the engine took it (it may still fail, then the next method runs). "stop": no
 * other method can help (DRM) or the user has to act (a paused in-page save continues when the page is opened again).
 */
export type Outcome = { kind: "job"; jobId: string } | { kind: "failed"; error: string } | { kind: "stop"; error: string };

export interface ChainDeps {
  run(m: Method): Promise<Outcome>;
  /** Resolves when the engine job is done (ok) or failed (its error). */
  waitJob(jobId: string): Promise<{ ok: boolean; error?: string }>;
  onMethod?(m: Method, index: number, count: number): void;
}

export type ChainResult = { ok: true; method: Method; jobId: string } | { ok: false; error: string; tried: { method: Method; error: string }[] };

export async function runChain(methods: Method[], d: ChainDeps): Promise<ChainResult> {
  const tried: { method: Method; error: string }[] = [];
  for (const [i, m] of methods.entries()) {
    d.onMethod?.(m, i, methods.length);
    let o: Outcome;
    try { o = await d.run(m); } catch (e) { o = { kind: "failed", error: (e as Error).message || String(e) }; }
    if (o.kind === "stop") return { ok: false, error: o.error, tried: [...tried, { method: m, error: o.error }] };
    if (o.kind === "failed") { tried.push({ method: m, error: o.error }); continue; }
    const r = await d.waitJob(o.jobId);
    if (r.ok) return { ok: true, method: m, jobId: o.jobId };
    tried.push({ method: m, error: r.error ?? "failed" });
  }
  return { ok: false, tried, error: summary(tried) };
}

/** "Every way failed" with each way's reason, shortest first-hand wording. */
export function summary(tried: { method: Method; error: string }[]): string {
  if (!tried.length) return "Nothing could save this video.";
  if (tried.length === 1) return tried[0]!.error;
  return `Every way failed: ${tried.map((t) => `${METHOD_LABEL[t.method]}: ${t.error.replace(/\.$/, "")}`).join("; ")}.`;
}
