import { useEffect, useMemo, useState } from "react";
import { EngineClient, SessionView } from "@lla/engine-client";
import { ByoSubtitles, SidePanel } from "@lla/side-panel";
import type { PlayerControls } from "@lla/adapters-core";
import type { PlaybackState } from "@lla/shared-types";
import { request, watchStatus } from "../ui/bg.js";
import type { EngineStatus } from "../shared/protocol.js";
import { PairingUi } from "../ui/PairingUi.js";
import { connectTab, watchActiveTab, type TabSessionInfo } from "../ui/tabSession.js";
import { SaveOffline } from "./SaveOffline.js";

/** 5D: side panel host bound to the active tab's session; player controls go through the background bridge. */
export function App() {
  const [status, setStatus] = useState<EngineStatus>({ state: "unconfigured" });
  const [client, setClient] = useState<EngineClient | null>(null);
  const [tabId, setTabId] = useState<number>();
  const [info, setInfo] = useState<TabSessionInfo | null>(null);
  const [view, setView] = useState<SessionView | null>(null);
  const [capturing, setCapturing] = useState(false);
  const [live, setLive] = useState(false);
  const [ocr, setOcr] = useState(false);
  const [blur, setBlur] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => watchStatus(setStatus), []);
  // 8G: a popped-out panel window (second monitor) stays bound to the tab it was opened for
  const pinnedTab = Number(new URLSearchParams(location.search).get("tab")) || undefined;
  useEffect(() => (pinnedTab ? (setTabId(pinnedTab), undefined) : watchActiveTab(setTabId)), [pinnedTab]);

  useEffect(() => {
    if (status.state !== "open") return;
    let c: EngineClient | null = null;
    let off = false;
    void request<{ baseUrl: string; token?: string } | null>("engine.getConfig").then((cfg) => {
      if (off || !cfg?.token) return;
      c = new EngineClient({ baseUrl: cfg.baseUrl, token: cfg.token, keepaliveMs: 20_000 });
      c.connect();
      setClient(c);
    }, (e: Error) => setError(e.message));
    return () => { off = true; setClient(null); c?.close(); };
  }, [status.state]);

  // follow the tab: session info + pushes
  useEffect(() => {
    if (tabId === undefined) return;
    setInfo(null);
    void request<TabSessionInfo | null>("session.get", { tabId }).then((i) => setInfo(i ?? { tabId, hasVideo: false }));
    void request<{ active?: boolean }>("activate.status", { tabId }).then((s) => setCapturing(!!s?.active), () => setCapturing(false));
    return connectTab(tabId, (type, payload) => {
      if (type === "session.changed") setInfo(payload as TabSessionInfo);
      else if (type === "player.state") viewRef.current?.updatePlayback(payload as PlaybackState);
      else if (type === "activate.changed") setCapturing(!!(payload as { active?: boolean })?.active);
    });
  }, [tabId]);

  const viewRef = useMemo(() => ({ current: null as SessionView | null }), []);
  useEffect(() => {
    if (!client || !info?.sessionId) { setView(null); return; }
    const v = new SessionView(client, info.sessionId, { host: "chrome", clientKind: "extension" });
    viewRef.current = v;
    setView(v);
    if (tabId !== undefined) { void request("yt.hideCaptions", { tabId, on: true }); void request("subs.hideNative", { tabId, on: true }); }
    return () => { viewRef.current = null; v.dispose(); };
  }, [client, info?.sessionId]); // eslint-disable-line react-hooks/exhaustive-deps

  // mining in the browser: add the tab's audio clip + video screenshot to the card (5E)
  const panelEngine = useMemo(() => {
    if (!client) return null;
    return new Proxy(client, {
      get(target, prop, recv) {
        if (prop === "createCard") {
          return async (body: Parameters<EngineClient["createCard"]>[0]) => {
            let extra = {};
            if (tabId !== undefined && body.startMs !== undefined && body.endMs !== undefined && !body.audioBase64) {
              extra = (await request<Record<string, string>>("mine.media", { tabId, startMs: body.startMs, endMs: body.endMs }).catch(() => ({}))) ?? {};
            }
            return target.createCard({ ...body, ...extra });
          };
        }
        const v = Reflect.get(target, prop, recv) as unknown;
        return typeof v === "function" ? (v as (...a: unknown[]) => unknown).bind(target) : v;
      },
    });
  }, [client, tabId]);

  const controls = useMemo<PlayerControls>(() => {
    const cmd = (op: string, value?: number) => { if (tabId !== undefined) void request("player.command", { tabId, op, ...(value !== undefined ? { value } : {}) }); };
    return { seek: (s: number) => cmd("seek", s), play: () => cmd("play"), pause: () => cmd("pause"), setRate: (r: number) => cmd("setRate", r) };
  }, [tabId]);

  const toggleLive = async () => {
    if (!client || !info?.sessionId || tabId === undefined) return;
    const on = !live;
    try {
      await request("audio.stream", { tabId, on });
      await client.request("POST", `/sessions/${encodeURIComponent(info.sessionId)}/live`, { body: { on } });
      setLive(on);
    } catch (e) { setError((e as Error).message); }
  };

  if (status.state !== "open") return <PairingUi compact />;
  if (!client) return <p className="lla-host-msg">{error || "Connecting…"}</p>;
  if (!info?.hasVideo && !info?.sessionId) return <p className="lla-host-msg" data-testid="no-video">No video on this tab yet. Start playing a video.</p>;
  if (!view) return <p className="lla-host-msg">Opening session…</p>;
  const toggleOcr = () => void request<{ ok: boolean; error?: string }>("ocr.toggle", { tabId, on: !ocr })
    .then((r) => (r?.ok ? setOcr(!ocr) : setError(r?.error ?? "OCR failed")));
  return (
    <div className="lla-host">
      <div className="lla-host-bar" role="toolbar" aria-label="Capture tools">
        <button className="lla-pill" aria-pressed={capturing} title="Capture tab audio for live subtitles and mining clips (Alt+L)"
          onClick={() => void request("activate.toggle", { tabId }).then((r) => setCapturing(!!(r as { active?: boolean })?.active))}>
          <span className="lla-dot" />{capturing ? "Capturing" : "Capture"}
        </button>
        {capturing && info.sessionId && (
          <button className="lla-pill" aria-pressed={live} title="Transcribe the tab audio live with Whisper" onClick={() => void toggleLive()}>Live subs</button>
        )}
        {capturing && info.sessionId && (
          <button className="lla-pill" aria-pressed={ocr} title="Read subtitles burned into the video (OCR)" onClick={toggleOcr}>OCR subs</button>
        )}
        <span className="lla-grow" />
        <button className="lla-icon-btn" title="Study layout: big video + panel (Alt+Shift+F)" aria-label="Study layout"
          onClick={() => void request("layout.toggle", { tabId })}>⛶</button>
        {tabId !== undefined && !pinnedTab && (
          <button className="lla-icon-btn" title="Open the panel in its own window" aria-label="Pop out"
            onClick={() => void chrome.windows.create({ url: chrome.runtime.getURL(`sidepanel.html?tab=${tabId}`), type: "popup", width: 460, height: 900 })}>⧉</button>
        )}
        <details className="lla-menu">
          <summary className="lla-icon-btn" title="More" aria-label="More tools">⋯</summary>
          <div className="lla-menu-body">
            <button onClick={() => void request("video.pick", { tabId })}>Wrong video? Pick another</button>
            {info.sessionId && (
              <button aria-pressed={blur} onClick={() => void request("blurmask.set", { tabId, on: !blur }).then(() => setBlur(!blur))}>
                {blur ? "Unblur subtitles in the video" : "Blur subtitles in the video"}</button>
            )}
            {info.sessionId && <ByoSubtitles engine={client} sessionId={info.sessionId} method="captured_audio" onOffset={(ms) => view.setOffset(ms)} />}
            {info.media?.url && <SaveOffline client={client} pageUrl={info.media.url} mediaId={info.media.mediaId} tabId={tabId} />}
            {tabId !== undefined && <CorpusTools tabId={tabId} />}
          </div>
        </details>
      </div>
      {error && <div className="lla-host-error" role="alert" onClick={() => setError("")}>{error}</div>}
      <SidePanel session={view} engine={panelEngine ?? client} host="chrome" controls={controls} hotkeyScope="document"
        media={info.media as never} />
    </div>
  );
}

/** 6J test-corpus mode (developer): record captured subtitle/manifest responses and save them as a fixture bundle. */
function CorpusTools({ tabId }: { tabId: number }) {
  const [on, setOn] = useState(false);
  useEffect(() => { void chrome.storage.local.get("lla.corpusMode").then((v) => setOn(!!v["lla.corpusMode"])); }, []);
  const save = async () => {
    const r = await request<{ ok: boolean; bundle?: { site: string } }>("corpus.save", { tabId });
    if (!r?.bundle) return;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(r.bundle, null, 1)], { type: "application/json" }));
    a.download = `${r.bundle.site}-${Date.now()}.json`;
    a.click();
  };
  return (
    <details className="lla-dev"><summary>Developer tools</summary>
      <label><input type="checkbox" checked={on} onChange={(e) => { setOn(e.target.checked); void chrome.storage.local.set({ "lla.corpusMode": e.target.checked }); }} /> Test corpus mode</label>
      {on && <button onClick={() => void save()}>Save test bundle</button>}
    </details>
  );
}
