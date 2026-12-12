import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { SessionView, type EngineClient } from "@lla/engine-client";
import { VideoElementControls } from "@lla/adapters-core";
import type { MediaDetail, PlaybackState } from "@lla/shared-types";
import { SidePanel, type HotkeyAction, type PanelSettings } from "@lla/side-panel";
import { helpLangFor, useSettings } from "../../lib/settings";
import { useEngine, useJobs } from "../../lib/engine";
import { ProgressBar } from "../../components/ProgressBar";

export const route = { label: "Player", order: 2 };

interface PlaybackInfo { mediaId: string; status: "ready" | "processing" | "missing"; streamPath?: string; jobId?: string; subOffsetMs: number; lastPositionMs?: number }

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

function PlayerPicker() {
  const { client, bridge } = useEngine();
  const nav = useNavigate();
  const [err, setErr] = useState<string>();
  async function open() {
    if (!client || !bridge) return;
    const [path] = await bridge.openPaths({});
    if (!path) return;
    try {
      const r = await client.importMedia({ path });
      nav(`/player?mediaId=${encodeURIComponent(r.mediaId)}`);
    } catch (e) { setErr((e as Error).message); }
  }
  return (
    <div className="player-empty">
      <h1>Player</h1>
      <p>Pick an episode in the Library, or open a local file.</p>
      <button onClick={() => void open()} disabled={!bridge}>Open file…</button>
      {err && <p className="error">{err}</p>}
    </div>
  );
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
  const targetLang = detail?.tracks[0]?.lang ?? detail?.lang;
  const helpLang = helpLangFor(settings, targetLang);
  const [aiJobId, setAiJobId] = useState<string>();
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
      const body = what === "transcribe" ? { lang: targetLang } : { tgt: helpLang, force: true };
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
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const src = info?.streamPath ? client.mediaUrl(info.streamPath) : undefined;
  return (
    <div className="player" ref={wrapRef} data-testid="player">
      <div className="video">
        {src ? (
          <video ref={videoRef} data-testid="player-video" src={src} controls preload="auto" onDoubleClick={() => void toggleFullscreen(wrapRef.current)} />
        ) : (
          <div className="player-status">
            {info?.status === "missing" ? <p>The file for this media is missing.</p> : <p>Preparing media…</p>}
            {job && <ProgressBar value={job.progress} label={job.message ?? job.kind} />}
          </div>
        )}
        {error && <p className="error" onClick={() => setError(undefined)}>{error}</p>}
        {detail && (
          <div className="player-ai" data-testid="player-ai">
            <button title="Transcribe the audio with Whisper (offline)" disabled={!!aiJob}
              onClick={() => void runAi("transcribe")}>{detail.tracks.length ? "Re-generate subtitles" : "Generate subtitles"}</button>
            <button title={`Machine-translate into ${helpLang}`} disabled={!!aiJob || !detail.tracks.length}
              onClick={() => void runAi("translate")}>Translate to {helpLang}</button>
            {aiJob && <ProgressBar value={aiJob.progress} label={aiJob.message ?? aiJob.kind} />}
          </div>
        )}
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
          />
        ) : <p>Loading subtitles…</p>}
      </aside>
    </div>
  );
}

async function toggleFullscreen(el: HTMLElement | null): Promise<void> {
  if (!el) return;
  if (document.fullscreenElement) await document.exitFullscreen();
  else await el.requestFullscreen().catch(() => undefined);
}
