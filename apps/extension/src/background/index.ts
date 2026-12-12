import { browser } from "wxt/browser";
import { collectModules } from "@lla/adapters-core";
import { localArea } from "../shared/chrome.js";
import { env, PORT_PANEL, type Envelope, type Origin } from "../shared/protocol.js";
import type { BackgroundContext, BackgroundModule } from "./context.js";
import { EngineConnection } from "./engine-connection.js";
import { nativeMessagingReader, nativePair } from "./native-discovery.js";
import { chromeOffscreenApi, OffscreenManager } from "./offscreen.js";
import { MessageRouter, panelEvent, type PanelPort } from "./router.js";
import { registerCoreHandlers } from "./handlers.js";

/**
 * Later workstreams add background behaviour WITHOUT editing this file (rule 6): drop a module at
 * `background/session/index.ts` (5B), `background/activate.ts` (5E) or `background/plugins/<name>/index.ts`
 * exporting `setup(ctx)` (or a default function).
 */
const discovered = import.meta.glob<BackgroundModule>(["./session/index.ts", "./activate.ts", "./plugins/*/index.ts"], { eager: true });

export function startBackground(): BackgroundContext {
  const connectNative = (name: string) => chrome.runtime.connectNative(name);
  const engine = new EngineConnection({
    storage: localArea(),
    readers: [nativeMessagingReader(connectNative)],
    nativePair: (baseUrl) => nativePair(connectNative, baseUrl),
  });
  const offscreen = new OffscreenManager(chromeOffscreenApi());
  const router = new MessageRouter({
    sendToFrame: (tabId, frameId, message) =>
      chrome.tabs.sendMessage(tabId, message, frameId !== undefined ? { frameId } : {}),
    sendToOffscreen: (message) => offscreen.send(message),
  });
  const ctx: BackgroundContext = { router, engine, offscreen };

  registerCoreHandlers(ctx);
  for (const m of collectModules(discovered)) (m.module.setup ?? m.module.default)?.(ctx);

  // ---- transports -> router
  browser.runtime.onMessage.addListener(((message: unknown, sender: chrome.runtime.MessageSender, sendResponse: (r: unknown) => void) => {
    const from = originOf(sender);
    if (!from) return false;
    if (from.kind === "frame" && from.tabId !== undefined && from.frameId !== undefined) router.registerFrame(from.tabId, from.frameId);
    void router.handle(message, from).then(sendResponse);
    return true; // async response
  }) as never);

  browser.runtime.onConnect.addListener((port) => {
    if (port.name !== PORT_PANEL) return;
    const p = port as unknown as PanelPort;
    router.attachPanel(p);
    port.onMessage.addListener((m: unknown) => {
      const e = m as Envelope;
      if (e?.type === "panel.hello") router.setPanelTab(p, (e.payload as { tabId?: number } | undefined)?.tabId);
      else void router.handle(m, { kind: "panel" }).then((r) => { try { port.postMessage(env("reply", r)); } catch { /* closed */ } });
    });
    port.onDisconnect.addListener(() => router.detachPanel(p));
    port.postMessage(panelEvent("engine.status", engine.status));
  });

  browser.tabs.onRemoved.addListener((tabId) => router.removeTab(tabId));
  browser.webNavigation.onCommitted.addListener((d) => router.removeFrame(d.tabId, d.frameId));

  engine.onStatus((s) => router.toPanels(panelEvent("engine.status", s)));
  void engine.start();
  // Safety net: wake the worker periodically so the engine socket is re-established after termination (E4).
  browser.alarms.create("lla.keepalive", { periodInMinutes: 1 });
  browser.alarms.onAlarm.addListener((a) => { if (a.name === "lla.keepalive") void engine.start(); });
  return ctx;
}

export function originOf(sender: chrome.runtime.MessageSender): Origin | null {
  if (sender.id && sender.id !== chrome.runtime.id) return null; // never accept other extensions
  const url = sender.url ?? "";
  // Our own pages count as extension pages even when they live in a tab (popped-out panel window).
  const own = url.startsWith(chrome.runtime.getURL(""));
  if (sender.tab && !own) return { kind: "frame", tabId: sender.tab.id!, frameId: sender.frameId ?? 0 };
  if (url.includes("/offscreen.html")) return { kind: "offscreen" };
  if (url.includes("/sidepanel.html") || url.includes("/popout.html")) return { kind: "panel" };
  if (url.startsWith("chrome-extension://") || url.startsWith("moz-extension://")) return { kind: "options" };
  return null;
}
