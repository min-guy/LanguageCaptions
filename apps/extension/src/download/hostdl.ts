/**
 * Saving through a video host's own download page. Many file hosts play a video in an embed (`/e/<code>`) and
 * offer the same file on a download page (`/d/<code>`) where the user clicks "Get Download Link", waits for the
 * host to prepare the file, then clicks "Download File". The extension opens that page in a background tab with
 * third-party scripts blocked (no pop-unders) and presses the host's buttons in order, waiting for each to appear.
 */

export interface HostPage { host: string; page: string; verified: boolean }

interface HostRule { name: string; host: RegExp; embed: RegExp; page: (code: string, u: URL) => string }

/** Hosts whose download page was checked by hand (2026-12-16: flixcloud.cc /e/<code> → /d/<code>). */
const RULES: HostRule[] = [
  { name: "FlixCloud", host: /(^|\.)flixcloud\.cc$/, embed: /^\/e\/([A-Za-z0-9]{6,32})\/?$/, page: (c, u) => `${u.origin}/d/${c}` },
];

/** Generic guess for other hosts using the same convention; tried, and reported clearly when there's no such page. */
const GENERIC_EMBED = /^\/e\/([A-Za-z0-9]{6,32})\/?$/;

/** The download page for a player frame's URL, or null when the frame isn't a known/likely host embed. */
export function hostDownloadPage(href: string): HostPage | null {
  let u: URL;
  try { u = new URL(href); } catch { return null; }
  if (u.protocol !== "https:") return null;
  for (const r of RULES) {
    const m = r.host.test(u.hostname) ? r.embed.exec(u.pathname) : null;
    if (m) return { host: r.name, page: r.page(m[1]!, u), verified: true };
  }
  const g = GENERIC_EMBED.exec(u.pathname);
  return g ? { host: u.hostname, page: `${u.origin}/d/${g[1]}`, verified: false } : null;
}

/** The buttons a host's download page shows, in the order they are pressed. */
export const STEPS: { name: string; label: RegExp }[] = [
  { name: "get link", label: /^(get|generate|create)( the)? download link$/i },
  { name: "download", label: /^download( file| now| video)?$/i },
];

export interface Clickable { text: string; enabled: boolean; click(): void }

export interface StepDeps {
  /** The page's visible buttons and links, read fresh on every call. */
  find(): Clickable[];
  sleep(ms: number): Promise<void>;
  now(): number;
  onStep?(name: string): void;
}

export type StepResult = { ok: true; clicked: string[] } | { ok: false; error: string; clicked: string[] };

/**
 * Press the host's buttons in order. THE WAIT: after "Get Download Link" the host prepares the file and shows a
 * countdown ("Please wait 6s"); its "Download File" button only appears, or only becomes enabled, when that is
 * over. This loop does not skip or shorten it: it re-reads the page every `pollMs` and presses the next button
 * only once the host itself shows it enabled, giving up after `timeoutMs`.
 */
export async function runDownloadSteps(d: StepDeps, timeoutMs = 180_000, pollMs = 500, retryMs = 5000): Promise<StepResult> {
  const clicked: string[] = [];
  const start = d.now();
  let lastLinkClick = -Infinity;
  let seen = "";
  while (d.now() - start < timeoutMs) {
    const all = d.find();
    seen = all.filter((b) => b.text).map((b) => `"${b.text}"${b.enabled ? "" : " (disabled)"}`).join(", ").slice(0, 200);
    const buttons = all.filter((b) => b.enabled);
    const at = (s: number) => buttons.find((b) => STEPS[s]!.label.test(b.text));
    const dl = at(1);
    if (dl) { // the host shows Download enabled: its wait is over (or it never had one)
      dl.click();
      clicked.push("download");
      d.onStep?.("download");
      return { ok: true, clicked };
    }
    const link = at(0);
    // Still showing "Get Download Link": press it, and again if an earlier press had no visible effect.
    if (link && d.now() - lastLinkClick >= retryMs) {
      link.click();
      lastLinkClick = d.now();
      clicked.push("get link");
      d.onStep?.("get link");
    }
    await d.sleep(pollMs);
  }
  const what = seen ? ` The page showed: ${seen}.` : " The page showed no buttons.";
  return { ok: false, clicked, error: (clicked.length ? "The host never showed an enabled Download button." : "This host's page has no download button the app recognises.") + what };
}

const VIDEO_EXT = /\.(mkv|mp4|m4v|webm|mov|avi|ts)$/i;

/** Only video files from the host's page are taken into the library; anything else is cancelled. */
export function isVideoDownload(item: { filename?: string; mime?: string }): boolean {
  return (item.mime ?? "").startsWith("video/") || VIDEO_EXT.test(item.filename ?? "") || item.mime === "application/x-matroska";
}

