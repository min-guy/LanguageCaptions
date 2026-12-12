import type { ContentContext } from "../index.js";

/** Largest visible <video> in this frame (the one with burned-in subtitles). */
function mainVideo(): HTMLVideoElement | null {
  let best: HTMLVideoElement | null = null;
  let area = 40_000;
  for (const v of Array.from(document.querySelectorAll("video"))) {
    const r = v.getBoundingClientRect();
    if (r.width * r.height > area) { area = r.width * r.height; best = v; }
  }
  return best;
}

/** 6G: optional blur mask over the burned-in subtitle band (bottom of the video), so only the panel's text shows. */
export default function blurMaskModule(ctx: ContentContext): void {
  let mask: HTMLDivElement | null = null;
  let raf = 0;
  let band = { y: 0.72, h: 0.22 };
  const place = () => {
    const v = mainVideo();
    if (mask && v) {
      const r = v.getBoundingClientRect();
      Object.assign(mask.style, { left: `${r.left + r.width * 0.05}px`, top: `${r.top + r.height * band.y}px`, width: `${r.width * 0.9}px`, height: `${r.height * band.h}px`, display: "block" });
    } else if (mask) mask.style.display = "none";
    raf = requestAnimationFrame(() => setTimeout(place, 250));
  };
  ctx.onMessage((type, payload) => {
    if (type !== "blurmask.set") return undefined;
    const p = (payload ?? {}) as { on?: boolean; y?: number; h?: number };
    if (p.on === false) { mask?.remove(); mask = null; cancelAnimationFrame(raf); return { ok: true }; }
    if (!mainVideo()) return undefined;
    band = { y: p.y ?? band.y, h: p.h ?? band.h };
    if (!mask) {
      mask = document.createElement("div");
      mask.setAttribute("data-lla-blur", "");
      Object.assign(mask.style, { position: "fixed", zIndex: "2147483646", pointerEvents: "none", borderRadius: "8px",
        backdropFilter: "blur(14px)", background: "rgba(0,0,0,.25)" });
      (document.fullscreenElement ?? document.documentElement).append(mask);
      place();
    }
    return { ok: true };
  });
  document.addEventListener("fullscreenchange", () => { if (mask) (document.fullscreenElement ?? document.documentElement).append(mask); });
}
