import { siteFor } from "@lla/adapter-official";
import type { ContentContext } from "../content/index.js";

/**
 * 6H study layout (top frame): browser-window fullscreen (done by the background), the video (or the iframe
 * holding it) fills the left side, and the extension's panel is docked on the right in a shadow-DOM host.
 * Known sites may provide their own target via `SITE_TARGETS`. Esc or the hotkey again restores the page.
 */
const PANEL_W = 420;
const SITE_TARGETS: Record<string, string> = {
  "www.youtube.com": "#movie_player",
};

export function pickTarget(doc: Document = document): HTMLElement | null {
  const site = SITE_TARGETS[location.hostname] ?? siteFor(location.href)?.player;
  if (site) { const el = doc.querySelector<HTMLElement>(site); if (el) return el; }
  let best: HTMLElement | null = null;
  let area = 0;
  for (const el of Array.from(doc.querySelectorAll<HTMLElement>("video, iframe"))) {
    const r = el.getBoundingClientRect();
    if (r.width * r.height > area && r.width > 200 && r.height > 110) { best = el; area = r.width * r.height; }
  }
  if (best?.tagName === "VIDEO") {
    // grow to the player wrapper that has (about) the same box, so player controls stay usable
    let el: HTMLElement = best;
    const r0 = best.getBoundingClientRect();
    while (el.parentElement && el.parentElement !== doc.body) {
      const r = el.parentElement.getBoundingClientRect();
      if (Math.abs(r.width - r0.width) > 8 || Math.abs(r.height - r0.height) > 60) break;
      el = el.parentElement;
    }
    return el;
  }
  return best;
}

export default function layoutModule(ctx: ContentContext): void {
  if (window !== window.top) return;
  let active: { el: HTMLElement; style: string; host: HTMLElement; overflow: string } | null = null;

  const enter = () => {
    const el = pickTarget();
    if (!el) return { ok: false, error: "no video found" };
    const host = document.createElement("div");
    host.setAttribute("data-lla-layout", "");
    Object.assign(host.style, { position: "fixed", top: "0", right: "0", width: `${PANEL_W}px`, height: "100vh", zIndex: "2147483647", background: "#111" });
    const root = host.attachShadow({ mode: "closed" });
    const frame = document.createElement("iframe");
    frame.src = chrome.runtime.getURL("sidepanel.html");
    frame.allow = "clipboard-write";
    Object.assign(frame.style, { border: "0", width: "100%", height: "100%" });
    root.append(frame);
    document.documentElement.append(host);
    active = { el, style: el.getAttribute("style") ?? "", host, overflow: document.documentElement.style.overflow };
    el.style.cssText += `;position:fixed!important;left:0!important;top:0!important;width:calc(100vw - ${PANEL_W}px)!important;height:100vh!important;max-width:none!important;max-height:none!important;z-index:2147483646!important;background:#000!important;margin:0!important;transform:none!important`;
    for (const v of Array.from(el.querySelectorAll("video")).concat(el.tagName === "VIDEO" ? [el as HTMLVideoElement] : [])) {
      v.style.cssText += ";width:100%!important;height:100%!important;object-fit:contain!important";
    }
    document.documentElement.style.overflow = "hidden";
    window.dispatchEvent(new Event("resize"));
    return { ok: true, active: true };
  };
  const exit = () => {
    if (!active) return { ok: true, active: false };
    active.el.setAttribute("style", active.style);
    for (const v of Array.from(active.el.querySelectorAll("video"))) v.style.removeProperty("object-fit");
    active.host.remove();
    document.documentElement.style.overflow = active.overflow;
    active = null;
    window.dispatchEvent(new Event("resize"));
    void ctx.send("layout.exited");
    return { ok: true, active: false };
  };

  ctx.onMessage((type) => {
    if (type === "layout.toggle") return active ? exit() : enter();
    if (type === "layout.exit") return exit();
    return undefined;
  });
  window.addEventListener("keydown", (e) => { if (active && e.key === "Escape") exit(); }, true);
}
