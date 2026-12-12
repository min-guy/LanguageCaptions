import { HIDE_NATIVE_SUBS_CSS } from "@lla/adapters-capture";
import type { ContentContext } from "../index.js";

/** 6A: hide the page player's own subtitles while the panel shows them (any frame). */
export default function playersModule(ctx: ContentContext): void {
  let style: HTMLStyleElement | null = null;
  ctx.onMessage((type, payload) => {
    if (type !== "subs.hideNative") return undefined;
    const on = (payload as { on?: boolean } | undefined)?.on !== false;
    if (on && !style) { style = document.createElement("style"); style.textContent = HIDE_NATIVE_SUBS_CSS; (document.head ?? document.documentElement).append(style); }
    if (!on && style) { style.remove(); style = null; }
    return { ok: true };
  });
}
