import { findMainVideo, readTextTracks, reportOf, type VideoReport } from "@lla/adapters-capture";
import type { ContentContext } from "../index.js";

/**
 * 5B: this frame's main video. Reports it to the background (which picks the tab's main frame), sends
 * PlaybackState (~4 Hz while playing, immediately on events), runs player commands, forwards captured
 * subtitles from the MAIN world and cues of in-page text tracks.
 */
export default function videoModule(ctx: ContentContext): void {
  let video: HTMLVideoElement | null = null;
  let lastReport = "";
  let timer: ReturnType<typeof setInterval> | null = null;
  const sentTracks = new Set<string>();

  const sendState = () => {
    if (!video) return;
    void ctx.send("frame.playback", { timeMs: video.currentTime * 1000, rate: video.playbackRate, paused: video.paused, durationMs: Number.isFinite(video.duration) ? video.duration * 1000 : undefined });
  };
  const events = ["play", "pause", "seeked", "ratechange", "loadedmetadata", "ended"] as const;
  const attach = (v: HTMLVideoElement | null) => {
    if (v === video) return;
    if (video) for (const e of events) video.removeEventListener(e, sendState);
    video = v;
    if (video) for (const e of events) video.addEventListener(e, sendState);
  };

  const scan = () => {
    attach(findMainVideo(document));
    const r: VideoReport | null = video ? reportOf(video) : null;
    const key = r ? `${Math.round(r.area / 1000)}|${r.playing}|${r.visible}|${Math.round(r.duration || 0)}` : "none";
    if (key !== lastReport) { lastReport = key; void ctx.send("frame.video", r); }
    if (video) {
      for (const sub of readTextTracks(video, location.href)) {
        const k = `${sub.url}|${sub.body.length}`;
        if (!sentTracks.has(k)) { sentTracks.add(k); void ctx.send("capture.subtitle", sub); }
      }
    }
  };

  const loop = () => {
    if (timer) return;
    timer = setInterval(() => { if (video && !video.paused) sendState(); }, 250);
  };

  ctx.onMain((type, payload) => {
    if (type === "capture.subtitle" || type === "capture.manifest") void ctx.send(type, payload);
  });
  ctx.onMessage((type, payload) => {
    if (type !== "player.cmd") return undefined;
    const p = payload as { op: string; value?: number };
    if (!video) return { ok: false, error: "no video" };
    switch (p.op) {
      case "seek": if (typeof p.value === "number") video.currentTime = Math.max(0, p.value); break;
      case "play": void video.play().catch(() => undefined); break;
      case "pause": video.pause(); break;
      case "setRate": if (typeof p.value === "number" && p.value > 0) video.playbackRate = p.value; break;
      default: return { ok: false, error: "unknown op" };
    }
    sendState();
    return { ok: true };
  });

  const start = () => {
    scan();
    setInterval(scan, 1000);
    new MutationObserver(() => { if (!video || !video.isConnected) scan(); }).observe(document.documentElement, { childList: true, subtree: true });
    loop();
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
  else start();
}
