/** On-video subtitles for the desktop player (same look as the browser extension's overlay): the current
 * line with word-state underlines, the translation under it, hover a word for a quick gloss, click it for
 * the full lookup in the panel. Hovering the line pauses the video; leaving resumes it. */
import { useEffect, useRef, useState } from "react";
import { DEFAULT_SUB_STYLE, type ActiveLine } from "@lla/side-panel";
import type { EngineClient } from "@lla/engine-client";

interface Props {
  line: ActiveLine | null;
  showTranslation: boolean;
  client: EngineClient;
  helpLang: string;
  video: () => HTMLVideoElement | null;
  onWord(cueId: string, tokenIndex: number): void;
}

export function VideoSubs({ line, showTranslation, client, helpLang, video, onWord }: Props) {
  const [gloss, setGloss] = useState<{ key: string; text: string }>();
  const [hover, setHover] = useState<number | null>(null);
  const pausedByUs = useRef(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const [anchor, setAnchor] = useState<{ x: number; y: number }>();
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => { setHover(null); setGloss(undefined); }, [line?.cueId]);
  if (!line) return null;

  const enterLine = () => { const v = video(); if (v && !v.paused) { v.pause(); pausedByUs.current = true; } };
  const leaveLine = () => {
    setHover(null);
    const v = video();
    if (v && pausedByUs.current) void v.play().catch(() => undefined);
    pausedByUs.current = false;
  };
  const hoverWord = (i: number, el: HTMLElement) => {
    setHover(i);
    // the gloss box lives outside the subtitle line (inside it, it changed where the line wrapped)
    const box = boxRef.current?.getBoundingClientRect(), r = el.getBoundingClientRect();
    if (box) {
      const half = Math.min(180, box.width / 2); // keep the (≤360px) gloss box inside the subtitle area
      setAnchor({ x: Math.min(Math.max(r.left - box.left + r.width / 2, half), box.width - half), y: r.top - box.top });
    }
    clearTimeout(timer.current);
    const key = `${line.cueId}:${i}`;
    if (gloss?.key === key) return;
    timer.current = setTimeout(() => {
      void client.lookup({ lang: line.lang as never, cueText: line.text, tokenIndex: i, helpLang: helpLang as never })
        .then((r) => {
          const gs = r.entries.flatMap((e) => e.senses.map((s) => s.gloss)).slice(0, 2);
          setGloss({ key, text: gs.length ? gs.join("; ") : (r.token.inflection ?? "not in the dictionary yet") });
        }, () => undefined);
    }, 180);
  };

  const parts: React.ReactNode[] = [];
  let pos = 0;
  line.tokens.forEach((t, i) => {
    if (t.start > pos) parts.push(line.text.slice(pos, t.start));
    if (t.isWord) {
      const tok = line.tokens[i]!;
      parts.push(
        <span key={i} className="vs-w" data-s={tok.state} onMouseEnter={(e) => hoverWord(i, e.currentTarget)}
          onClick={(e) => { e.stopPropagation(); onWord(line.cueId, i); }}>
          {tok.ruby && line.rubyMode === "replace"
            ? <span title={tok.surface}>{tok.ruby}{/^(ja|zh)$/.test(line.lang) && line.tokens[i + 1]?.start === tok.end && line.tokens[i + 1]?.isWord ? " " : ""}</span>
            : tok.ruby ? rubyEl(tok.surface, tok.rubyAt ?? [0, [...tok.surface].length, tok.ruby]) : tok.surface}
        </span>,
      );
    } else parts.push(!t.ruby ? line.text.slice(t.start, t.end) : line.rubyMode === "replace" ? t.ruby
      : <ruby key={i}>{t.surface}<rt>{t.ruby}</rt></ruby>);
    pos = Math.max(pos, t.end);
  });
  if (pos < line.text.length) parts.push(line.text.slice(pos));

  const st = line.style ?? DEFAULT_SUB_STYLE;
  return (
    <div className="vs" ref={boxRef} data-testid="video-subs" onMouseEnter={enterLine} onMouseLeave={leaveLine}
      style={{ "--vs-size": st.size, "--vs-bg": st.bg, width: `${st.width}%`, bottom: `calc(52px + ${st.pos}%)` } as React.CSSProperties}>
      <div className="vs-line" lang={line.lang} data-ruby={line.rubyMode !== "replace" && line.rubyMode && line.tokens.some((t) => t.ruby) ? "above" : undefined} data-readings={line.rubyMode === "hover" ? "hover" : undefined}>{parts}</div>
      {showTranslation && line.translation && <div className="vs-tr">{line.translation}</div>}
      {hover !== null && anchor && line.tokens[hover] && (
        <div className="vs-pop" role="tooltip" style={{ left: anchor.x, top: anchor.y }}>
          <b>{line.tokens[hover].surface}{line.tokens[hover].reading && line.tokens[hover].reading !== line.tokens[hover].surface ? ` (${line.tokens[hover].reading})` : ""}</b>{" "}
          {gloss?.key === `${line.cueId}:${hover}` ? gloss.text : "…"}
        </div>
      )}
    </div>
  );
}

/** Furigana over part of a word (kana around it stays plain). */
function rubyEl(surface: string, [a, b, r]: [number, number, string]) {
  const ch = [...surface];
  return <>{ch.slice(0, a).join("")}<ruby>{ch.slice(a, b).join("")}<rt>{r}</rt></ruby>{ch.slice(b).join("")}</>;
}
