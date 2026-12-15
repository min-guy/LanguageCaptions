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
import { NAMES } from "../../lib/langs";
import { bankTiles, checkDictation, checkGap, type AlmostItem, type DictationItem, type DictationResult, type Goal, type LineHit } from "../../lib/training";

export const route = { label: "Practice", order: 3.5 };

type Tab = "dictation" | "radio" | "almost" | "search";
const TABS: { id: Tab; label: string }[] = [
  { id: "dictation", label: "Dictation" }, { id: "radio", label: "Radio" }, { id: "almost", label: "Almost understood" }, { id: "search", label: "Search subtitles" },
];

/** Plays an engine audio path (card audio or a line cut from a local video). */
export function PlayButton({ client, path, label = "▶", auto = false, slow = false, big = false }: { client: EngineClient; path?: string | null | undefined; label?: string; auto?: boolean; slow?: boolean; big?: boolean }) {
  const ref = useRef<HTMLAudioElement>(null);
  const src = path ? client.mediaUrl(path) : undefined;
  const play = (rate: number) => { const a = ref.current; if (a) { a.playbackRate = rate; a.currentTime = 0; void a.play?.()?.catch?.(() => undefined); } };
  useEffect(() => { if (auto) play(1); }, [auto, src]);
  if (!src) return null;
  if (big) {
    return (
      <div className="listen">
        <audio ref={ref} src={src} preload="none" />
        <button className="play-big" title="Play again (Ctrl+Space)" aria-label="Play" onClick={() => play(1)}>▶</button>
        {/* slower replay, like Duolingo's turtle button (pitch is kept by the browser) */}
        {slow && <button className="play-slow" title="Play at 70% speed" aria-label="Play slower" data-testid="play-slow" onClick={() => play(0.7)}>🐢</button>}
      </div>
    );
  }
  return (
    <>
      <audio ref={ref} src={src} preload="none" />
      <button className="icon" title="Play the line" aria-label="Play" onClick={() => play(1)}>{label}</button>
      {slow && <button className="icon" title="Play at 70% speed" aria-label="Play slower" data-testid="play-slow" onClick={() => play(0.7)}>🐢</button>}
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
    <li data-testid="line" className="line-card">
      <div className="line-main">
        <PlayButton client={client} path={hit.audioPath} />
        <div>
          <div className="text" lang={hit.lang}>{text}</div>
          {hit.translation && <div className="tr">{hit.translation}</div>}
        </div>
      </div>
      <div className="line-meta">
        <span>{hit.mediaTitle}{hit.episode ? ` · ${hit.episode}` : ""} · {fmt(hit.startMs)}</span>
        <button className="link" onClick={() => navigate(`/player?mediaId=${encodeURIComponent(hit.mediaId)}&startMs=${Math.max(hit.startMs - 1000, 0)}`)}>Watch</button>
        {extra}
      </div>
    </li>
  );
}

const fmt = (ms: number) => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

/** The bar under an exercise (Duolingo-style): quiet secondary actions and one primary action; after an
 * answer it turns green or red and says why, with Continue. */
function Footer({ state, title, children, actions, primary }: {
  state?: "ok" | "bad" | undefined; title?: React.ReactNode; children?: React.ReactNode;
  actions?: React.ReactNode; primary: React.ReactNode;
}) {
  return (
    <div className={`lesson-foot${state ? ` ${state}` : ""}`} data-testid="lesson-foot">
      <div className="foot-msg">
        {title && <div className="foot-title">{title}</div>}
        {children}
      </div>
      <div className="foot-actions">{actions}{primary}</div>
    </div>
  );
}

type Mode = "gap" | "line";
const MODE_KEY = "lla.practice.dictationMode";
const RADIO_KEY = "lla.practice.radioTwice";
const INPUT_KEY = "lla.practice.gapInput";
const BANK_KEY = "lla.practice.wordBank";

