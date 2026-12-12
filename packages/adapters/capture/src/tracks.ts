/** 5A: read `<track>` elements / `textTracks` of a video (A6.3 row 8). Runs in the isolated world. */
import type { CapturedSubtitle } from "./hook.js";

export interface TrackInfo { src?: string; lang?: string; label?: string; kind: string }

export function listTracks(video: HTMLVideoElement): TrackInfo[] {
  const out: TrackInfo[] = [];
  for (const el of Array.from(video.querySelectorAll("track"))) {
    out.push({ src: el.src || undefined, lang: el.srclang || undefined, label: el.label || undefined, kind: el.kind || "subtitles" });
  }
  return out.filter((t) => t.kind === "subtitles" || t.kind === "captions");
}

const ts = (sec: number): string => {
  const ms = Math.max(0, Math.round(sec * 1000));
  const h = Math.floor(ms / 3_600_000), m = Math.floor(ms / 60_000) % 60, s = Math.floor(ms / 1000) % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(ms % 1000).padStart(3, "0")}`;
};

/** Serialize the loaded cues of a TextTrack (e.g. added by a player via addTextTrack) to WebVTT. */
export function textTrackToVtt(track: TextTrack): string | null {
  const cues = track.cues;
  if (!cues || cues.length === 0) return null;
  const lines = ["WEBVTT", ""];
  for (const c of Array.from(cues)) {
    const text = (c as VTTCue).text ?? "";
    if (!text.trim()) continue;
    lines.push(`${ts(c.startTime)} --> ${ts(c.endTime)}`, text, "");
  }
  return lines.length > 2 ? lines.join("\n") : null;
}

/** All subtitle text tracks with loaded cues, as captured subtitles (url is a pseudo URL). */
export function readTextTracks(video: HTMLVideoElement, pageUrl: string): CapturedSubtitle[] {
  const out: CapturedSubtitle[] = [];
  const list = video.textTracks;
  for (let i = 0; i < (list?.length ?? 0); i++) {
    const t = list[i]!;
    if (t.kind !== "subtitles" && t.kind !== "captions") continue;
    const prev = t.mode;
    if (prev === "disabled") t.mode = "hidden"; // load cues without showing them
    const body = textTrackToVtt(t);
    if (body) out.push({ url: `${pageUrl}#texttrack-${i}-${t.language || t.label}`, format: "vtt", body, ...(t.language ? { lang: t.language } : {}), via: "track" });
  }
  return out;
}
