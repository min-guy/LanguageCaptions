import type { EngineConnection } from "./engine-connection.js";
import type { OffscreenManager } from "./offscreen.js";
import type { MessageRouter } from "./router.js";

/** Handed to every auto-discovered background module (`session/index.ts`, `activate.ts`, `plugins/<x>/index.ts`). */
export interface BackgroundContext {
  router: MessageRouter;
  engine: EngineConnection;
  offscreen: OffscreenManager;
}

/** A background module exports `setup` (or a default function) taking the context. */
export type BackgroundModule = { setup?: (ctx: BackgroundContext) => void; default?: (ctx: BackgroundContext) => void };
