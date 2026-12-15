import { AnkiExport } from "../../components/AnkiExport";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Lang, VocabItem, WordState } from "@lla/shared-types";
import { useEngine } from "../../lib/engine";
import { NAMES, TARGETS } from "../../lib/langs";
import type { LineHit } from "../../lib/training";
import type { EngineClient } from "@lla/engine-client";

export const route = { label: "Vocabulary", order: 4 };

const STATES: WordState[] = ["unknown", "learning", "known", "ignored"];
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

/** Plays the word as it was said in one of your videos (the whole line: no model cuts out single words), next
 * line on each click. */
export function HearWord({ client, lemmaId, lemma }: { client: EngineClient; lemmaId: number; lemma: string }) {
  const [lines, setLines] = useState<LineHit[] | null>(null);
  const [n, setN] = useState(0);
  const [msg, setMsg] = useState<string>();
  const audio = useRef<HTMLAudioElement | null>(null);
  const play = async () => {
    let ls = lines;
    if (!ls) {
      const r = await client.request<{ items: LineHit[] }>("GET", `/lines/word/${lemmaId}?limit=10`).catch(() => ({ items: [] }));
      ls = r.items.filter((x) => x.audioPath);
      setLines(ls);
    }
    if (!ls.length) { setMsg("not in any local video"); return; }
    const hit = ls[n % ls.length]!;
    setN((x) => x + 1);
    audio.current?.pause();
    audio.current = new Audio(client.mediaUrl(hit.audioPath!));
    void audio.current.play().catch(() => undefined);
    setMsg(hit.text);
  };
  return <span className="c-hear"><button title={`Hear "${lemma}" in your videos`} aria-label={`Hear ${lemma}`} onClick={() => void play()}>▶</button>{msg && <small className="dim" title={msg}> {msg}</small>}</span>;
}

export default function Vocabulary() {
  const { client } = useEngine();
  const [items, setItems] = useState<VocabItem[]>([]);
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<VocabFilter>({ lang: "all", state: "all", q: "" });
  const [sort, setSort] = useState<"seen" | "freq" | "recent" | "alpha">("seen");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [scrollTop, setScrollTop] = useState(0);
  const [height, setHeight] = useState(600);
  const boxRef = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    if (!client) return;
    setLoading(true);
    client.vocab({ sort, limit: 100_000 }).then((r) => { setItems(r.items); setError(undefined); }, (e: Error) => setError(e.message)).finally(() => setLoading(false));
  }, [client, sort]);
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
      <div className="page-head"><h1>Vocabulary</h1><AnkiExport {...(filter.lang !== "all" ? { lang: filter.lang } : {})} /></div>
      <nav className="pills" role="tablist">
        {["all", ...TARGETS].map((l) => (
          <button key={l} role="tab" aria-selected={filter.lang === l} className={filter.lang === l ? "active" : ""}
            onClick={() => { setFilter((f) => ({ ...f, lang: l })); setSelected(new Set()); }}>
            {l === "all" ? "All" : NAMES[l as Lang]} <small className="count">{l === "all" ? items.length : counts[l] ?? 0}</small>
          </button>
        ))}
      </nav>
      <div className="toolbar">
        <input aria-label="Search words" placeholder="Search lemma or reading…" value={filter.q} onChange={(e) => setFilter((f) => ({ ...f, q: e.target.value }))} />
        <select aria-label="State" value={filter.state} onChange={(e) => setFilter((f) => ({ ...f, state: e.target.value }))}>
          <option value="all">All states</option>
          {STATES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
          <option value="seen">Most seen</option><option value="freq">Most common in the language</option>
          <option value="recent">Recently changed</option><option value="alpha">A–Z</option>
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
      <div className="table-card">
      <div className="vt-head row">
        <input type="checkbox" aria-label="Select all" checked={allVisibleSelected}
          onChange={() => setSelected(allVisibleSelected ? new Set() : new Set(rows.map((r) => r.lemmaId)))} />
        <span className="c-lemma">Word</span><span className="c-reading">Reading</span><span className="c-pos">POS</span>
        <span className="c-state">State</span><span className="c-num">Seen</span><span className="c-num">Looked up</span>
        <span className="c-num" title="Rank in the language's frequency list">Rank</span><span className="c-hear">Hear</span>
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
              <span className="c-num">{v.freqRank ?? ""}</span>
              {client && <HearWord client={client} lemmaId={v.lemmaId} lemma={v.lemma} />}
            </div>
          ))}
        </div>
      </div>
      </div>
    </div>
  );
}
