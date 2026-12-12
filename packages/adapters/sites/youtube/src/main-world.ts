/**
 * MAIN-world part of the YouTube adapter: reads the player response (caption list + video details) on load
 * and after SPA navigations, and fetches requested caption tracks as json3 (the capture hook sees the fetch).
 * If a direct fetch is refused (proof-of-origin token, Y1), it asks the player itself to load that track.
 */
import { json3Url, parseCaptionTracks, videoDetails, videoIdFromUrl, type CaptionTrack } from "./index.js";

export type YtPost = (type: string, payload?: unknown) => void;
interface YtPlayer { getPlayerResponse?(): unknown; setOption?(m: string, k: string, v: unknown): void; loadModule?(m: string): void; unloadModule?(m: string): void }

export const YT_CMD_CHANNEL = "lla.yt.cmd";

export function installYouTube(win: Window & typeof globalThis, post: YtPost): void {
  const w = win as unknown as { ytInitialPlayerResponse?: unknown; __llaYt?: boolean };
  if (w.__llaYt || !/(^|\.)youtube\.com$/.test(win.location.hostname)) return;
  w.__llaYt = true;
  let lastId: string | null = null;
  let lastTracks: CaptionTrack[] = [];

  const player = (): YtPlayer | null => (win.document.getElementById("movie_player") as unknown as YtPlayer | null);
  const response = (): unknown => player()?.getPlayerResponse?.() ?? w.ytInitialPlayerResponse ?? null;

  const announce = () => {
    const id = videoIdFromUrl(win.location.href);
    const pr = response();
    const det = videoDetails(pr);
    if (!id || det.videoId !== id) { if (!id && lastId) { lastId = null; post("yt.page", { videoId: null }); } return; }
    const tracks = parseCaptionTracks(pr);
    if (id === lastId && tracks.length === lastTracks.length) return;
    lastId = id;
    lastTracks = tracks;
    post("yt.page", { videoId: id, title: det.title, durationMs: det.durationMs, tracks });
  };

  win.document.addEventListener("yt-navigate-finish", () => setTimeout(announce, 300));
  win.document.addEventListener("yt-player-updated", () => setTimeout(announce, 100));
  win.addEventListener("load", announce);
  const poll = win.setInterval(announce, 1500);
  void poll;

  win.addEventListener("message", (ev) => {
    if (ev.source !== win) return;
    const d = ev.data as { channel?: string; type?: string; payload?: { tracks?: { baseUrl: string; lang: string; tlang?: string }[] } } | null;
    if (d?.channel !== YT_CMD_CHANNEL || d.type !== "loadCaptions") return;
    for (const t of d.payload?.tracks ?? []) void loadTrack(t);
  });

  async function loadTrack(t: { baseUrl: string; lang: string; tlang?: string }): Promise<void> {
    try {
      const r = await win.fetch(json3Url(t.baseUrl, t.tlang), { credentials: "include" });
      if (r.ok && (await r.clone().text()).length > 20) return; // captured by the hook
    } catch { /* fall through */ }
    const p = player();
    try {
      p?.loadModule?.("captions");
      p?.setOption?.("captions", "track", { languageCode: t.lang, ...(t.tlang ? { translationLanguage: { languageCode: t.tlang } } : {}) });
    } catch { /* ignore */ }
  }
}
