/**
 * MAIN-world installers (5A: fetch/XHR hook, player hooks). Auto-discovered: add `installers/<name>.ts` exporting
 * `default(post)`. Installs NOTHING yet. Runs in the page's world: no extension APIs, no trust.
 */
import { MAIN_WORLD_CHANNEL } from "../shared/protocol.js";

export type Post = (type: string, payload?: unknown) => void;

const installers = import.meta.glob<{ default?: (post: Post) => void }>("./installers/*.ts", { eager: true });

export function installMainWorld(win: Window = window): void {
  const post: Post = (type, payload) => win.postMessage({ channel: MAIN_WORLD_CHANNEL, v: 1, type, payload }, "*");
  for (const k of Object.keys(installers).sort()) installers[k]?.default?.(post);
}
