import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { SessionView, type EngineClient } from "@lla/engine-client";
import { VideoElementControls } from "@lla/adapters-core";
import type { MediaDetail, PlaybackState } from "@lla/shared-types";
import { READING_CHOICES, SidePanel, type ActiveLine, type HotkeyAction, type PanelSettings, type ReadingMode, type SidePanelApi } from "@lla/side-panel";

const READING_LANGS = new Set(["ja", "zh", "ko", "ru"]);
import { VideoSubs } from "./VideoSubs";
import { helpLangFor, useSettings } from "../../lib/settings";
import { useEngine, useJobs } from "../../lib/engine";
import { ProgressBar } from "../../components/ProgressBar";
import { LibraryBrowser } from "../library";

export const route = { label: "Player", order: 2 };

interface PlaybackInfo { mediaId: string; status: "ready" | "processing" | "missing"; streamPath?: string; jobId?: string; subOffsetMs: number; lastPositionMs?: number; pageUrl?: string }

export function playbackState(sessionId: string, v: HTMLVideoElement): PlaybackState {
  return { sessionId, timeMs: Math.round(v.currentTime * 1000), rate: v.playbackRate, paused: v.paused };
}

export default function Player() {
  const [params] = useSearchParams();
  const mediaId = params.get("mediaId");
  const startMs = Number(params.get("startMs") ?? "NaN");
  const { client } = useEngine();
  if (!mediaId || !client) return <PlayerPicker />;
  return <PlayerView key={mediaId} client={client} mediaId={mediaId} startMs={Number.isFinite(startMs) ? startMs : undefined} />;
}

/** Page URL that opens at `ms`: YouTube's own `t=`, else `#lla-t=` (the extension seeks there once the video loads). */
export function pageAt(url: string, ms: number | undefined): string {
  if (!ms || ms <= 0) return url;
  const u = new URL(url);
  if (/(^|\.)youtube\.com$|^youtu\.be$/.test(u.hostname)) { u.searchParams.set("t", `${Math.floor(ms / 1000)}s`); return u.href; }
  u.hash = `lla-t=${Math.round(ms)}`;
  return u.href;
}

const clock = (ms: number) => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

/** A streamed video with no file here: watch it on its page at this moment, or download it to watch here. */
function MissingFile({ client, mediaId, pageUrl, startMs, onError }: { client: EngineClient; mediaId: string; pageUrl?: string; startMs?: number; onError: (e: string) => void }) {
  const [busy, setBusy] = useState(false);
  if (!pageUrl) return <p>The file for this media is missing.</p>;
  const host = new URL(pageUrl).hostname.replace(/^www\./, "");
  return (
    <div className="missing-file" data-testid="missing-file">
      <p>This video was watched on {host}; it has no file on this computer.</p>
      <p>
        <a className="button primary" href={pageAt(pageUrl, startMs)} target="_blank" rel="noreferrer">Watch on {host}{startMs ? ` at ${clock(startMs)}` : ""}</a>{" "}
        <button className="ghost" disabled={busy} onClick={() => { setBusy(true); client.startDownload({ strategy: "url", pageUrl, mediaId }).catch((e: Error) => { onError(e.message); setBusy(false); }); }}>
          {busy ? "Downloading…" : "Download it to watch here"}
        </button>
      </p>
      <p className="hint">The extension jumps to that moment when the page's video loads.</p>
    </div>
  );
}

/** Nothing playing: browse the Library and pick a video. */
function PlayerPicker() {
  const [folder, setFolder] = useState("");
  return <LibraryBrowser folder={folder} onFolder={setFolder} />;
}

