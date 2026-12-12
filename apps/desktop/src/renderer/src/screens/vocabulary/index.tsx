import { AnkiExport } from "../../components/AnkiExport";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { VocabItem, WordState } from "@lla/shared-types";
import { useEngine } from "../../lib/engine";

export const route = { label: "Vocabulary", order: 4 };

const STATES: WordState[] = ["unknown", "learning", "known", "ignored"];
const LANGS = ["ja", "ko", "zh", "vi", "de", "ru"] as const;
const ROW_H = 30;

export interface VocabFilter { lang: string; state: string; q: string }

/** Pure, single-pass filter; fast enough for 50k rows (< 100 ms, see test). */
export function filterVocab(items: readonly VocabItem[], f: VocabFilter): VocabItem[] {
  const q = f.q.trim().toLowerCase();
  const out: VocabItem[] = [];
  for (const v of items) {
    if (f.lang !== "all" && v.lang !== f.lang) continue;
    if (f.state !== "all" && v.state !== f.state) continue;
    if (q && !v.lemma.toLowerCase().includes(q) && !(v.reading ?? "").toLowerCase().includes(q)) continue;
    out.push(v);
  }
  return out;
}

export default function Vocabulary() {
  const { client } = useEngine();
  const [items, setItems] = useState<VocabItem[]>([]);
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<VocabFilter>({ lang: "all", state: "all", q: "" });
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(600);
  const boxRef = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    if (!client) return;
    setLoading(true);
    client.vocab({ sort: "seen", limit: 100_000 }).then((r) => { setItems(r.items); setError(undefined); }, (e: Error) => setError(e.message)).finally(() => setLoading(false));
  }, [client]);
  useEffect(load, [load]);

  // live recolor on vocab.changed
  useEffect(() => {
    if (!client) return;
    return client.on("vocab.changed", (p) => {
      const states = (p as { states?: Record<string, WordState> }).states ?? {};
      setItems((xs) => xs.map((v) => (states[String(v.lemmaId)] ? { ...v, state: states[String(v.lemmaId)]! } : v)));
    });
  }, [client]);

  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setHeight(el.clientHeight || 600));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const rows = useMemo(() => filterVocab(items, filter), [items, filter]);
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const v of items) c[v.lang] = (c[v.lang] ?? 0) + 1;
    return c;
  }, [items]);
  const first = Math.max(0, Math.floor(scrollTop / ROW_H) - 5);
  const visible = rows.slice(first, first + Math.ceil(height / ROW_H) + 10);

  async function bulk(state: WordState) {
    if (!client || selected.size === 0) return;
    const ids = [...selected];
    try {
      await client.request("POST", "/words/bulk", { body: { lemmaIds: ids, state } });
      setItems((xs) => xs.map((v) => (selected.has(v.lemmaId) ? { ...v, state } : v)));
      setSelected(new Set());
    } catch (e) { setError((e as Error).message); }
  }
  async function setOne(v: VocabItem, state: WordState) {
    if (!client) return;
    await client.setWordState(v.lemmaId, state).catch((e: Error) => setError(e.message));
    setItems((xs) => xs.map((x) => (x.lemmaId === v.lemmaId ? { ...x, state } : x)));
  }
  const toggle = (id: number) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const allVisibleSelected = rows.length > 0 && rows.every((r) => selected.has(r.lemmaId));

  return (
    <div className="vocab">
      <h1>Vocabulary <AnkiExport {...(filter.lang !== "all" ? { lang: filter.lang } : {})} /></h1>
      <nav className="tabs" role="tablist">
        {["all", ...LANGS].map((l) => (
          <button key={l} role="tab" aria-selected={filter.lang === l} className={filter.lang === l ? "active" : ""}
            onClick={() => { setFilter((f) => ({ ...f, lang: l })); setSelected(new Set()); }}>
            {l === "all" ? "All" : l} <small>{l === "all" ? items.length : counts[l] ?? 0}</small>
          </button>
        ))}
      </nav>
      <div className="row filters">
        <input aria-label="Search words" placeholder="Search lemma or reading…" value={filter.q} onChange={(e) => setFilter((f) => ({ ...f, q: e.target.value }))} />
        <select aria-label="State" value={filter.state} onChange={(e) => setFilter((f) => ({ ...f, state: e.target.value }))}>
          <option value="all">All states</option>
          {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <span data-testid="vocab-count">{rows.length.toLocaleString()} words</span>
        {selected.size > 0 && (
          <span className="row bulk">
            {selected.size} selected → {STATES.map((s) => <button key={s} onClick={() => void bulk(s)}>{s}</button>)}
          </span>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {loading && <p>Loading…</p>}
      <div className="vt-head row">
        <input type="checkbox" aria-label="Select all" checked={allVisibleSelected}
          onChange={() => setSelected(allVisibleSelected ? new Set() : new Set(rows.map((r) => r.lemmaId)))} />
        <span className="c-lemma">Word</span><span className="c-reading">Reading</span><span className="c-pos">POS</span>
        <span className="c-state">State</span><span className="c-num">Seen</span><span className="c-num">Looked up</span>
      </div>
      <div className="vt" ref={boxRef} onScroll={(e) => setScrollTop(e.currentTarget.scrollTop)} data-testid="vocab-table">
        <div style={{ height: rows.length * ROW_H, position: "relative" }}>
          {visible.map((v, i) => (
            <div key={v.lemmaId} className={`vt-row row state-${v.state}`} style={{ position: "absolute", top: (first + i) * ROW_H, height: ROW_H, left: 0, right: 0 }}>
              <input type="checkbox" aria-label={`Select ${v.lemma}`} checked={selected.has(v.lemmaId)} onChange={() => toggle(v.lemmaId)} />
              <span className="c-lemma" lang={v.lang}>{v.lemma}</span>
              <span className="c-reading">{v.reading}</span>
              <span className="c-pos">{v.pos}</span>
              <select className="c-state" aria-label={`State of ${v.lemma}`} value={v.state} onChange={(e) => void setOne(v, e.target.value as WordState)}>
                {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
              <span className="c-num">{v.seenCount}</span>
              <span className="c-num">{v.lookupCount ?? 0}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
