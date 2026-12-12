import type { OffscreenModule } from "@lla/adapters-core";
import type { Envelope } from "../shared/protocol.js";

export interface OffscreenHostDeps {
  /** Turn a tabCapture stream id into a MediaStream (real: getUserMedia chromeMediaSource "tab"). */
  getStream?(streamId: string, constraints: "tab-audio" | "tab-audio-video"): Promise<MediaStream>;
}

/** Routes start/stop/message commands from the background to `OffscreenModule`s by id (A3.3, E3). */
export class OffscreenHost {
  private readonly byId = new Map<string, OffscreenModule>();
  private readonly active = new Map<string, MediaStream | null>();

  constructor(modules: OffscreenModule[], private readonly deps: OffscreenHostDeps = {}) {
    for (const m of modules) this.byId.set(m.id, m);
  }

  get moduleIds(): string[] { return [...this.byId.keys()].sort(); }
  isActive(id: string): boolean { return this.active.has(id); }

  async handle(msg: Envelope): Promise<unknown> {
    const p = (msg.payload ?? {}) as { module?: string; streamId?: string; constraints?: "tab-audio" | "tab-audio-video"; message?: unknown };
    if (msg.type === "offscreen.list") return { ok: true, modules: this.moduleIds, active: [...this.active.keys()].sort() };
    const mod = p.module ? this.byId.get(p.module) : undefined;
    if (!mod) return { ok: false, error: `unknown offscreen module: ${p.module}` };
    try {
      switch (msg.type) {
        case "offscreen.start": {
          if (this.active.has(mod.id)) return { ok: false, error: "already started" };
          let stream: MediaStream | null = null;
          if (p.streamId) {
            if (!this.deps.getStream) return { ok: false, error: "no stream support" };
            stream = await this.deps.getStream(p.streamId, p.constraints ?? "tab-audio");
          }
          await mod.onStart(stream);
          this.active.set(mod.id, stream);
          return { ok: true };
        }
        case "offscreen.stop": {
          if (!this.active.has(mod.id)) return { ok: true, wasActive: false };
          const stream = this.active.get(mod.id);
          this.active.delete(mod.id);
          await mod.onStop();
          stream?.getTracks().forEach((t) => t.stop());
          return { ok: true, wasActive: true };
        }
        case "offscreen.message":
          return { ok: true, result: await mod.onMessage(p.message) };
        default:
          return { ok: false, error: `unknown command ${msg.type}` };
      }
    } catch (e) {
      return { ok: false, error: (e as Error).message };
    }
  }
}

/** Real tabCapture stream from a stream id (audio also routed to the speakers by modules, E2). */
export function chromeGetStream(streamId: string, constraints: "tab-audio" | "tab-audio-video"): Promise<MediaStream> {
  const mandatory = { chromeMediaSource: "tab", chromeMediaSourceId: streamId };
  return navigator.mediaDevices.getUserMedia({
    audio: { mandatory } as never,
    video: constraints === "tab-audio-video" ? ({ mandatory } as never) : false,
  });
}