function PlayerView({ client, mediaId, startMs }: { client: EngineClient; mediaId: string; startMs?: number }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const wrapRef = useRef<HTMLDivElement>(null);
  const [info, setInfo] = useState<PlaybackInfo>();
  const [detail, setDetail] = useState<MediaDetail>();
  const [session, setSession] = useState<SessionView>();
  const [error, setError] = useState<string>();
  const jobs = useJobs(client);
  const job = info?.jobId ? jobs[info.jobId] : undefined;
  const controls = useMemo(() => new VideoElementControls(() => videoRef.current), []);
  const { settings, user, save } = useSettings();
  // language spoken in the video: picked in the panel header (stored on the media), else auto
  const [spoken, setSpoken] = useState<string | null>(null);
  useEffect(() => { setSpoken(detail?.lang ?? null); }, [detail?.lang]);
  const onSpokenLang = (lang: string | null) => {
    setSpoken(lang);
    void client.request("PUT", `/media/${encodeURIComponent(mediaId)}/lang`, { body: { lang } }).catch((e: Error) => setError(e.message));
  };
  const targetLang = spoken ?? detail?.tracks[0]?.lang ?? undefined;
  const helpLang = helpLangFor(settings, targetLang);
  const [aiJobId, setAiJobId] = useState<string>();
  // view options, remembered across videos
  const [focus, setFocus] = useState(true); // every video opens with the app menu hidden: video + panel fill the window
  const [panelOpen, setPanelOpen] = usePref("panel", true);
  const [subsOn, setSubsOn] = usePref("subs", true);
  const [trOn, setTrOn] = usePref("subsTr", true);
  const [line, setLine] = useState<ActiveLine | null>(null);
  const panelPrefs = (user.panel ?? {}) as Partial<PanelSettings>;
  const panelApi = useRef<SidePanelApi>(undefined);
  const nav = useNavigate();
  useEffect(() => {
    document.body.classList.toggle("lla-focus", focus);
    return () => document.body.classList.remove("lla-focus");
  }, [focus]);
  const aiJob = aiJobId ? jobs[aiJobId] : undefined;
  useEffect(() => {
    if (!aiJob || !["done", "failed", "cancelled"].includes(aiJob.status)) return;
    if (aiJob.status === "failed") setError(aiJob.error ?? "AI job failed");
    setAiJobId(undefined);
    void client?.getMedia(mediaId).then(setDetail);
  }, [aiJob?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  const runAi = async (what: "transcribe" | "translate") => {
    if (!client) return;
    try {
      const body = what === "transcribe" ? (spoken ? { lang: spoken } : {}) : { tgt: helpLang, force: true };
      const r = await client.request<{ jobId: string }>("POST", `/media/${encodeURIComponent(mediaId)}/${what}`, { body });
      setAiJobId(r.jobId);
    } catch (e) { setError((e as Error).message); }
  };

  // media detail + playback info (re-check while processing)
  useEffect(() => {
    let live = true;
    const load = () => Promise.all([
      client.request<PlaybackInfo>("GET", `/media/${encodeURIComponent(mediaId)}/playback`),
      client.getMedia(mediaId),
    ]).then(([p, d]) => { if (live) { setInfo(p); setDetail(d); } }, (e: Error) => live && setError(e.message));
    void load();
    const t = setInterval(() => { if (info?.status !== "ready") void load(); }, 2000);
    return () => { live = false; clearInterval(t); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, mediaId, info?.status, job?.status]);

  // engine session for this media
  useEffect(() => {
    if (!detail) return;
    let view: SessionView | undefined;
    let live = true;
    void client.createSession({ media: detail.media }).then((r) => {
      if (!live) return;
      view = new SessionView(client, r.sessionId, { host: "desktop", clientKind: "desktop" });
      view.setOffset(detail.subOffsetMs ?? 0);
      setSession(view);
    }, (e: Error) => setError(e.message));
    return () => { live = false; view?.dispose(); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, detail?.media.mediaId]);

  // report PlaybackState on events + 4 Hz heartbeat (A12.6 C2)
  useEffect(() => {
    const v = videoRef.current;
    if (!v || !session) return;
    const report = () => session.report(playbackState(session.sessionId, v));
    const evs = ["play", "pause", "seeked", "ratechange", "loadedmetadata"] as const;
    evs.forEach((e) => v.addEventListener(e, report));
    const hb = setInterval(() => { if (!v.paused) report(); }, 250);
    report();
    return () => { evs.forEach((e) => v.removeEventListener(e, report)); clearInterval(hb); };
  }, [session, info?.streamPath]);

  // initial position: ?startMs (Watch in context) else last position
  useEffect(() => {
    const v = videoRef.current;
    if (!v || !info?.streamPath) return;
    const target = startMs ?? info.lastPositionMs;
    if (target == null) return;
    const go = () => { v.currentTime = target / 1000; };
    if (v.readyState >= 1) go(); else v.addEventListener("loadedmetadata", go, { once: true });
  }, [info?.streamPath, startMs, info?.lastPositionMs]);

  // persist the subtitle offset (panel hotkeys [ ] change it) per media
  useEffect(() => {
    if (!session) return;
    let last = session.offsetMs;
    let t: ReturnType<typeof setTimeout> | undefined;
    const off = session.subscribe(() => {
      if (session.offsetMs === last) return;
      last = session.offsetMs;
      clearTimeout(t);
      t = setTimeout(() => void client.request("PUT", `/media/${encodeURIComponent(mediaId)}/offset`, { body: { offsetMs: last } }).catch(() => undefined), 500);
    });
    return () => { off(); clearTimeout(t); };
  }, [session, client, mediaId]);

  // F = native fullscreen of video + panel (the panel also switches to its study layout)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.ctrlKey || e.metaKey || e.altKey || (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      if (e.key === "f" || e.key === "F") void toggleFullscreen(wrapRef.current);
      if (e.key === "p" || e.key === "P") setPanelOpen((o) => !o);
      if (e.key === "c" || e.key === "C") setSubsOn((o) => !o);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const src = info?.streamPath ? client.mediaUrl(info.streamPath) : undefined;
  return (
    <div className={`player${panelOpen ? "" : " panel-closed"}`} ref={wrapRef} data-testid="player">
      <div className="video">
        <div className="player-bar" role="toolbar" aria-label="Player">
          <button onClick={() => nav("/library")} title="Back to the Library">←</button>
          <span className="player-title" title={detail?.media.title}>{detail?.media.title}{detail?.media.episode && !detail.media.title?.includes(detail.media.episode) ? ` · ${detail.media.episode}` : ""}</span>
          {detail && <>
            <button title="Transcribe the audio with Whisper (offline)" disabled={!!aiJob}
              onClick={() => void runAi("transcribe")}>{detail.tracks.length ? "Re-generate subtitles" : "Generate subtitles"}</button>
            <button title={`Machine-translate into ${helpLang}`} disabled={!!aiJob || !detail.tracks.length}
              onClick={() => void runAi("translate")}>Translate to {helpLang}</button>
          </>}
          <button aria-pressed={subsOn} title="Subtitles on the video (C)" onClick={() => setSubsOn(!subsOn)}>On-video subs</button>
          <button aria-pressed={trOn} disabled={!subsOn} title="Translation under the on-video subtitles" onClick={() => setTrOn(!trOn)}>Translation</button>
          {line && READING_LANGS.has(line.lang) && (
            <select className="readings-pick" aria-label={`${line.lang === "ja" ? "Furigana" : line.lang === "zh" ? "Pinyin" : "Romanization"} on the video`}
              title="Readings above the on-video words (furigana / pinyin / romanization)" value={String(panelPrefs.videoReadings ?? "unknown")}
              onChange={(e) => panelApi.current?.updateSettings({ videoReadings: e.target.value as ReadingMode })}>
              {READING_CHOICES.map(([v, l]) => <option key={v} value={v}>{line.lang === "ja" ? "Furigana" : line.lang === "zh" ? "Pinyin" : "Romanization"}: {l}</option>)}
            </select>
          )}
          <button aria-pressed={!focus} title={focus ? "Show the app menu" : "Hide the app menu"} onClick={() => setFocus(!focus)}>☰</button>
          <button title="Fullscreen (F)" onClick={() => void toggleFullscreen(wrapRef.current)}>⛶</button>
          <button aria-pressed={panelOpen} title={panelOpen ? "Hide the side panel (P)" : "Show the side panel (P)"} onClick={() => setPanelOpen(!panelOpen)}>{panelOpen ? "⇥" : "⇤"}</button>
        </div>
        {aiJob && <ProgressBar value={aiJob.progress} label={aiJob.message ?? aiJob.kind} />}
        {src ? (
          <div className="video-box">
            <video ref={videoRef} data-testid="player-video" src={src} controls preload="auto" onDoubleClick={() => void toggleFullscreen(wrapRef.current)} />
            {subsOn && <VideoSubs line={line} showTranslation={trOn} client={client} helpLang={helpLang} video={() => videoRef.current}
              onWord={(cueId, i) => { setPanelOpen(true); panelApi.current?.openLookup(cueId, i); }} />}
          </div>
        ) : (
          <div className="player-status">
            {info?.status === "missing" ? <MissingFile client={client} mediaId={mediaId} pageUrl={info.pageUrl} startMs={startMs ?? info.lastPositionMs} onError={setError} /> : <p>Preparing media…</p>}
            {job && <ProgressBar value={job.progress} label={job.message ?? job.kind} />}
          </div>
        )}
        {error && <p className="error" onClick={() => setError(undefined)}>{error}</p>}
      </div>
      <aside className="panel-slot" data-testid="panel-slot">
        {session && settings ? (
          <SidePanel
            session={session}
            engine={client}
            host="desktop"
            controls={controls}
            media={detail?.media}
            comprehension={detail?.comprehension ? Math.round(detail.comprehension.score * 100) : undefined}
            hotkeyScope="document"
            key={helpLang}
            helpLang={helpLang}
            hotkeys={user.hotkeys as Record<string, HotkeyAction> | undefined}
            theme={user.general?.theme}
            initialSettings={user.panel as Partial<PanelSettings> | undefined}
            onSettingsChange={(p) => void save({}, { panel: p as unknown as Record<string, unknown> })}
            spokenLang={spoken}
            onSpokenLang={onSpokenLang}
            onActiveLine={setLine}
            onReady={(api) => { panelApi.current = api; }}
          />
        ) : <p>Loading subtitles…</p>}
      </aside>
    </div>
  );
}

/** A boolean view option kept in localStorage (lla.player.<key>). */
function usePref(key: string, initial: boolean): [boolean, (v: boolean | ((o: boolean) => boolean)) => void] {
  const k = `lla.player.${key}`;
  const [v, setV] = useState(() => { const x = localStorage.getItem(k); return x == null ? initial : x === "1"; });
  const set = (n: boolean | ((o: boolean) => boolean)) => setV((o) => { const r = typeof n === "function" ? n(o) : n; localStorage.setItem(k, r ? "1" : "0"); return r; });
  return [v, set];
}

async function toggleFullscreen(el: HTMLElement | null): Promise<void> {
  if (!el) return;
  if (document.fullscreenElement) await document.exitFullscreen();
  else await el.requestFullscreen().catch(() => undefined);
}
