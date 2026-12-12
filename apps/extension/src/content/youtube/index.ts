import { HIDE_CAPTIONS_CSS, isYouTube, mediaRefFor, YT_CMD_CHANNEL, type CaptionTrack } from "@lla/adapter-youtube";
import type { ContentContext } from "../index.js";

/** 5C (isolated side): forward the YouTube page's media + caption list; relay caption-load requests to MAIN. */
export default function youtubeModule(ctx: ContentContext): void {
  if (window !== window.top || !isYouTube(location.href)) return;
  let style: HTMLStyleElement | null = null;
  ctx.onMain((type, payload) => {
    if (type !== "yt.page") return;
    const p = payload as { videoId: string | null; title?: string; durationMs?: number; tracks?: CaptionTrack[] };
    const media = p.videoId ? mediaRefFor(p.videoId, p.title, p.durationMs) : null;
    void ctx.send("page.media", { media, tracks: p.tracks ?? [] });
  });
  ctx.onMessage((type, payload) => {
    if (type === "yt.loadCaptions") {
      window.postMessage({ channel: YT_CMD_CHANNEL, type: "loadCaptions", payload }, "*");
      return { ok: true };
    }
    if (type === "yt.hideCaptions") {
      const on = (payload as { on?: boolean } | undefined)?.on !== false;
      if (on && !style) { style = document.createElement("style"); style.textContent = HIDE_CAPTIONS_CSS; document.documentElement.append(style); }
      if (!on && style) { style.remove(); style = null; }
      return { ok: true };
    }
    return undefined;
  });
}
