import { memo } from "react";
import type { Cue, Lang, Token, WordState } from "@lla/shared-types";
import { latinPunct, readingFor, rubySpan, showsReading, type ReadingMode, type ReadingStyle } from "./reading.js";

export interface CueTextProps {
  cue: Cue;
  lang: Lang | "und";
  wordState?(t: Token): WordState;
  onTokenClick?(tokenIndex: number): void;
  selectedIndex?: number | null;
  /** When to show readings (furigana / pinyin / romanization). Default: above every word, native script. */
  readings?: ReadingMode;
  readingStyle?: ReadingStyle;
  /** Saved phrases: the words they cover are marked (data-phrase). */
  phrases?: readonly string[] | undefined;
}

/** Character ranges of `text` covered by any of the phrases (case-insensitive). */
export function phraseRanges(text: string, phrases: readonly string[] | undefined): [number, number][] {
  if (!phrases?.length) return [];
  const low = text.toLowerCase();
  const out: [number, number][] = [];
  for (const p of phrases) {
    const q = p.toLowerCase();
    if (!q) continue;
    for (let i = low.indexOf(q); i >= 0; i = low.indexOf(q, i + q.length)) out.push([i, i + q.length]);
  }
  return out;
}

/** All strings are rendered as React text children (never HTML). */
export const CueText = memo(function CueText({ cue, lang, wordState, onTokenClick, selectedIndex, readings = "all", readingStyle = "native", phrases }: CueTextProps) {
  const tokens = cue.tokens;
  const ranges = phraseRanges(cue.text, phrases);
  const inPhrase = (t: Token) => ranges.some(([a, b]) => t.start >= a && t.end <= b);
  if (!tokens || tokens.length === 0) return <span className="lla-cue-text" lang={lang}>{cue.text}</span>;
  const out: React.ReactNode[] = [];
  let cursor = 0;
  tokens.forEach((t, i) => {
    if (t.start > cursor) out.push(cue.text.slice(cursor, t.start));
    cursor = Math.max(cursor, t.end);
    if (!t.isWord) {
      const r = readings === "replace" || readings === "all" || readings === "hover" ? readingFor(lang, t, readingStyle) : undefined;
      const plain = readings === "replace" && readingStyle === "roman" || readings === "replace" && lang !== "ja" ? latinPunct(t.surface) : undefined;
      out.push(<span key={i}>{r && readings !== "replace" ? <ruby>{t.surface}<rp>(</rp><rt>{r}</rt><rp>)</rp></ruby> : r ?? plain ?? t.surface}</span>);
      return;
    }
    const state = wordState ? wordState(t) : (t.state ?? "unknown");
    const rd = showsReading(readings, state) ? readingFor(lang, t, readingStyle) : undefined;
    let inner: React.ReactNode = t.surface;
    if (rd && readings === "replace") {
      const gap = (lang === "ja" || lang === "zh") && tokens[i + 1]?.isWord && tokens[i + 1]!.start === t.end ? " " : "";
      inner = <span className="lla-replaced" title={t.surface}>{rd}{gap}</span>;
    }
    else if (rd) {
      const [a, b, r] = lang === "ja" && readingStyle === "native" ? rubySpan(t.surface, rd) : [0, [...t.surface].length, rd];
      const ch = [...t.surface];
      inner = <>{ch.slice(0, a).join("")}<ruby>{ch.slice(a, b).join("")}<rp>(</rp><rt>{r}</rt><rp>)</rp></ruby>{ch.slice(b).join("")}</>;
    }
    out.push(
      <span
        key={i}
        className="lla-tok"
        data-state={state}
        data-phrase={ranges.length && inPhrase(t) ? "true" : undefined}
        data-selected={selectedIndex === i ? "true" : undefined}
        data-token-index={i}
        role="button"
        tabIndex={0}
        onClick={onTokenClick ? (e) => { e.stopPropagation(); onTokenClick(i); } : undefined}
        onKeyDown={onTokenClick ? (e) => { if (e.key === "Enter") onTokenClick(i); } : undefined}
      >
        {inner}
      </span>,
    );
  });
  return <span className="lla-cue-text" lang={rdLang(lang, readings)} data-readings={readings === "hover" ? "hover" : undefined}>{out}</span>;
});

/** Plain text of a line, romanized word by word in "replace" mode (for the compact transcript rows). */
export function lineText(cue: Cue, lang: Lang | "und", readings: ReadingMode, style: ReadingStyle): string {
  if (readings !== "replace" || !cue.tokens?.length) return cue.text;
  let out = "", cursor = 0;
  for (const t of cue.tokens) {
    if (t.start > cursor) out += cue.text.slice(cursor, t.start);
    cursor = Math.max(cursor, t.end);
    const r = readingFor(lang, t, style);
    const romanized = style === "roman" || lang !== "ja";
    out += r ? r + (romanized ? " " : "") : (romanized ? latinPunct(t.surface) : undefined) ?? t.surface;
  }
  return (out + cue.text.slice(cursor)).replace(/\s+/g, " ").replace(/ ([。、！？.,!?])/g, "$1").trim();
}

const rdLang = (lang: string, readings: ReadingMode) => (readings === "replace" ? undefined : lang);
