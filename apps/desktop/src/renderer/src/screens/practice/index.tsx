/** Practice: drills beyond flashcards. Dictation (fill the one missing word of a line you hear, or write the
 * whole line; from your cards and your videos),
 * sentences you almost understand (exactly one unknown word, ready to save), and search across every subtitle
 * line in the library. */
import type { EngineClient } from "@lla/engine-client";
import type { Lang } from "@lla/shared-types";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { GoalBar, type GoalSource } from "../../components/GoalBar";
import { useEngine } from "../../lib/engine";
import { checkDictation, checkGap, type AlmostItem, type DictationItem, type DictationResult, type Goal, type LineHit } from "../../lib/training";

export const route = { label: "Practice", order: 3.5 };

type Tab = "dictation" | "almost" | "search";
const TABS: { id: Tab; label: string }[] = [
  { id: "dictation", label: "Dictation" }, { id: "almost", label: "Almost understood" }, { id: "search", label: "Search subtitles" },
];

/** Plays an engine audio path (card audio or a line cut from a local video). */
export function PlayButton({ client, path, label = "▶", auto = false }: { client: EngineClient; path?: string | null | undefined; label?: string; auto?: boolean }) {
  const ref = useRef<HTMLAudioElement>(null);
  const src = path ? client.mediaUrl(path) : undefined;
  useEffect(() => { if (auto && ref.current) { ref.current.currentTime = 0; void ref.current.play?.()?.catch?.(() => undefined); } }, [auto, src]);
  if (!src) return null;
  return (
    <>
      <audio ref={ref} src={src} preload="none" />
      <button title="Play the line" aria-label="Play" onClick={() => { const a = ref.current; if (a) { a.currentTime = 0; void a.play?.()?.catch?.(() => undefined); } }}>{label}</button>
    </>
  );
}

export function goalSource(client: EngineClient): GoalSource {
  return { get: () => client.request<Goal>("GET", "/goal"), setTarget: (target) => client.request<Goal>("PUT", "/goal", { body: { target } }) };
}

function LineRow({ client, hit, mark, extra }: { client: EngineClient; hit: LineHit; mark?: [number, number] | undefined; extra?: React.ReactNode }) {
  const navigate = useNavigate();
  const text = mark ? <>{hit.text.slice(0, mark[0])}<mark className="target">{hit.text.slice(mark[0], mark[1])}</mark>{hit.text.slice(mark[1])}</> : hit.text;
  return (
    <li data-testid="line">
      <div className="row">
        <PlayButton client={client} path={hit.audioPath} />
        <span className="text" lang={hit.lang}>{text}</span>
      </div>
      {hit.translation && <div className="dim">{hit.translation}</div>}
      <div className="row dim small">
        <span>{hit.mediaTitle}{hit.episode ? ` · ${hit.episode}` : ""} · {fmt(hit.startMs)}</span>
        <button className="link" onClick={() => navigate(`/player?mediaId=${encodeURIComponent(hit.mediaId)}&startMs=${Math.max(hit.startMs - 1000, 0)}`)}>Watch</button>
        {extra}
      </div>
    </li>
  );
}

const fmt = (ms: number) => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

type Mode = "gap" | "line";
const MODE_KEY = "lla.practice.dictationMode";

/** Listening gap-fill: the whole line is shown with one word missing (a word you are learning, else the
 * rarest one you know); listen and type it. Hint shows the first letter; Enter checks, Enter again goes on. */
