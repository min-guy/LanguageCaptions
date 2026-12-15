import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { Cue } from "@lla/shared-types";
import { Button } from "@lla/ui-kit";
import type { PanelContext, TabDefinition } from "../../types.js";
import { CueText, lineText } from "../../CueText.js";
import { fmtTime } from "../../utils.js";

const OVERSCAN = 6;

/** The words selected in a line (2+ characters, part of the line), for "Save phrase". */
export function selectedPhrase(lineText: string): string | null {
  const t = (typeof window !== "undefined" ? window.getSelection()?.toString() ?? "" : "").replace(/\s+/g, " ").trim();
  return t.length >= 2 && t.length <= 120 && lineText.replace(/\s+/g, " ").includes(t) ? t : null;
}

interface RowProps {
  cue: Cue;
  top: number;
  height: number;
  kind: "past" | "future";
  hidden: boolean;
  mined: boolean;
  dots: number;
  /** Row text (romanized in "replace" mode). */
  text: string;
  onSeek(cue: Cue): void;
}

/** Past/upcoming row: one line, fixed height (so windowing math is O(1)). */
const Row = memo(function Row({ cue, top, height, kind, hidden, mined, dots, text, onSeek }: RowProps) {
  return (
    <div
      className="lla-row"
      data-kind={kind}
      data-cue-id={cue.id}
      role="button"
      tabIndex={-1}
      style={{ transform: `translateY(${top}px)`, height }}
      onClick={() => onSeek(cue)}
      title={`${fmtTime(cue.startMs)}: jump to this line`}
    >
      <span className="lla-row-play" aria-hidden="true">▶</span>
      <span className={hidden ? "lla-row-text lla-row-hidden" : "lla-row-text"}>{hidden ? "░".repeat(Math.min(24, Math.max(4, cue.text.length))) : text}</span>
      {dots > 0 && <span className="lla-dots" aria-label={`${dots} unknown words`}>{"•".repeat(Math.min(dots, 5))}</span>}
      {mined && <span className="lla-star" aria-label="Mined">★</span>}
    </div>
  );
});

function CurrentLine({ ctx, cue, top, onHeight }: { ctx: PanelContext; cue: Cue; top: number; onHeight(h: number): void }) {
  const ref = useRef<HTMLDivElement>(null);
  const [revealed, setRevealed] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  useEffect(() => setPicked(null), [cue.id]);
  const lang = ctx.textLang;
  const tr = ctx.settings.translation ? ctx.translationFor(cue) : undefined;
  const mode = ctx.mode;
  const isRevealed = revealed === cue.id;

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => { const h = el.offsetHeight; if (h > 0) onHeight(h); };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [onHeight, cue.id]);

  return (
    <div ref={ref} className="lla-current" data-cue-id={cue.id} aria-current="true" style={{ transform: `translateY(${top}px)` }}>
      <div className="lla-current-main" onMouseUp={() => setPicked(selectedPhrase(cue.text))} onKeyUp={() => setPicked(selectedPhrase(cue.text))}>
        {mode.listen && ctx.cues[ctx.activeIndex]?.id === cue.id && !isRevealed ? (
          <button className="lla-listen-hidden" aria-label="Reveal line" onClick={() => setRevealed(cue.id)}>listen…</button>
        ) : (
          <CueText
            cue={cue}
            lang={lang}
            wordState={ctx.wordState}
            readings={ctx.settings.readings ?? "unknown"}
            readingStyle={ctx.settings.readingStyle ?? "native"}
            onTokenClick={(i) => ctx.openLookup(cue, i)}
            selectedIndex={ctx.selected?.cueId === cue.id ? ctx.selected.tokenIndex : null}
            phrases={ctx.phrases}
          />
        )}
      </div>
      {tr !== undefined && (
        mode.hidden && !isRevealed ? (
          <button type="button" className="lla-tr-reveal" onClick={() => setRevealed(cue.id)}>Show translation</button>
        ) : (
          <div
            className={["lla-translation", mode.className, isRevealed ? "lla-revealed" : ""].filter(Boolean).join(" ")}
            data-mode={mode.id}
            tabIndex={mode.revealOnHover ? 0 : undefined}
            onClick={() => setRevealed(cue.id)}
          >
            {tr}
          </div>
        )
      )}
      <div className="lla-current-actions">
        <Button size="sm" variant="ghost" onClick={() => ctx.replay(cue)} aria-label="Replay line" title="Replay line (R)">↻ Replay</Button>
        <Button size="sm" variant="ghost" onClick={() => ctx.mine(cue)} aria-label="Mine line" title="Save line as a flashcard (M)" pressed={ctx.mined.has(cue.id)}>{ctx.mined.has(cue.id) ? "★ Saved" : "☆ Save"}</Button>
        <Button size="sm" variant="ghost" onClick={() => ctx.explain(cue)} aria-label="Explain line" title="Explain the grammar (E)">💡 Explain</Button>
        {ctx.savePhrase && picked && (
          <Button size="sm" variant="ghost" aria-label="Save phrase" title="Save the selected words as one phrase"
            onClick={() => { ctx.savePhrase!(cue, picked); setPicked(null); window.getSelection()?.removeAllRanges(); }}>
            ＋ Save “{picked.length > 24 ? `${picked.slice(0, 23)}…` : picked}”
          </Button>
        )}
      </div>
    </div>
  );
}

