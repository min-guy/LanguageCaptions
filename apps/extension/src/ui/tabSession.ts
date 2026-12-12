import { env, PORT_PANEL, type Envelope } from "../shared/protocol.js";

export interface TabSessionInfo { tabId: number; sessionId?: string; media?: { mediaId: string; title?: string; url?: string; source: string }; mainFrame?: number; hasVideo: boolean }

/** The browser tab this panel follows: the active tab of the panel's window (updates on tab switches). */
export function watchActiveTab(onTab: (tabId: number | undefined) => void): () => void {
  let winId: number | undefined;
  const refresh = () => void chrome.tabs.query({ active: true, ...(winId !== undefined ? { windowId: winId } : { currentWindow: true }) }).then((t) => onTab(t[0]?.id));
  void chrome.windows?.getCurrent?.().then((w) => { winId = w.id; refresh(); }, refresh);
  const onAct = (i: chrome.tabs.OnActivatedInfo) => { if (winId === undefined || i.windowId === winId) onTab(i.tabId); };
  const onUpd = (_id: number, c: chrome.tabs.OnUpdatedInfo) => { if (c.status === "complete") refresh(); };
  chrome.tabs.onActivated.addListener(onAct);
  chrome.tabs.onUpdated.addListener(onUpd);
  return () => { chrome.tabs.onActivated.removeListener(onAct); chrome.tabs.onUpdated.removeListener(onUpd); };
}

/** Port to the background for one tab: pushes of `session.changed` / `player.state` / `engine.status`. */
export function connectTab(tabId: number, on: (type: string, payload: unknown) => void): () => void {
  let port: chrome.runtime.Port | null = null;
  let stopped = false;
  const connect = () => {
    if (stopped) return;
    port = chrome.runtime.connect({ name: PORT_PANEL });
    port.postMessage(env("panel.hello", { tabId }));
    port.onMessage.addListener((m: Envelope) => { if (m?.type) on(m.type, m.payload); });
    port.onDisconnect.addListener(() => { port = null; setTimeout(connect, 1000); });
  };
  connect();
  return () => { stopped = true; port?.disconnect(); };
}
