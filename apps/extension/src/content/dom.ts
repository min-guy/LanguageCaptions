/** DOM helpers shared by content-script feature modules. */

/** Largest visible <video> in this frame (at least ~200x200), or null. */
export function mainVideo(): HTMLVideoElement | null {
  let best: HTMLVideoElement | null = null;
  let area = 40_000;
  for (const v of Array.from(document.querySelectorAll("video"))) {
    const r = v.getBoundingClientRect();
    if (r.width * r.height > area) { area = r.width * r.height; best = v; }
  }
  return best;
}

/** Move an overlay into the fullscreen element (or back to the page), so it stays visible in fullscreen. */
export function reparentForFullscreen(el: HTMLElement): void {
  (document.fullscreenElement ?? document.documentElement).append(el);
}
