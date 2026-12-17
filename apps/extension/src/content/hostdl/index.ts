import { hostDownloadPage, isSiteDownloadControl, runDownloadSteps, runSiteDownload, type Clickable, type Control } from "../../download/hostdl.js";
import type { ContentContext } from "../index.js";

/**
 * Really visible: on screen with a size, not hidden by style, not inside aria-hidden/inert/hidden. Sites hide bot
 * traps in the page (2026-12-16: tsukuyomi.tv's invisible `/__hp/admin-panel`, `/__hp/.env` … links): those are
 * never listed, so never pressed.
 */
function visible(e: HTMLElement): boolean {
  const r = e.getBoundingClientRect();
  if (r.width < 4 || r.height < 4) return false;
  const cs = getComputedStyle(e);
  if (cs.visibility !== "visible" || cs.display === "none" || Number(cs.opacity) < 0.1) return false;
  return !e.closest("[aria-hidden=true], [inert], [hidden]");
}

const label = (e: HTMLElement) =>
  ((e as HTMLInputElement).value || e.innerText || e.getAttribute("aria-label") || e.getAttribute("title") || "").replace(/\s+/g, " ").trim();

/** Visible, clickable controls with their label (text, value, aria-label or title). */
function pageControls(doc: Document): Control[] {
  const els = doc.querySelectorAll<HTMLElement>("button, a[href], [role=button], input[type=button], input[type=submit]");
  return [...els].filter(visible).map((e) => ({
    key: e,
    text: label(e),
    href: e instanceof HTMLAnchorElement ? e.getAttribute("href") ?? undefined : undefined,
    inDialog: !!e.closest("[role=dialog], dialog, [aria-modal=true]"),
    enabled: !(e as HTMLButtonElement).disabled && e.getAttribute("aria-disabled") !== "true",
    click: () => e.click(),
  }));
}
const pageButtons = (doc: Document): Clickable[] => pageControls(doc);

/**
 * Two ways a page can hand over its video file:
 *  - a host's download page (`/e/<code>` player → `/d/<code>` page): any frame showing such a player offers it;
 *    in the window the extension opened for that page (top frame only) the host's buttons are pressed in order;
 *  - the site's own Download button on the page being watched (any site): a frame showing one offers it, and
 *    presses it (and the dialog's confirm button) when the background asks.
 */
export default function hostDownload(ctx: ContentContext): void {
  if (hostDownloadPage(location.href)) void ctx.send("hostdl.offer", {});
  watchForSiteButton(ctx);
  ctx.onMessage((type) => {
    if (type !== "hostdl.runButton") return undefined;
    void runSiteDownload({
      find: () => pageControls(document),
      pageUrl: location.href,
      sleep: (ms) => new Promise((ok) => setTimeout(ok, ms)),
      now: () => Date.now(),
      onStep: (name) => void ctx.send("hostdl.step", { name }),
    }).then((res) => ctx.send("hostdl.clicked", res));
    return { ok: true };
  });
  if (window !== window.top) return;
  void ctx.send("hostdl.role", {}).then(async (r) => {
    if (!(r as { run?: boolean } | undefined)?.run) return;
    const res = await runDownloadSteps({
      find: () => pageButtons(document),
      sleep: (ms) => new Promise((ok) => setTimeout(ok, ms)),
      now: () => Date.now(),
      onStep: (name) => void ctx.send("hostdl.step", { name }),
    });
    void ctx.send("hostdl.clicked", res);
  });
}

/** Offer the site's download button once it shows (players often add it after the stream loads). */
function watchForSiteButton(ctx: ContentContext): void {
  let offered = "";
  let timer: ReturnType<typeof setTimeout> | undefined;
  const scan = () => {
    timer = undefined;
    const c = pageControls(document).find((x) => x.enabled && !x.inDialog && isSiteDownloadControl(x, location.href));
    const key = c ? `${location.href} ${c.text}` : "";
    if (c && key !== offered) {
      offered = key;
      void ctx.send("hostdl.offer", { kind: "button", label: c.text });
    }
  };
  const later = () => { timer ??= setTimeout(scan, 1500); };
  later();
  new MutationObserver(later).observe(document.documentElement, { childList: true, subtree: true, attributes: true, attributeFilter: ["class", "style", "hidden", "disabled"] });
}