export function GapFill({ client, lang, item, onResult, onNext }: {
  client: EngineClient; lang: string; item: DictationItem & { gap: NonNullable<DictationItem["gap"]> };
  onResult(correct: boolean): void; onNext(): void;
}) {
  const [typed, setTyped] = useState("");
  const [hint, setHint] = useState(0);
  const [tries, setTries] = useState(0);
  const [done, setDone] = useState<null | { correct: boolean; dictionaryForm: boolean }>(null);
  const [note, setNote] = useState("");
  const { gap, text } = item;
  useEffect(() => { setTyped(""); setHint(0); setTries(0); setDone(null); setNote(""); }, [item.id]);
  const check = () => {
    if (done) { onNext(); return; }
    const r = checkGap(gap, typed);
    if (!r.correct && r.close && tries === 0) { setTries(1); setNote("Almost: one letter off. Listen again and fix it."); return; }
    const correct = r.correct && hint === 0;
    setDone({ correct: r.correct, dictionaryForm: r.dictionaryForm });
    onResult(correct);
  };
  const width = `${Math.max([...gap.answer].length, 3) + 1}ch`;
  return (
    <div data-testid="gapfill">
      <p className="text gap-line" lang={lang}>
        {text.slice(0, gap.start)}
        {done ? <mark className={done.correct ? "ok" : "miss"} data-testid="gap-answer">{gap.answer}</mark>
          : <input type="text" lang={lang} autoFocus aria-label="Missing word" style={{ width }} value={typed} data-testid="gap-input"
              placeholder={[...gap.answer].slice(0, hint).join("") || "?"}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") { e.preventDefault(); check(); }
                if (e.key === " " && e.ctrlKey) { e.preventDefault(); e.currentTarget.closest("[data-testid=dictation]")?.querySelector("audio")?.play?.(); }
              }} />}
        {text.slice(gap.end)}
      </p>
      {!done && note && <p className="dim" data-testid="gap-note">{note}</p>}
      {done && (
        <p data-testid="gap-result">
          {done.correct ? (done.dictionaryForm ? `✓ Right word; in this line it is ${gap.answer}.` : hint ? "✓ (with a hint)" : "✓") : <>✗ {typed ? <>You wrote <s>{typed}</s>. </> : null}It is <b>{gap.answer}</b>{gap.lemma !== gap.answer ? ` (${gap.lemma})` : ""}.</>}
        </p>
      )}
      {done && item.translation && <p className="dim">{item.translation}</p>}
      <div className="row">
        {!done && <button onClick={check}>Check</button>}
        {!done && hint < [...gap.answer].length - 1 && <button onClick={() => setHint((h) => h + 1)} data-testid="gap-hint">Hint</button>}
        {!done && <button className="link" onClick={() => { setDone({ correct: false, dictionaryForm: false }); onResult(false); }}>Show</button>}
        {done && <button autoFocus onClick={onNext} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); onNext(); } }}>Next (Enter)</button>}
      </div>
    </div>
  );
}

