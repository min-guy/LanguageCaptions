import { env } from "../../../shared/protocol.js";
import type { BackgroundContext } from "../../context.js";

/** 6H: study-layout hotkey (Alt+Shift+F) → browser-window fullscreen + page layout; native subtitle hiding. */
export function setup({ router }: BackgroundContext): void {
  const prev = new Map<number, `${chrome.windows.WindowState}`>();
  const toTop = (tabId: number, type: string, payload?: unknown) =>
    router.handle(env(type, payload, { kind: "frame", tabId, frameId: 0 }), { kind: "background" }) as Promise<{ active?: boolean } | undefined>;

  async function toggle(tab: chrome.tabs.Tab): Promise<unknown> {
    if (!tab.id) return { ok: false };
    const r = await toTop(tab.id, "layout.toggle");
    if (tab.windowId !== undefined) {
      if (r?.active) {
        const w = await chrome.windows.get(tab.windowId);
        prev.set(tab.windowId, w.state ?? "normal");
        await chrome.windows.update(tab.windowId, { state: "fullscreen" });
      } else {
        await chrome.windows.update(tab.windowId, { state: prev.get(tab.windowId) ?? "normal" });
      }
    }
    return r;
  }
  chrome.commands?.onCommand?.addListener((command, tab) => { if (command === "study-layout" && tab) void toggle(tab); });
  router.on("layout.toggle", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tab = await chrome.tabs.get((m.payload as { tabId: number }).tabId);
    return toggle(tab);
  });
  // ⇤ on the on-video subtitles: reopen the side panel (a click in the page counts as the user gesture)
  router.on("panel.open", (_m, from) => {
    if (from.kind !== "frame" || from.tabId === undefined) return Promise.resolve({ ok: false });
    return chrome.sidePanel.open({ tabId: from.tabId }).then(() => ({ ok: true }), (e: Error) => ({ ok: false, error: e.message }));
  });
  router.on("layout.exited", async (_m, from) => {
    if (from.kind !== "frame" || from.tabId === undefined) return { ok: false };
    const tab = await chrome.tabs.get(from.tabId);
    if (tab.windowId !== undefined) await chrome.windows.update(tab.windowId, { state: prev.get(tab.windowId) ?? "normal" });
    return { ok: true };
  });
  router.on("subs.hideNative", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; on?: boolean };
    for (const frameId of router.framesOf(p.tabId)) {
      await router.handle(env("subs.hideNative", { on: p.on !== false }, { kind: "frame", tabId: p.tabId, frameId }), { kind: "background" }).catch(() => undefined);
    }
    return { ok: true };
  });
  router.on("blurmask.set", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const p = m.payload as { tabId: number; on?: boolean };
    for (const frameId of router.framesOf(p.tabId)) {
      await router.handle(env("blurmask.set", { on: p.on !== false }, { kind: "frame", tabId: p.tabId, frameId }), { kind: "background" }).catch(() => undefined);
    }
    return { ok: true };
  });
  // On-video overlay (content/overlay): the panel pushes the current line, glosses and the on/off state to every frame.
  router.on("overlay.push", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const { tabId, ...update } = m.payload as { tabId: number } & Record<string, unknown>;
    for (const frameId of router.framesOf(tabId)) {
      await router.handle(env("overlay.update", update, { kind: "frame", tabId, frameId }), { kind: "background" }).catch(() => undefined);
    }
    return { ok: true };
  });
}
