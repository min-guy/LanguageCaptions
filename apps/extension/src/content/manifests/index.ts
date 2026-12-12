import { dashSubtitleRenditions, fetchHlsRendition, hlsSubtitleRenditions, type CapturedManifest } from "@lla/adapters-capture";
import type { ContentContext } from "../index.js";

/** 6B: subtitle renditions from HLS/DASH manifests seen in this frame, fetched with the frame's origin. */
export default function manifestsModule(ctx: ContentContext): void {
  const done = new Set<string>();
  const get = async (url: string) => { const r = await fetch(url, { credentials: "include" }); if (!r.ok) throw new Error(String(r.status)); return r.text(); };
  ctx.onMain((type, payload) => {
    if (type !== "capture.manifest") return;
    const m = payload as CapturedManifest;
    const list = m.manifest === "hls" ? hlsSubtitleRenditions(m.body, m.url) : dashSubtitleRenditions(m.body, m.url);
    for (const r of list.slice(0, 8)) {
      if (done.has(r.url)) continue;
      done.add(r.url);
      void (async () => {
        try {
          const body = r.format === "hls-vtt" ? await fetchHlsRendition(r, get) : await get(r.url);
          if (body.length > 20) void ctx.send("capture.subtitle", { url: r.url, format: r.format === "ttml" ? "ttml" : "vtt", body, ...(r.lang ? { lang: r.lang.split("-")[0] } : {}), via: "fetch" });
        } catch { done.delete(r.url); }
      })();
    }
  });
}