function Dictation({ client, lang, onDone }: { client: EngineClient; lang: string; onDone(): void }) {
  const [mode, setModeState] = useState<Mode>(() => (localStorage.getItem(MODE_KEY) === "line" ? "line" : "gap"));
  const setMode = (m: Mode) => { setModeState(m); localStorage.setItem(MODE_KEY, m); };
  const [items, setItems] = useState<DictationItem[]>();
  const [i, setI] = useState(0);
  const [typed, setTyped] = useState("");
  const [result, setResult] = useState<DictationResult | null>(null);
  const [error, setError] = useState<string>();
  const [score, setScore] = useState({ done: 0, right: 0 });
  const load = useCallback(() => {
    setItems(undefined); setI(0); setTyped(""); setResult(null);
    client.request<{ items: DictationItem[] }>("GET", `/practice/dictation?lang=${lang}&limit=10`).then((r) => setItems(r.items), (e: Error) => setError(e.message));
  }, [client, lang]);
  useEffect(load, [load]);
  const item = items?.[i];
  const check = () => {
    if (!item || result) return;
    const r = checkDictation(item.text, typed);
    setResult(r);
    report(r.correct);
  };
  const next = () => { setI((x) => x + 1); setTyped(""); setResult(null); };
  const report = (correct: boolean) => {
    setScore((s) => ({ done: s.done + 1, right: s.right + (correct ? 1 : 0) }));
    client.request("POST", "/practice/result", { body: { kind: "dictation", correct } }).then(onDone, () => undefined);
  };
  if (error) return <p className="error">{error}</p>;
  if (!items) return <p>Loading…</p>;
  if (!items.length) return <p data-testid="dictation-empty">Nothing to write down yet: save lines with audio while watching, or import a video file into the library (lines of local videos can be played here).</p>;
  if (!item) return <div><p data-testid="dictation-done">Done: {score.right} of {score.done} written correctly.</p><button onClick={load}>Ten more</button></div>;
  const gapItem = mode === "gap" && item.gap ? { ...item, gap: item.gap } : null;
  return (
    <div className="dictation" data-testid="dictation">
      <div className="row">
        <span className="segmented" role="group" aria-label="Exercise">
          <button aria-pressed={mode === "gap"} onClick={() => setMode("gap")} data-testid="mode-gap">Fill the gap</button>
          <button aria-pressed={mode === "line"} onClick={() => setMode("line")} data-testid="mode-line">Whole line</button>
        </span>
        <span className="dim">Line {i + 1} of {items.length} · {item.mediaTitle} · {score.right}/{score.done} correct</span>
      </div>
      <div className="row"><PlayButton client={client} path={item.audioPath} label="▶ Play again" auto /> <span className="dim small">Ctrl+Space plays again</span></div>
      {gapItem ? <GapFill client={client} lang={lang} item={gapItem} onResult={report} onNext={next} /> : !result ? (
        <input type="text" lang={lang} autoFocus aria-label="What you hear" placeholder="Type what you hear, then Enter" value={typed} data-testid="dictation-input"
          onChange={(e) => setTyped(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") { e.preventDefault(); check(); }
            if (e.key === " " && e.ctrlKey) { e.preventDefault(); (e.currentTarget.parentElement?.querySelector("audio"))?.play?.(); }
          }} />
      ) : (
        <>
          <p className="dict-diff text" lang={lang} data-testid="dictation-result">
            {result.parts.map((p, k) => <span key={k} className={p.ok ? "ok" : "miss"}>{p.text}</span>)}
            <span className="dim"> — {Math.round(result.score * 100)}%{result.correct ? " ✓" : ""}</span>
          </p>
          {typed && !result.correct && <p className="dim">You wrote: {typed}</p>}
          {item.translation && <p className="dim">{item.translation}</p>}
          <button autoFocus onClick={next}>Next (Enter)</button>
        </>
      )}
      {!gapItem && !result && <button onClick={check}>Check</button>}
    </div>
  );
}

function Almost({ client, lang, onSaved }: { client: EngineClient; lang: string; onSaved(): void }) {
  const [data, setData] = useState<{ items: AlmostItem[]; total: number }>();
  const [error, setError] = useState<string>();
  const [saved, setSaved] = useState<Set<number>>(new Set());
  useEffect(() => {
    setData(undefined);
    client.request<{ items: AlmostItem[]; total: number }>("GET", `/lines/almost-understood?lang=${lang}&limit=100`).then(setData, (e: Error) => setError(e.message));
  }, [client, lang]);
  const save = async (x: AlmostItem) => {
    try {
      await client.createCard({
        template: "cloze", lemmaId: x.word.lemmaId, sentence: x.text, ...(x.translation ? { translation: x.translation } : {}),
        media: { mediaId: x.mediaId, source: "local" }, startMs: x.startMs, endMs: x.endMs,
      });
      setSaved((s) => new Set(s).add(x.word.lemmaId));
      onSaved();
    } catch (e) { setError((e as Error).message); }
  };
  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>Looking through your subtitles…</p>;
  if (!data.items.length) return <p data-testid="almost-empty">No line with exactly one unknown word yet. Mark the words you know (or seed known words in Settings → Languages) and watch more.</p>;
  return (
    <>
      <p className="dim">{data.total} words you could learn from a line where it's the only new word. Most common words first; saving makes a fill-in-the-gap card.</p>
      <ul className="lines">
        {data.items.map((x) => (
          <LineRow key={x.word.lemmaId} client={client} hit={x}
            mark={x.word.start !== undefined && x.word.end !== undefined ? [x.word.start, x.word.end] : undefined}
            extra={<>
              <span><b lang={lang}>{x.word.lemma}</b>{x.word.reading && x.word.reading !== x.word.lemma ? ` [${x.word.reading}]` : ""}
                {x.word.freqRank ? ` · #${x.word.freqRank}` : ""} · in {x.word.occurrences} line{x.word.occurrences === 1 ? "" : "s"}</span>
              {saved.has(x.word.lemmaId) ? <span>✓ saved</span> : <button onClick={() => void save(x)}>Save card</button>}
            </>} />
        ))}
      </ul>
    </>
  );
}