/** "Tap what you hear" (Duolingo): build the line from shuffled word tiles, a few of which are not in it. */
export function WordBank({ item, lang, onChange, onSubmit }: { item: DictationItem; lang: string; onChange(text: string): void; onSubmit(): void }) {
  const tiles = useMemo(() => bankTiles(item), [item]);
  const [picked, setPicked] = useState<number[]>([]);
  const spaced = /\s/.test(item.text.trim());
  const update = (p: number[]) => { setPicked(p); onChange(p.map((k) => tiles[k]).join(spaced ? " " : "")); };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Enter") { e.preventDefault(); onSubmit(); }
      if (e.key === "Backspace") { e.preventDefault(); setPicked((p) => { const n = p.slice(0, -1); onChange(n.map((k) => tiles[k]).join(spaced ? " " : "")); return n; }); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  return (
    <div className="word-bank" data-testid="word-bank">
      <div className="bank-answer text" lang={lang} data-testid="bank-answer">
        {picked.length ? picked.map((k, n) => <button key={k} className="tile" onClick={() => update(picked.filter((_, m) => m !== n))}>{tiles[k]}</button>)
          : <span className="dim">Tap the words in the order you hear them</span>}
      </div>
      <div className="bank-tiles" lang={lang}>
        {tiles.map((w, k) => <button key={k} className="tile" disabled={picked.includes(k)} onClick={() => update([...picked, k])}>{w}</button>)}
      </div>
    </div>
  );
}

/** Radio (Clozemaster's hands-free mode): each line plays, then its text and translation appear, then the
 * next one; optional second listen. Nothing to type, so it is not counted in the daily goal. */
export function Radio({ client, lang }: { client: EngineClient; lang: string }) {
  const [items, setItems] = useState<DictationItem[]>();
  const [error, setError] = useState<string>();
  const [i, setI] = useState(0);
  const [phase, setPhase] = useState<"listen" | "show">("listen");
  const [playing, setPlaying] = useState(false);
  const [twice, setTwice] = useState(() => localStorage.getItem(RADIO_KEY) === "1");
  const [pause, setPause] = useState(3);
  const audio = useRef<HTMLAudioElement>(null);
  const plays = useRef(0);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const load = useCallback(() => {
    setItems(undefined); setI(0); setPhase("listen");
    client.request<{ items: DictationItem[] }>("GET", `/practice/dictation?lang=${lang}&limit=20`).then((r) => setItems(r.items), (e: Error) => setError(e.message));
  }, [client, lang]);
  useEffect(load, [load]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const item = items?.[i];
  const start = () => { const a = audio.current; if (a) { a.currentTime = 0; void a.play?.()?.catch?.(() => setPlaying(false)); } };
  useEffect(() => { plays.current = 0; setPhase("listen"); clearTimeout(timer.current); if (playing) start(); }, [i, item?.id]);
  useEffect(() => { if (playing && phase === "listen") start(); else if (!playing) { audio.current?.pause(); clearTimeout(timer.current); } }, [playing]);
  const ended = () => {
    plays.current += 1;
    if (!playing) return;
    if (plays.current === 1) {
      setPhase("show");
      timer.current = setTimeout(() => (twice ? start() : setI((x) => x + 1)), pause * 1000);
    } else {
      timer.current = setTimeout(() => setI((x) => x + 1), 1200);
    }
  };
  if (error) return <p className="error">{error}</p>;
  if (!items) return <p>Loading…</p>;
  if (!items.length) return <p className="empty" data-testid="radio-empty">Nothing to play yet: save lines with audio while watching, or download a video.</p>;
  if (!item) return <div className="lesson done-card"><p data-testid="radio-done">That was {items.length} lines.</p><button className="primary" onClick={load}>Play more</button></div>;
  return (
    <div className="lesson radio" data-testid="radio">
      <audio ref={audio} src={client.mediaUrl(item.audioPath)} preload="auto" onEnded={ended} />
      <div className="lesson-head">
        <span className="dim">Hands-free: each line plays, then its text and translation appear</span>
        <div className="lesson-progress"><div style={{ width: `${(i / items.length) * 100}%` }} /></div>
        <span className="count">{i + 1}/{items.length}</span>
      </div>
      <div className="listen">
        <button className="play-big" onClick={() => setPlaying(!playing)} aria-label={playing ? "Pause" : "Play"} data-testid="radio-play">{playing ? "⏸" : "▶"}</button>
        <button className="play-slow" onClick={() => setI((x) => x + 1)} aria-label="Skip" title="Skip">⏭</button>
      </div>
      <p className="source">{item.mediaTitle}</p>
      <div className="radio-card">
        {phase === "show" ? <>
          <p className="prompt" lang={lang} data-testid="radio-text">{item.text}</p>
          {item.translation && <p className="tr">{item.translation}</p>}
        </> : <p className="dim radio-listen" data-testid="radio-listen">{playing ? "Listen…" : "Press ▶ to start"}</p>}
      </div>
      <div className="radio-opts">
        <label><input type="checkbox" checked={twice} onChange={(e) => { setTwice(e.target.checked); localStorage.setItem(RADIO_KEY, e.target.checked ? "1" : "0"); }} /> Hear each line again after the text</label>
        <label>Pause <select value={pause} onChange={(e) => setPause(Number(e.target.value))}>{[1, 2, 3, 5, 8].map((n) => <option key={n} value={n}>{n} s</option>)}</select></label>
      </div>
    </div>
  );
}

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
  const [choose, setChooseState] = useState(() => localStorage.getItem(INPUT_KEY) === "choose");
  const setChoose = (c: boolean) => { setChooseState(c); localStorage.setItem(INPUT_KEY, c ? "choose" : "type"); };
  const [saved, setSaved] = useState<string>();
  const { gap, text } = item;
  const options = gap.options && gap.options.length > 1 ? gap.options : null;
  const choosing = choose && !!options;
  useEffect(() => { setTyped(""); setHint(0); setTries(0); setDone(null); setNote(""); setSaved(undefined); }, [item.id]);
  const pick = (w: string) => {
    if (done) return;
    const correct = w === gap.answer;
    setTyped(w);
    setDone({ correct, dictionaryForm: false });
    onResult(correct);
  };
  useEffect(() => {
    if (!choosing || done) return;
    const onKey = (e: KeyboardEvent) => {
      const n = Number(e.key);
      if (n >= 1 && n <= options!.length && !(e.target instanceof HTMLInputElement)) { e.preventDefault(); pick(options![n - 1]!); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const canSave = !!(item.mediaId && gap.lemmaId && item.id.startsWith("line-"));
  const saveCard = async () => {
    try {
      await client.createCard({
        template: "cloze", lemmaId: gap.lemmaId!, sentence: text, ...(item.translation ? { translation: item.translation } : {}),
        media: { mediaId: item.mediaId!, source: "local" }, startMs: item.startMs, endMs: item.endMs,
      });
      setSaved("Saved as a card.");
    } catch (e) { setSaved((e as Error).message); }
  };
  const check = () => {
    if (done) { onNext(); return; }
    const r = checkGap(gap, typed);
    if (!r.correct && r.close && tries === 0) { setTries(1); setNote("Almost: one letter off. Listen again and fix it."); return; }
    const correct = r.correct && hint === 0;
    setDone({ correct: r.correct, dictionaryForm: r.dictionaryForm });
    onResult(correct);
  };
  const width = `${Math.max([...gap.answer].length, 3) + 1.5}ch`;
  const verdict = done && (done.correct ? (done.dictionaryForm ? `Right word: in this line it's ${gap.answer}` : hint ? "Correct, with a hint" : "Correct!") : "Not quite");
  return (
    <div className="gapfill" data-testid="gapfill">
      <p className="prompt gap-line" lang={lang}>
        {text.slice(0, gap.start)}
        {done ? <mark className={done.correct ? "ok" : "miss"} data-testid="gap-answer">{gap.answer}</mark>
          : choosing ? <span className="gap-blank" aria-label="Missing word">{"\u00a0".repeat(Math.min(Math.max([...gap.answer].length * 2, 4), 10))}</span>
          : <input type="text" lang={lang} autoFocus aria-label="Missing word" style={{ width }} value={typed} data-testid="gap-input"
              placeholder={[...gap.answer].slice(0, hint).join("") || "…"}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") { e.preventDefault(); check(); }
                if (e.key === " " && e.ctrlKey) { e.preventDefault(); e.currentTarget.closest("[data-testid=dictation]")?.querySelector("audio")?.play?.(); }
              }} />}
        {text.slice(gap.end)}
      </p>
      {!done && choosing && (
        <div className="choices" data-testid="gap-options">
          {options!.map((w, k) => <button key={w} className="choice" lang={lang} onClick={() => pick(w)}><kbd>{k + 1}</kbd><span>{w}</span></button>)}
        </div>
      )}
      {!done && note && <p className="note" data-testid="gap-note">{note}</p>}
      {done ? (
        <Footer state={done.correct ? "ok" : "bad"} title={<span data-testid="gap-result">{done.correct ? "✓ " : "✗ "}{verdict}</span>}
          actions={<>{canSave && !saved && <button className="ghost" onClick={() => void saveCard()} data-testid="gap-save">Save as card</button>}
            {saved && <span className="saved">{saved}</span>}</>}
          primary={<button className="primary" autoFocus onClick={onNext} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); onNext(); } }}>Continue</button>}>
          {!done.correct && <div>{typed ? <>You wrote <s>{typed}</s> · </> : null}Answer: <b lang={lang}>{gap.answer}</b>{gap.lemma !== gap.answer ? <span className="dim"> ({gap.lemma})</span> : null}</div>}
          {item.translation && <div className="tr">{item.translation}</div>}
        </Footer>
      ) : (
        <Footer
          actions={<>
            {!choosing && hint < [...gap.answer].length - 1 && <button className="ghost" onClick={() => setHint((h) => h + 1)} data-testid="gap-hint">Hint</button>}
            {options && <button className="ghost" data-testid="gap-input-kind" onClick={() => setChoose(!choose)}>{choose ? "Type it instead" : "Choose from 4"}</button>}
            <button className="ghost" onClick={() => { setDone({ correct: false, dictionaryForm: false }); onResult(false); }}>Show answer</button>
          </>}
          primary={!choosing ? <button className="primary" onClick={check} disabled={!typed.trim()}>Check</button> : <span className="dim small">Press 1–4</span>} />
      )}
    </div>
  );
}

