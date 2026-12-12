/** 6A: common web players: detection, and CSS that hides their own subtitle rendering while the panel is used. */

export const PLAYERS = {
  jwplayer: { detect: ".jwplayer, .jw-wrapper", captions: ".jw-captions, .jw-text-track-container" },
  videojs: { detect: ".video-js", captions: ".vjs-text-track-display" },
  plyr: { detect: ".plyr", captions: ".plyr__captions" },
  artplayer: { detect: ".art-video-player", captions: ".art-subtitle" },
  dplayer: { detect: ".dplayer", captions: ".dplayer-subtitle" },
  shaka: { detect: ".shaka-video-container", captions: ".shaka-text-container" },
  mediaelement: { detect: ".mejs__container", captions: ".mejs__captions-layer" },
  clappr: { detect: "[data-player] .media-control, .clappr-player", captions: ".cc-controls, .clappr-subtitle" },
} as const;

export type PlayerName = keyof typeof PLAYERS | "html5";

export function detectPlayers(doc: Document = document): PlayerName[] {
  const found = (Object.keys(PLAYERS) as (keyof typeof PLAYERS)[]).filter((k) => doc.querySelector(PLAYERS[k].detect));
  return found.length ? found : doc.querySelector("video") ? ["html5"] : [];
}

/** Hides player-drawn captions and native WebVTT rendering (`::cue`), keeping the tracks loaded. */
export const HIDE_NATIVE_SUBS_CSS = [
  ...Object.values(PLAYERS).map((p) => `${p.captions} { visibility: hidden !important; }`),
  "video::cue { color: transparent !important; background: transparent !important; text-shadow: none !important; }",
  "video::-webkit-media-text-track-display { visibility: hidden !important; }",
].join("\n");