function Search({ client, lang }: { client: EngineClient; lang: string }) {
  const [q, setQ] = useState("");
  const [all, setAll] = useState(false);
  const [data, setData] = useState<{ items: LineHit[]; total: number }>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    const t = q.trim();
    if (!t) { setData(undefined); return; }
    const h = setTimeout(() => {
      client.request<{ items: LineHit[]; total: number }>("GET", `/lines/search?q=${encodeURIComponent(t)}${all ? "" : `&lang=${lang}`}&limit=100`)
        .then((r) => { setData(r); setError(undefined); }, (e: Error) => setError(e.message));
    }, 250);
    return () => clearTimeout(h);
  }, [client, q, lang, all]);
  return (
    <>
      <div className="row">
        <input type="search" autoFocus aria-label="Search subtitles" placeholder="A word or phrase…" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} />
        <label className="row dim"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> all languages</label>
      </div>
      {error && <p className="error">{error}</p>}
      {data && <p className="dim" data-testid="search-count">{data.total} line{data.total === 1 ? "" : "s"}{data.total > data.items.length ? ` (first ${data.items.length})` : ""}</p>}
      <ul className="lines">
        {data?.items.map((h) => {
          const at = h.text.toLowerCase().indexOf(q.trim().toLowerCase());
          return <LineRow key={h.lineId} client={client} hit={h} mark={at >= 0 ? [at, at + q.trim().length] : undefined} />;
        })}
      </ul>
    </>
  );
}

export default function Practice() {
  const { client } = useEngine();
  const [tab, setTab] = useState<Tab>("dictation");
  const [langs, setLangs] = useState<Lang[]>([]);
  const [lang, setLang] = useState<string>("");
  const [tick, setTick] = useState(0);
  useEffect(() => {
    client?.getSettings().then((s) => { const t = s.targetLangs ?? []; setLangs(t); setLang((l) => l || t[0] || ""); }, () => undefined);
  }, [client]);
  const goal = useMemo(() => (client ? goalSource(client) : null), [client]);
  if (!client || !goal) return <p>Connecting to the engine...</p>;
  return (
    <div className="practice">
      <h1>Practice</h1>
      <GoalBar source={goal} refresh={tick} />
      <div className="row">
        <nav className="tabs" role="tablist">
          {TABS.map((t) => <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>{t.label}</button>)}
        </nav>
        {langs.length > 1 && (
          <select aria-label="Language" value={lang} onChange={(e) => setLang(e.target.value)}>
            {langs.map((l) => <option key={l} value={l}>{l}</option>)}
          </select>
        )}
      </div>
      {!lang ? <p>Pick the language you study in Settings → Languages first.</p>
        : tab === "dictation" ? <Dictation client={client} lang={lang} onDone={() => setTick((x) => x + 1)} />
        : tab === "almost" ? <Almost client={client} lang={lang} onSaved={() => setTick((x) => x + 1)} />
        : <Search client={client} lang={lang} />}
    </div>
  );
}