/** Whether a download came from the host (same site as its download page): by URL, final URL or referrer. */
export function fromHost(page: string, item: { url?: string; finalUrl?: string; referrer?: string }): boolean {
  const site = (h: string) => h.split(".").slice(-2).join(".");
  let want: string;
  try { want = site(new URL(page).hostname); } catch { return false; }
  return [item.url, item.finalUrl, item.referrer].some((x) => {
    if (!x) return false;
    try { return site(new URL(x.replace(/^blob:/, "")).hostname) === want; } catch { return false; }
  });
}

// ---------------------------------------------------------------- a site's own Download button (any site)

/**
 * A site's own download button on the watch page (2026-12-16: tsukuyomi.tv's "Download episode" icon opens a dialog
 * with a source and quality and a "Download" button). Named exactly like a download control of this video, not an
 * advert: "Download our app", "Download VPN", links to other sites or to programs are never pressed. Hidden
 * controls (bot traps such as tsukuyomi.tv's invisible `/__hp/…` links) never reach this code: the content script
 * only lists what is visible.
 */
export const SITE_BUTTON = /^\s*download(\s+(this\s+)?(episode|video|file|movie|mp4))?\s*$/i;
/** The confirm button of the dialog the site opens after it. */
export const CONFIRM_BUTTON = /^\s*(download|start download|download (episode|video|file)|save|save video)\s*$/i;
const AD_WORDS = /\b(apps?|apk|extensions?|vpn|browser|software|install(er)?|torrent|client|game|chrome|firefox|windows|android|ios|mac)\b/i;
const PROGRAM = /\.(exe|msi|apk|dmg|pkg|crx|xpi|bat|scr|zip|rar|7z)(\?|#|$)/i;

export interface Control extends Clickable {
  /** Identity of the element (so the opener is never taken for the dialog's confirm button). */
  key: unknown;
  href?: string | undefined;
  /** Inside a dialog / modal. */
  inDialog: boolean;
}

const site = (h: string) => h.replace(/^www\./, "").split(".").slice(-2).join(".");

/** Whether a visible control is this page's own download button (not an advert, not a link elsewhere). */
export function isSiteDownloadControl(c: { text: string; href?: string | undefined }, pageUrl: string): boolean {
  if (!SITE_BUTTON.test(c.text) || AD_WORDS.test(c.text)) return false;
  const href = c.href?.trim();
  if (!href || href === "#" || /^javascript:/i.test(href)) return true;
  if (PROGRAM.test(href)) return false;
  if (/^(blob|data):/i.test(href)) return true;
  try { return site(new URL(href, pageUrl).hostname) === site(new URL(pageUrl).hostname); } catch { return false; }
}

export interface SiteDeps extends Omit<StepDeps, "find"> { find(): Control[]; pageUrl: string }

/**
 * Press the site's download button, then the confirm button of the dialog it opens (keeping the site's own
 * choices of source and quality). A confirm button that is shown but disabled (the site is preparing the file) is
 * waited for, never forced. When no dialog appears the first press is taken to have started the download itself;
 * the background then waits for the file and says so if none comes.
 */
export async function runSiteDownload(d: SiteDeps, openTimeoutMs = 20_000, confirmWaitMs = 8_000, preparingMs = 120_000, pollMs = 300): Promise<StepResult> {
  const clicked: string[] = [];
  const start = d.now();
  const describe = (all: Control[]) => all.filter((b) => b.text).map((b) => `"${b.text}"${b.enabled ? "" : " (disabled)"}`).join(", ").slice(0, 200);
  let opener: Control | undefined;
  let seen = "";
  while (!opener && d.now() - start < openTimeoutMs) {
    const all = d.find();
    seen = describe(all);
    opener = all.find((c) => c.enabled && !c.inDialog && isSiteDownloadControl(c, d.pageUrl));
    if (!opener) await d.sleep(pollMs);
  }
  if (!opener) return { ok: false, clicked, error: `This page has no download button the app recognises.${seen ? ` The page showed: ${seen}.` : ""}` };
  const before = new Set(d.find().map((c) => c.key));
  opener.click();
  clicked.push("open");
  d.onStep?.("open");
  const t0 = d.now();
  let preparing = false;
  while (d.now() - t0 < (preparing ? preparingMs : confirmWaitMs)) {
    await d.sleep(pollMs);
    const fresh = d.find().filter((c) => c.key !== opener.key && (c.inDialog || !before.has(c.key)) && CONFIRM_BUTTON.test(c.text) && !AD_WORDS.test(c.text));
    const ready = fresh.find((c) => c.enabled);
    if (ready) {
      ready.click();
      clicked.push("confirm");
      d.onStep?.("confirm");
      return { ok: true, clicked };
    }
    if (fresh.length) preparing = true; // shown but disabled: the site is getting the file ready
  }
  if (preparing) return { ok: false, clicked, error: "The site's download dialog never enabled its Download button." };
  return { ok: true, clicked }; // no dialog: the button itself started the download
}
