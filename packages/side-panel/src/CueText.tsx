import { memo } from "react";
import type { Cue, Lang, Token, WordState } from "@lla/shared-types";
import { needsRuby } from "./utils.js";

export interface CueTextProps {
  cue: Cue;
  lang: Lang | "und";
  wordState?(t: Token): WordState;
  onTokenClick?(tokenIndex: number): void;
  selectedIndex?: number | null;
}

/** All strings are rendered as React text children (never HTML). */
export const CueText = memo(function CueText({ cue, lang, wordState, onTokenClick, selectedIndex }: CueTextProps) {
  const tokens = cue.tokens;
  if (!tokens || tokens.length === 0) return <span className="lla-cue-text" lang={lang}>{cue.text}</span>;
  const out: React.ReactNode[] = [];
  let cursor = 0;
  tokens.forEach((t, i) => {
    if (t.start > cursor) out.push(cue.text.slice(cursor, t.start));
    cursor = Math.max(cursor, t.end);
    if (!t.isWord) { out.push(<span key={i}>{t.surface}</span>); return; }
    const state = wordState ? wordState(t) : (t.state ?? "unknown");
    const inner = needsRuby(lang, t) ? (
      <ruby>
        {t.surface}
        <rp>(</rp><rt>{t.reading}</rt><rp>)</rp>
      </ruby>
    ) : t.surface;
    out.push(
      <span
        key={i}
        className="lla-tok"
        data-state={state}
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
  return <span className="lla-cue-text" lang={lang}>{out}</span>;
});
