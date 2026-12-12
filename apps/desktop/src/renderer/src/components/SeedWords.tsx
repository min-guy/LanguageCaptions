import { useState } from "react";
import { useEngine } from "../lib/engine";

interface Item { word: string; band: number; known?: boolean | null }

/** 7B: seed known words for a language: quick placement quiz, or pick a level directly. */
export function SeedWords({ lang }: { lang: string }) {
  const { client } = useEngine();
  const [items, setItems] = useState<Item[] | null>(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (body: object) => {
    if (!client) return;
    setBusy(true);
    try {
      const r = await client.request<{ topN: number; marked: number }>("POST", "/words/seed", { body: { lang, ...body } });
      setMsg(r.topN ? `Marked ${r.marked} words as known (top ${r.topN}).` : "Starting from zero — that's fine!");
      setItems(null);
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  };
  const start = async () => {
    if (!client) return;
    const r = await client.request<{ items: Item[] }>("GET", `/words/seed/quiz?lang=${encodeURIComponent(lang)}`);
    if (!r.items.length) { setMsg("No frequency data for this language yet."); return; }
    setItems(r.items);
  };
  return (
    <div className="seed-words" data-testid={`seed-${lang}`}>
      {!items ? (
        <>
          <button disabled={busy} onClick={() => void start()}>Placement quiz</button>
          <select aria-label={`Seed level ${lang}`} disabled={busy} defaultValue="" onChange={(e) => e.target.value && void run({ topN: Number(e.target.value) })}>
            <option value="">…or mark the top N words known</option>
            {[500, 1000, 2000, 3000, 5000, 8000].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </>
      ) : (
        <div className="quiz">
          <p>Tick the words you know:</p>
          <div className="quiz-grid">
            {items.map((it, i) => (
              <label key={`${it.word}-${i}`}><input type="checkbox" checked={!!it.known} onChange={(e) => setItems(items.map((x, j) => (j === i ? { ...x, known: e.target.checked } : x)))} /> {it.word}</label>
            ))}
          </div>
          <button disabled={busy} onClick={() => void run({ answers: items.map((x) => ({ ...x, known: !!x.known })) })}>Done</button>
        </div>
      )}
      {msg && <p className="dim">{msg}</p>}
    </div>
  );
}