function Transcript({ ctx }: { ctx: PanelContext }) {
  const { cues, activeIndex, anchorIndex, settings } = ctx;
  const scroller = useRef<HTMLDivElement>(null);
  const rowH = Math.round(40 * settings.fontScale);
  const [viewH, setViewH] = useState(0);
  const [scrollTop, setScrollTop] = useState(0);
  const [curH, setCurH] = useState(Math.round(150 * settings.fontScale));
  const [follow, setFollow] = useState(true);

  const n = cues.length;
  const ex = activeIndex;
  const extra = ex >= 0 ? Math.max(0, curH - rowH) : 0;
  const total = n * rowH + extra;
  const offsetOf = useCallback((i: number) => i * rowH + (ex >= 0 && i > ex ? extra : 0), [rowH, ex, extra]);

  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const measure = () => setViewH(el.clientHeight);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const h = viewH || 600;
  // First visible row from scrollTop (accounting for the expanded current row).
  let first = Math.floor(scrollTop / rowH);
  if (ex >= 0 && scrollTop > offsetOf(ex) + curH) first = Math.floor((scrollTop - extra) / rowH);
  first = Math.max(0, Math.min(n - 1, first));
  const start = Math.max(0, first - OVERSCAN);
  const end = Math.min(n - 1, first + Math.ceil((h + extra) / rowH) + OVERSCAN);

  // Auto-scroll to the current line.
  const target = anchorIndex >= 0 ? Math.max(0, offsetOf(anchorIndex) - h * 0.3) : 0;
  useEffect(() => {
    const el = scroller.current;
    if (!follow || !el) return;
    el.scrollTop = target;
    setScrollTop(target);
  }, [follow, target, curH, rowH]);

  const stop = () => setFollow(false);
  const onSeek = useCallback((cue: Cue) => ctx.seekToCue(cue), [ctx.seekToCue]); // eslint-disable-line react-hooks/exhaustive-deps

  const dotsFor = (cue: Cue): number => {
    if (!cue.tokens) return 0;
    let c = 0;
    for (const t of cue.tokens) if (t.isWord && ctx.wordState(t) === "unknown") c++;
    return c;
  };

  const rows: React.ReactNode[] = [];
  {
    for (let i = start; i <= end; i++) {
      const cue = cues[i]!;
      if (i === ex) {
        rows.push(<CurrentLine key={cue.id} ctx={ctx} cue={cue} top={offsetOf(i)} onHeight={setCurH} />);
        continue;
      }
      const kind = i < anchorIndex || (i === anchorIndex && ex < 0) ? "past" : "future";
      const futureHidden = kind === "future" && (settings.upcoming === "hide" || settings.study);
      rows.push(
        <Row key={cue.id} cue={cue} top={offsetOf(i)} height={rowH} kind={kind} hidden={futureHidden} mined={ctx.mined.has(cue.id)} dots={futureHidden ? 0 : dotsFor(cue)} onSeek={onSeek}
          text={lineText(cue, ctx.textLang, settings.readings ?? "unknown", settings.readingStyle ?? "native")} />,
      );
    }
  }

  return (
    <div className="lla-transcript" data-testid="transcript" data-study={settings.study ? "true" : undefined}>
      <div
        ref={scroller}
        className="lla-scroller"
        data-testid="transcript-scroller"
        style={{ fontSize: `${14 * settings.fontScale}px`, ["--lla-row-h" as string]: `${rowH}px` }}
        onScroll={(e) => setScrollTop((e.currentTarget as HTMLDivElement).scrollTop)}
        onWheel={stop}
        onTouchMove={stop}
        onPointerDown={(e) => { if (e.target === e.currentTarget) stop(); }}
      >
        {n === 0 && <div className="lla-empty lla-dim">No subtitles yet. Pick a source in the header, or start Whisper.</div>}
        <div className="lla-spacer" style={{ height: total }}>{rows}</div>
      </div>
      {!follow && (
        <button type="button" className="lla-chip lla-back-chip" onClick={() => setFollow(true)}>↓ Back to now</button>
      )}
    </div>
  );
}

const tab: TabDefinition = { id: "transcript", label: "Transcript", order: 0, component: Transcript };
export default tab;
