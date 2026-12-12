import type { Cue, Token, WordState } from "@lla/shared-types";
import { useMemo, useState } from "react";
import type { PanelContext, TabDefinition } from "../../types.js";

export interface WordRow { lemmaId: number; lemma: string; reading?: string; count: number; state: WordState; first: { cue: Cue; tokenIndex: number } }

/** Words of this track by frequency; unknown ones first ("learn these first" = most frequent unknown words). */
export function wordRows(cues: readonly Cue[], stateOf: (t: Token) => WordState): { rows: WordRow[]; coverage: number } {
  const by = new Map<number, WordRow>();
  let total = 0, known = 0;
  for (const cue of cues) {
    (cue.tokens ?? []).forEach((t, i) => {
      if (!t.isWord || t.lemmaId === undefined) return;
      const st = stateOf(t);
      total++;
      if (st === "known" || st === "ignored") known++;
      const r = by.get(t.lemmaId);
      if (r) r.count++;
      else by.set(t.lemmaId, { lemmaId: t.lemmaId, lemma: t.lemma, ...(t.reading ? { reading: t.reading } : {}), count: 1, state: st, first: { cue, tokenIndex: i } });
    });
  }
  const order: Record<WordState, number> = { unknown: 0, learning: 1, known: 2, ignored: 3 };
  const rows = [...by.values()].sort((a, b) => order[a.state] - order[b.state] || b.count - a.count);
  return { rows, coverage: total ? known / total : 0 };
}

function WordsTab({ ctx }: { ctx: PanelContext }) {
  const [filter, setFilter] = useState<"todo" | "all">("todo");
  const [local, setLocal] = useState<Record<number, WordState>>({});
  const stateOf = (t: Token): WordState => (t.lemmaId !== undefined ? local[t.lemmaId] : undefined) ?? ctx.wordState(t);
  const { rows, coverage } = useMemo(() => wordRows(ctx.cues, stateOf), [ctx.cues, ctx.wordState, local]); // eslint-disable-line react-hooks/exhaustive-deps
  const shown = filter === "todo" ? rows.filter((r) => r.state === "unknown" || r.state === "learning") : rows;
  const set = (r: WordRow, s: WordState) => {
    setLocal((l) => ({ ...l, [r.lemmaId]: s }));
    void ctx.engine.setWordState(r.lemmaId, s).catch(() => setLocal((l) => { const n = { ...l }; delete n[r.lemmaId]; return n; }));
  };
  if (!rows.length) return <div className="lla-empty" data-testid="tab-words"><p className="lla-dim">No words yet.</p></div>;
  return (
    <div className="lla-words" data-testid="tab-words">
      <div className="lla-words-head">
        <span title="Share of word occurrences you know">You know {Math.round(coverage * 100)}% of this</span>
        <select aria-label="Word filter" value={filter} onChange={(e) => setFilter(e.target.value as "todo" | "all")}>
          <option value="todo">Learn these first</option>
          <option value="all">All words</option>
        </select>
      </div>
      <ol className="lla-words-list">
        {shown.slice(0, 300).map((r) => (
          <li key={r.lemmaId} className={`lla-word-${r.state}`}>
            <button className="lla-word-lemma" onClick={() => ctx.openLookup(r.first.cue, r.first.tokenIndex)}>
              {r.lemma}{r.reading && r.reading !== r.lemma ? <span className="lla-dim"> {r.reading}</span> : null}
            </button>
            <span className="lla-word-count" title={`Appears ${r.count} times in this video`}>{r.count}×</span>
            <button className="lla-word-state" data-state="learning" aria-pressed={r.state === "learning"} aria-label={`Mark ${r.lemma} as learning`}
              title="I'm learning this word (highlighted orange)" onClick={() => set(r, "learning")}>Learning</button>
            <button className="lla-word-state" data-state="known" aria-pressed={r.state === "known"} aria-label={`Mark ${r.lemma} as known`}
              title="I already know this word (no highlight)" onClick={() => set(r, "known")}>Known</button>
          </li>
        ))}
      </ol>
    </div>
  );
}

const tab: TabDefinition = {
  id: "words",
  label: "Words",
  order: 1,
  badge: (ctx) => (ctx.stats.unknownLemmas > 0 ? ctx.stats.unknownLemmas : undefined),
  component: WordsTab,
};
export default tab;
