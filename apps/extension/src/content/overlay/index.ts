import type { ContentContext } from "../index.js";
import { mainVideo, reparentForFullscreen } from "../dom.js";

/** Current line as sent by the panel (mirrors @lla/side-panel ActiveLine). */
export interface OverlayLine {
  cueId: string;
  lang: string;
  text: string;
  translation?: string;
  tokens: { surface: string; start: number; end: number; isWord: boolean; state: string; reading?: string; ruby?: string; rubyAt?: [number, number, string] }[];
  /** token.ruby goes above the word, or replaces it */
  rubyMode?: "above" | "replace";
  /** text size ×, box width % of the video, height % above the bottom, background opacity */
  style?: { size: number; width: number; pos: number; bg: number };
}
export interface OverlayUpdate { enabled?: boolean; line?: OverlayLine | null; gloss?: { cueId: string; tokenIndex: number; text: string } }

const CSS = `
:host { all: initial; }
.box { position: fixed; z-index: 2147483646; display: none; flex-direction: column; align-items: center; gap: 4px; pointer-events: none;
  font-family: "Noto Sans", "Noto Sans KR", "Noto Sans JP", "Noto Sans SC", system-ui, sans-serif; text-align: center; }
.line { pointer-events: auto; background: rgb(12 12 14 / var(--bg, .82)); color: #fff; padding: .2em .55em; border-radius: .3em; line-height: 1.55;
  font-weight: 600; text-shadow: 0 1px 2px #000; max-width: 100%; }
.tr { pointer-events: auto; background: rgb(12 12 14 / calc(var(--bg, .82) * .75)); color: #ffd166; padding: .1em .5em; border-radius: .3em; font-size: .72em; font-weight: 500; }
rt { font-size: .45em; font-weight: 500; color: rgba(255, 255, 255, .85); letter-spacing: 0; line-height: 1; text-shadow: 0 1px 2px #000; }
.line[data-ruby="above"] { line-height: 2.2; padding-top: .15em; }
.line, .tr { word-break: keep-all; overflow-wrap: break-word; }
.w { cursor: pointer; border-bottom: .12em solid transparent; border-radius: .1em; padding: 0 .04em; }
.w:hover { background: rgba(255, 255, 255, .18); }
.w[data-s="unknown"] { border-bottom-color: #ff6b6b; }
.w[data-s="learning"] { border-bottom-color: #ffb02e; }
.w[data-s="ignored"] { border-bottom: .12em dotted #888; }
.pop { position: absolute; transform: translate(-50%, -100%); pointer-events: none; background: #1d2027; color: #e8eaf0; border: 1px solid #343945;
  border-radius: 8px; padding: 6px 10px; font-size: 14px; font-weight: 500; white-space: nowrap; max-width: 360px; overflow: hidden; text-overflow: ellipsis;
  box-shadow: 0 6px 24px rgba(0, 0, 0, .5); text-shadow: none; }
.pop b { color: #ff8a3d; margin-right: 6px; }
.open { pointer-events: auto; position: absolute; right: 0; bottom: 0; font: 600 13px system-ui, sans-serif; color: #fff; background: rgba(12, 12, 14, .7);
  border: 0; border-radius: 6px; padding: 4px 8px; cursor: pointer; opacity: 0; transition: opacity .15s; }
.box:hover .open, .open:focus { opacity: .85; }
`;

/**
 * On-video dual subtitles (Lingopie-style): the current line with word-state underlines and the translation under it.
 * Hovering a word asks the panel for a short gloss; clicking opens the full lookup in the panel. Hovering the line
 * pauses the video and leaving resumes it. Driven entirely by `overlay.update` messages from the panel.
 */
