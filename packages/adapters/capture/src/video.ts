/** 5B/6C: main-video detection inside one frame (largest visible, playing/with duration wins). */

export interface VideoReport {
  area: number; playing: boolean; duration: number; visible: boolean;
  rect: { x: number; y: number; width: number; height: number };
  /** inside an ad container / ad-like source (6C) */
  ad?: boolean;
  /** chosen by the user with "This is the video" */
  pinned?: boolean;
}

export function videoScore(r: VideoReport): number {
  if (r.pinned) return Number.MAX_SAFE_INTEGER;
  if (!r.visible || r.area < 120 * 68) return 0;
  const long = Number.isFinite(r.duration) && r.duration > 90 ? 3 : Number.isFinite(r.duration) && r.duration > 30 ? 1.5 : 1;
  return r.area * (r.playing ? 4 : 1) * long * (r.ad ? 0.05 : 1);
}

const AD_RE = /(^|[\s_-])(ad|ads|advert|advertisement|preroll|pre-roll|ima|vast|vpaid|sponsor|promo)([\s_-]|$)/i;

/** Ad heuristics: ad-ish ids/classes on the element or its near ancestors, or ad-server sources. */
export function isAdLike(v: HTMLVideoElement): boolean {
  if (/doubleclick|googlesyndication|imasdk|\/vast|\/ads?\//i.test(v.currentSrc || v.src || "")) return true;
  let el: Element | null = v;
  for (let i = 0; el && i < 6; i++, el = el.parentElement) {
    if (AD_RE.test(el.id) || AD_RE.test(typeof el.className === "string" ? el.className : "")) return true;
  }
  return false;
}

export function reportOf(v: HTMLVideoElement, win: Window = window): VideoReport {
  const rect = v.getBoundingClientRect();
  const style = win.getComputedStyle(v);
  const visible = rect.width > 0 && rect.height > 0 && style.visibility !== "hidden" && style.display !== "none" && Number(style.opacity || "1") > 0.05;
  return {
    ...(isAdLike(v) ? { ad: true } : {}),
    area: Math.round(rect.width * rect.height),
    playing: !v.paused && !v.ended && v.readyState > 2,
    duration: v.duration,
    visible,
    rect: { x: rect.x, y: rect.y, width: rect.width, height: rect.height },
  };
}

export function findMainVideo(doc: Document = document, pinned?: HTMLVideoElement | null): HTMLVideoElement | null {
  if (pinned?.isConnected) return pinned;
  let best: HTMLVideoElement | null = null;
  let bestScore = 0;
  const vids = Array.from(doc.querySelectorAll("video"));
  for (const v of vids) {
    const s = videoScore(reportOf(v, doc.defaultView ?? window));
    if (s > bestScore) { best = v; bestScore = s; }
  }
  return best ?? (vids.length === 1 ? vids[0]! : null);
}

/** Pick the tab's main video among frame reports (frameId → report). */
export function pickMainFrame(reports: ReadonlyMap<number, VideoReport>): number | undefined {
  let best: number | undefined;
  let bestScore = 0;
  for (const [frameId, r] of reports) {
    const s = videoScore(r);
    if (s > bestScore || (s === bestScore && best !== undefined && frameId < best)) { best = frameId; bestScore = s; }
  }
  return best;
}
