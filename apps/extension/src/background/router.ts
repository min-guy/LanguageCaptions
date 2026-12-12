import { env, isEnvelope, type Envelope, type Origin, type Target } from "../shared/protocol.js";

/** A connected side-panel / pop-out page (chrome.runtime.Port subset). */
export interface PanelPort {
  postMessage(message: unknown): void;
  disconnect(): void;
}

export interface RouterDeps {
  /** Deliver to a content-script frame (chrome.tabs.sendMessage with {frameId}). */
  sendToFrame(tabId: number, frameId: number | undefined, message: Envelope): Promise<unknown>;
  /** Deliver to the offscreen document (creating it first if needed). */
  sendToOffscreen(message: Envelope): Promise<unknown>;
}

export type Handler = (message: Envelope, from: Origin) => unknown | Promise<unknown>;

/**
 * Routing skeleton (5B fills in sessions): frames <-> background <-> side panel / offscreen.
 *  - messages without `to` (or `to: background`) are dispatched to handlers registered with `on(type)` (`"ns.*"` wildcard ok);
 *  - `to: frame` / `panel` / `offscreen` are relayed.
 * `from` is always overwritten by the router from the transport (sender), never trusted from the payload.
 * Frames (untrusted pages' content scripts) may only talk to the background, to the panel of their own tab, and to
 * frames of their own tab; they can never reach the offscreen document or other tabs.
 */
export class MessageRouter {
  private handlers = new Map<string, Handler>();
  private frames = new Map<number, Set<number>>();
  private panels = new Map<PanelPort, { tabId?: number }>();

  constructor(private readonly deps: RouterDeps) {}

  /** Register a handler for a message type (exact) or namespace (`"session.*"`). Last registration wins. */
  on(type: string, handler: Handler): () => void {
    this.handlers.set(type, handler);
    return () => { if (this.handlers.get(type) === handler) this.handlers.delete(type); };
  }

  // ---- frame registry (by tabId / frameId)
  registerFrame(tabId: number, frameId: number): void {
    let s = this.frames.get(tabId);
    if (!s) this.frames.set(tabId, (s = new Set()));
    s.add(frameId);
  }
  removeFrame(tabId: number, frameId: number): void {
    const s = this.frames.get(tabId);
    s?.delete(frameId);
    if (s && s.size === 0) this.frames.delete(tabId);
  }
  removeTab(tabId: number): void { this.frames.delete(tabId); }
  framesOf(tabId: number): number[] { return [...(this.frames.get(tabId) ?? [])].sort((a, b) => a - b); }

  // ---- panel registry
  attachPanel(port: PanelPort, tabId?: number): void { this.panels.set(port, tabId !== undefined ? { tabId } : {}); }
  detachPanel(port: PanelPort): void { this.panels.delete(port); }
  panelCount(): number { return this.panels.size; }
  /** Tell a panel which tab it is attached to (panel.hello). */
  setPanelTab(port: PanelPort, tabId: number | undefined): void { if (this.panels.has(port)) this.panels.set(port, tabId !== undefined ? { tabId } : {}); }

  /** Push to all panels (or those bound to `tabId`, plus unbound ones). */
  toPanels(message: Envelope, tabId?: number): number {
    let n = 0;
    for (const [port, p] of this.panels) {
      if (tabId !== undefined && p.tabId !== undefined && p.tabId !== tabId) continue;
      try { port.postMessage(message); n++; } catch { this.panels.delete(port); }
    }
    return n;
  }

  /** Entry point for every inbound message. Returns the handler's response or relay result. */
  async handle(raw: unknown, from: Origin): Promise<unknown> {
    if (!isEnvelope(raw)) return { ok: false, error: "not an envelope" };
    const msg: Envelope = { ...raw, from };
    const to: Target = msg.to ?? { kind: "background" };

    switch (to.kind) {
      case "background":
        return this.dispatch(msg, from);
      case "panel": {
        if (from.kind === "frame") { // frames can only reach the panel of their own tab
          const n = this.toPanels(msg, from.tabId);
          return { ok: true, delivered: n };
        }
        return { ok: true, delivered: this.toPanels(msg, to.tabId) };
      }
      case "frame": {
        if (from.kind === "frame") {
          if (to.tabId !== from.tabId) return { ok: false, error: "forbidden" };
        } else if (from.kind !== "panel" && from.kind !== "background" && from.kind !== "offscreen") {
          return { ok: false, error: "forbidden" };
        }
        return this.deps.sendToFrame(to.tabId, to.frameId, msg);
      }
      case "offscreen":
        if (from.kind === "frame") return { ok: false, error: "forbidden" };
        return this.deps.sendToOffscreen(msg);
    }
  }

  private async dispatch(msg: Envelope, from: Origin): Promise<unknown> {
    const h = this.handlers.get(msg.type) ?? this.handlers.get(msg.type.replace(/\.[^.]*$/, ".*"));
    if (!h) return { ok: false, error: `no handler for ${msg.type}` };
    try {
      return await h(msg, from);
    } catch (e) {
      return { ok: false, error: (e as Error).message };
    }
  }
}

/** Convenience: broadcast an event envelope to panels. */
export const panelEvent = <T>(type: string, payload?: T) => env(type, payload, { kind: "panel" });