function Dictation({ client, lang, onDone }: { client: EngineClient; lang: string; onDone(): void }) {
  const [mode, setModeState] = useState<Mode>(() => (localStorage.getItem(MODE_KEY) === "line" ? "line" : "gap"));
  const setMode = (m: Mode) => { setModeState(m); localStorage.setItem(MODE_KEY, m); };
  const [bank, setBankState] = useState(() => localStorage.getItem(BANK_KEY) === "1");
  const setBank = (b: boolean) => { setBankState(b); setTyped(""); localStorage.setItem(BANK_KEY, b ? "1" : "0"); };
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
  if (!items) return <p className="empty">Loading…</p>;
  if (!items.length) return <p className="empty" data-testid="dictation-empty">Nothing to write down yet: save lines with audio while watching, or import a video file into the library (lines of local videos can be played here).</p>;
  if (!item) return (
    <div className="lesson done-card">
      <div className="big-score">{score.right} / {score.done}</div>
      <p data-testid="dictation-done">Done: {score.right} of {score.done} written correctly.</p>
      <button className="primary" onClick={load}>Ten more</button>
    </div>
  );
  const gapItem = mode === "gap" && item.gap ? { ...item, gap: item.gap } : null;
  return (
    <div className="lesson dictation" data-testid="dictation">
      <div className="lesson-head">
        <div className="seg" role="group" aria-label="Exercise">
          <button aria-pressed={mode === "gap"} onClick={() => setMode("gap")} data-testid="mode-gap">Fill the gap</button>
          <button aria-pressed={mode === "line"} onClick={() => setMode("line")} data-testid="mode-line">Whole line</button>
        </div>
        <div className="lesson-progress" title={`Line ${i + 1} of ${items.length}`}><div style={{ width: `${(i / items.length) * 100}%` }} /></div>
        <span className="count">{i + 1}/{items.length}</span>
      </div>
      <PlayButton client={client} path={item.audioPath} auto slow big />
      <p className="source">{item.mediaTitle}</p>
      {gapItem ? <GapFill client={client} lang={lang} item={gapItem} onResult={report} onNext={next} /> : !result ? (
        <>
          {bank ? <WordBank key={item.id} item={item} lang={lang} onChange={setTyped} onSubmit={check} />
            : <input className="answer" type="text" lang={lang} autoFocus aria-label="What you hear" placeholder="Type what you hear" value={typed} data-testid="dictation-input"
                onChange={(e) => setTyped(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") { e.preventDefault(); check(); }
                  if (e.key === " " && e.ctrlKey) { e.preventDefault(); e.currentTarget.closest("[data-testid=dictation]")?.querySelector("audio")?.play?.(); }
                }} />}
          <Footer actions={<button className="ghost" data-testid="bank-toggle" onClick={() => setBank(!bank)}>{bank ? "Type it instead" : "Tap words instead"}</button>}
            primary={<button className="primary" onClick={check} disabled={!typed.trim()}>Check</button>} />
        </>
      ) : (
        <>
          <p className="prompt dict-diff" lang={lang} data-testid="dictation-result">
            {result.parts.map((p, k) => <span key={k} className={p.ok ? "ok" : "miss"}>{p.text}</span>)}
            <span className="pct"> — {Math.round(result.score * 100)}%{result.correct ? " ✓" : ""}</span>
          </p>
          <Footer state={result.correct ? "ok" : "bad"} title={result.correct ? "✓ Correct!" : `${Math.round(result.score * 100)}% right`}
            primary={<button className="primary" autoFocus onClick={next}>Continue</button>}>
            {typed && !result.correct && <div>You wrote: {typed}</div>}
            {item.translation && <div className="tr">{item.translation}</div>}
          </Footer>
        </>
      )}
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
      <header className="page-head">
        <h1>Practice</h1>
        {langs.length > 1 && (
          <select className="lang-pick" aria-label="Language" value={lang} onChange={(e) => setLang(e.target.value)}>
            {langs.map((l) => <option key={l} value={l}>{NAMES[l] ?? l}</option>)}
          </select>
        )}
      </header>
      <GoalBar source={goal} refresh={tick} />
      <nav className="pills" role="tablist">
        {TABS.map((t) => <button key={t.id} role="tab" aria-selected={tab === t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>{t.label}</button>)}
      </nav>
      {!lang ? <p className="empty">Pick the language you study in Settings → Languages first.</p>
        : tab === "dictation" ? <Dictation client={client} lang={lang} onDone={() => setTick((x) => x + 1)} />
        : tab === "radio" ? <Radio client={client} lang={lang} />
        : tab === "almost" ? <Almost client={client} lang={lang} onSaved={() => setTick((x) => x + 1)} />
        : <Search client={client} lang={lang} />}
    </div>
  );
}