export default function overlayModule(ctx: ContentContext): void {
  let host: HTMLDivElement | null = null;
  let box: HTMLDivElement, lineEl: HTMLDivElement, trEl: HTMLDivElement, pop: HTMLDivElement;
  let enabled = false;
  let line: OverlayLine | null = null;
  let timer = 0;
  let hoverTimer = 0;
  let pausedByUs = false;

  const build = () => {
    host = document.createElement("div");
    host.setAttribute("data-lla-overlay", "");
    const root = host.attachShadow({ mode: "open" });
    const style = document.createElement("style");
    style.textContent = CSS;
    box = document.createElement("div"); box.className = "box";
    lineEl = document.createElement("div"); lineEl.className = "line";
    trEl = document.createElement("div"); trEl.className = "tr";
    pop = document.createElement("div"); pop.className = "pop"; pop.hidden = true;
    const open = document.createElement("button");
    open.className = "open"; open.textContent = "⇤ panel"; open.title = "Show the study panel";
    open.addEventListener("click", (e) => { e.stopPropagation(); void ctx.send("panel.open", {}, { kind: "background" }); });
    box.append(pop, lineEl, trEl, open);
    root.append(style, box);
    reparentForFullscreen(host);
    lineEl.addEventListener("mouseenter", () => { const v = mainVideo(); if (v && !v.paused) { v.pause(); pausedByUs = true; } });
    lineEl.addEventListener("mouseleave", () => {
      clearTimeout(hoverTimer); pop.hidden = true;
      const v = mainVideo(); if (pausedByUs && v) void v.play().catch(() => undefined); pausedByUs = false;
    });
  };

  const place = () => {
    const v = mainVideo();
    if (!host || !enabled || !line || !v) { if (box) box.style.display = "none"; return; }
    const r = v.getBoundingClientRect();
    const st = line.style ?? { size: 1, width: 90, pos: 10, bg: 0.82 };
    const w = r.width * Math.min(100, Math.max(20, st.width)) / 100;
    Object.assign(box.style, {
      display: "flex", left: `${r.left + (r.width - w) / 2}px`, width: `${w}px`,
      bottom: `${window.innerHeight - r.bottom + r.height * st.pos / 100}px`,
      fontSize: `${Math.max(16, Math.min(40, r.height * 0.048)) * st.size}px`,
    });
    box.style.setProperty("--bg", String(st.bg));
  };

  const render = () => {
    if (!host) return;
    lineEl.replaceChildren();
    pop.hidden = true;
    if (!line) { place(); return; }
    const cur = line;
    let cursor = 0;
    cur.tokens.forEach((t, i) => {
      if (t.start > cursor) lineEl.append(cur.text.slice(cursor, t.start));
      cursor = Math.max(cursor, t.end);
      if (!t.isWord) {
        if (t.ruby && cur.rubyMode === "above") {
          const rb = document.createElement("ruby"), rt = document.createElement("rt");
          rt.textContent = t.ruby; rb.append(t.surface, rt); lineEl.append(rb);
        } else lineEl.append(t.ruby && cur.rubyMode === "replace" ? t.ruby : t.surface);
        return;
      }
      const w = document.createElement("span");
      w.className = "w"; w.dataset.s = t.state; w.lang = cur.lang;
      if (t.ruby && cur.rubyMode === "replace") {
        // romanized text runs together in ja/zh: space the words
        w.textContent = t.ruby + (/^(ja|zh)$/.test(cur.lang) && cur.tokens[i + 1]?.start === t.end && cur.tokens[i + 1]?.isWord ? " " : "");
        w.title = t.surface;
      } else if (t.ruby) {
        const ch = [...t.surface];
        const [a, b, r] = t.rubyAt ?? [0, ch.length, t.ruby];
        const rb = document.createElement("ruby");
        const rt = document.createElement("rt");
        rt.textContent = r;
        rb.append(ch.slice(a, b).join(""), rt);
        w.append(ch.slice(0, a).join(""), rb, ch.slice(b).join(""));
      } else w.textContent = t.surface;
      w.addEventListener("mouseenter", () => {
        clearTimeout(hoverTimer);
        hoverTimer = window.setTimeout(() => {
          showPop(w, t.reading ? `${t.surface} (${t.reading})` : t.surface, "…");
          void ctx.send("overlay.hover", { cueId: cur.cueId, tokenIndex: i, text: cur.text, lang: cur.lang }, { kind: "panel" });
        }, 180);
      });
      w.addEventListener("click", (e) => {
        e.stopPropagation(); e.preventDefault();
        void ctx.send("overlay.click", { cueId: cur.cueId, tokenIndex: i }, { kind: "panel" });
      });
      lineEl.append(w);
    });
    if (cursor < cur.text.length) lineEl.append(cur.text.slice(cursor));
    if (!cur.tokens.length) lineEl.textContent = cur.text;
    if (cur.rubyMode === "above" && cur.tokens.some((t) => t.ruby)) lineEl.dataset.ruby = "above"; else delete lineEl.dataset.ruby;
    trEl.textContent = cur.translation ?? "";
    trEl.style.display = cur.translation ? "" : "none";
    place();
  };

  let popFor = "";
  const showPop = (w: HTMLElement, word: string, gloss: string) => {
    const br = box.getBoundingClientRect(), wr = w.getBoundingClientRect();
    popFor = word;
    pop.replaceChildren(Object.assign(document.createElement("b"), { textContent: word }), gloss);
    pop.style.left = `${wr.left - br.left + wr.width / 2}px`;
    pop.style.top = `${wr.top - br.top - 6}px`;
    pop.hidden = false;
  };

  ctx.onMessage((type, payload) => {
    if (type !== "overlay.update") return undefined;
    const p = (payload ?? {}) as OverlayUpdate;
    if (p.enabled !== undefined) enabled = p.enabled;
    if (p.line !== undefined) line = p.line;
    if (p.gloss && line && p.gloss.cueId === line.cueId && !pop?.hidden) {
      pop.replaceChildren(Object.assign(document.createElement("b"), { textContent: popFor }), p.gloss.text);
      return { ok: true };
    }
    if (!enabled) { clearInterval(timer); host?.remove(); host = null; return { ok: true }; }
    if (!mainVideo()) return undefined;
    if (!host) { build(); clearInterval(timer); timer = window.setInterval(place, 250); }
    if (p.line !== undefined) render(); else place();
    return { ok: true };
  });
  document.addEventListener("fullscreenchange", () => { if (host) { reparentForFullscreen(host); place(); } });
}
