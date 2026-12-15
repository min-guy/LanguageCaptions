/** Dictionary drawer for a clicked word: senses, state buttons, mining and AI definition. */
import type { LookupResult, WordState } from "@lla/shared-types";
import { Badge, Button, Drawer } from "@lla/ui-kit";
import { CueText } from "./CueText.js";
import type { PanelContext } from "./types.js";
import type { Cue } from "@lla/shared-types";

export type LookupStatus = "loading" | "ok" | "error";
export interface LookupData { cue: Cue; tokenIndex: number; status: LookupStatus; result: LookupResult | null; error?: string }

const STATES: Array<{ n: number; state: WordState; label: string }> = [
  { n: 1, state: "unknown", label: "unknown" },
  { n: 2, state: "learning", label: "learning" },
  { n: 3, state: "known", label: "known" },
  { n: 4, state: "ignored", label: "ignore" },
];

export interface LookupDrawerProps {
  data: LookupData | null;
  ctx: PanelContext;
  currentState: WordState | null;
  onSetState(s: WordState): void;
  onClose(): void;
}

export function LookupDrawer({ data, ctx, currentState, onSetState, onClose }: LookupDrawerProps) {
  const r = data?.result ?? null;
  const tok = r?.token ?? data?.cue.tokens?.[data.tokenIndex];
  const entry = r?.entries[0];
  const title = tok ? (
    <span>
      <span lang={ctx.track?.lang} className="lla-lookup-word">{tok.lemma || tok.surface}</span>
      {(entry?.reading ?? tok.reading) ? <span className="lla-dim"> [{entry?.reading ?? tok.reading}]</span> : null}
      {tok.pos ? <span className="lla-dim"> {tok.pos}</span> : null}
      {entry?.freqRank !== undefined ? <span className="lla-dim"> · #{entry.freqRank}</span> : null}
      {entry?.pitch?.length ? <> {entry.pitch.map((n) => <Pitch key={n} reading={entry.reading ?? entry.lemma} drop={n} />)}</> : null}
    </span>
  ) : "Lookup";
  return (
    <Drawer open={!!data} title={title} onClose={onClose} label="Word lookup">
      {data?.status === "loading" && <p className="lla-dim">Looking up…</p>}
      {data?.status === "error" && <p role="alert" className="lla-error">Lookup failed: {data.error}</p>}
      {r && (
        <div data-testid="lookup-result">
          {tok?.inflection && <p className="lla-dim">{tok.inflection}</p>}
          {!r.entries.length && <p className="lla-dim">No definition in the offline dictionary for this word.</p>}
          {r.entries.map((e, i) => (
            <ol key={i} className="lla-senses">
              {e.senses.map((s, j) => (
                <li key={j}>{s.gloss} <Badge>{s.source}</Badge></li>
              ))}
            </ol>
          ))}
          <p className="lla-dim lla-meta">
            <span data-testid="source-chain">{r.sourceChain.join(" → ")}</span> · seen {r.seenCount}×
          </p>
          {r.examples.slice(0, 2).map((x, i) => (
            <p key={i} className="lla-example">{x.cueText} <span className="lla-dim">— {x.mediaTitle}</span></p>
          ))}
        </div>
      )}
      {data && <div className="lla-lookup-line"><CueText cue={data.cue} lang={ctx.track?.lang ?? "und"} selectedIndex={data.tokenIndex} /></div>}
      <div className="lla-state-buttons" role="group" aria-label="Word state">
        {STATES.map((s) => (
          <Button
            key={s.state}
            size="sm"
            pressed={currentState === s.state}
            data-word-state={s.state}
            disabled={!r || tok?.lemmaId === undefined}
            onClick={() => onSetState(s.state)}
          >
            {s.n} {s.label}
          </Button>
        ))}
      </div>
    </Drawer>
  );
}

const SMALL = new Set([..."ゃゅょぁぃぅぇぉゎャュョァィゥェォヮ"]);

/** Split kana into morae (small kana belong to the mora before; っ, ん and ー are morae of their own). */
export function morae(kana: string): string[] {
  const out: string[] = [];
  for (const ch of kana) {
    if (SMALL.has(ch) && out.length) out[out.length - 1] += ch;
    else out.push(ch);
  }
  return out;
}

/** High (true) / low (false) for each mora of a word with its downstep after mora `drop` (0 = none: heiban). */
export function pitchLevels(count: number, drop: number): boolean[] {
  return Array.from({ length: count }, (_, i) => (drop === 1 ? i === 0 : i > 0 && (drop === 0 || i < drop)));
}

const PATTERN: Record<number, string> = { 0: "heiban (flat)", 1: "atamadaka (high start)" };

/** Japanese pitch accent drawn over the reading: a line over the high morae, a tick where the pitch drops. */
export function Pitch({ reading, drop }: { reading: string; drop: number }) {
  const m = morae(reading);
  const hi = pitchLevels(m.length, drop);
  const name = PATTERN[drop] ?? (drop === m.length ? "odaka (drops after the word)" : "nakadaka (drops inside)");
  return (
    <span className="lla-pitch" data-testid="pitch" title={`Pitch accent [${drop}]: ${name}`} aria-label={`pitch accent ${drop}, ${name}`}>
      {m.map((x, i) => <span key={i} className={[hi[i] ? "h" : "l", drop > 0 && i === drop - 1 ? "drop" : ""].filter(Boolean).join(" ")}>{x}</span>)}
      <span className="lla-dim">[{drop}]</span>
    </span>
  );
}

export interface ExplainData { cue: Cue; status: "loading" | "ok" | "error"; text: string; error?: string }
export function ExplainDrawer({ data, onClose }: { data: ExplainData | null; onClose(): void }) {
  return (
    <Drawer open={!!data} title="Explain" onClose={onClose} label="Explanation">
      {data && <p className="lla-dim lla-example">{data.cue.text}</p>}
      {data?.status === "error" && <p role="alert" className="lla-error">Explain failed: {data.error}</p>}
      {data && <div className="lla-explain-text" data-testid="explain-text">{data.text || (data.status === "loading" ? "…" : "")}</div>}
    </Drawer>
  );
}
