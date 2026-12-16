import type { Card, ReviewNextResponse, ReviewAnswerRequest, ReviewAnswerResponse, Token } from "@lla/shared-types";
import { CueText, READING_CHOICES, type ReadingMode, type ReadingStyle } from "@lla/side-panel";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router";
import { GoalBar, type GoalSource } from "../../components/GoalBar";
import { checkDictation, suggestRating, type DictationResult, type Goal } from "../../lib/training";

type Rating = ReviewAnswerRequest["rating"];
export const RATINGS: { key: string; rating: Rating; label: string }[] = [
  { key: "1", rating: "again", label: "Again" }, { key: "2", rating: "hard", label: "Hard" },
  { key: "3", rating: "good", label: "Good" }, { key: "4", rating: "easy", label: "Easy" },
];

export interface DayProgress { lang: string; newDone: number; reviewsDone: number; newLimit: number; reviewsLimit: number; dueRemaining: number; newRemaining: number }

/** The slice of EngineClient this screen needs (lets tests inject a fake). */
export interface ReviewClient {
  baseUrl: string;
  token?: string | undefined;
  reviewNext(): Promise<ReviewNextResponse>;
  answerReview(cardId: string, body: ReviewAnswerRequest): Promise<ReviewAnswerResponse>;
}

/** Fetch an authenticated engine media URL (card audio/image) as an object URL. */
function useMediaUrl(client: ReviewClient, path: string | undefined, fetchImpl: typeof fetch): string | undefined {
  const [url, setUrl] = useState<string>();
  useEffect(() => {
    setUrl(undefined);
    if (!path) return;
    let live = true;
    let made: string | undefined;
    const headers: Record<string, string> = client.token ? { Authorization: `Bearer ${client.token}` } : {};
    void fetchImpl(`${client.baseUrl}${path}`, { headers }).then(async (r) => {
      if (!r.ok) return;
      const blob = await r.blob();
      made = typeof URL.createObjectURL === "function" ? URL.createObjectURL(blob) : undefined;
      if (live) setUrl(made);
    }).catch(() => undefined);
    return () => { live = false; if (made && typeof URL.revokeObjectURL === "function") URL.revokeObjectURL(made); };
  }, [client, path, fetchImpl]);
  return url;
}

const TYPE_KEY = "lla.review.typeWhatYouHear";

/** The card's word cut out of its sentence (cloze). A word written in another form in the sentence (그렇다 in
 * "그럴 리가요", 食べる in 食べた) is found through the sentence's tokens; null when it isn't there at all. */
export function clozeParts(sentence: string, word: string | undefined, tokens?: readonly Token[], lemmaId?: number): [string, string, string] | null {
  if (!word) return null;
  const i = sentence.indexOf(word);
  if (i >= 0) return [sentence.slice(0, i), word, sentence.slice(i + word.length)];
  const t = tokens?.find((x) => x.isWord && ((lemmaId != null && x.lemmaId === lemmaId) || x.lemma === word));
  if (!t || sentence.slice(t.start, t.end) !== t.surface) return null;
  return [sentence.slice(0, t.start), t.surface, sentence.slice(t.end)];
}

/** Languages whose words get readings (furigana / pinyin / romanization). */
const READING_LANGS = new Set(["ja", "zh", "ko", "ru"]);
const READINGS_KEY = "lla.review.readings";
const STYLE_KEY = "lla.review.readingStyle";
const readingName = (lang: string | undefined) => lang === "ja" ? "Furigana" : lang === "zh" ? "Pinyin" : "Romanization";

/** Stable default (a new function each render would re-run the card loading and hide the answer again). */
const defaultFetch: typeof fetch = (...a) => fetch(...a);

export function ReviewView({ client, fetchImpl = defaultFetch }: { client: ReviewClient; fetchImpl?: typeof fetch }) {
  const navigate = useNavigate();
  const [card, setCard] = useState<Card | null | undefined>(undefined);
  const [counts, setCounts] = useState({ due: 0, news: 0 });
  const [progress, setProgress] = useState<DayProgress[]>([]);
  const [shown, setShown] = useState(false);
  const [readings, setReadings] = useState<ReadingMode>(() => (localStorage.getItem(READINGS_KEY) as ReadingMode | null) ?? "unknown");
  const [readingStyle, setReadingStyle] = useState<ReadingStyle>(() => (localStorage.getItem(STYLE_KEY) as ReadingStyle | null) ?? "native");
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const startedAt = useRef(Date.now());
  const audioRef = useRef<HTMLAudioElement>(null);
  const [typeIt, setTypeIt] = useState(() => localStorage.getItem(TYPE_KEY) === "1");
  const [typed, setTyped] = useState("");
  const [result, setResult] = useState<DictationResult | null>(null);
  const [answered, setAnswered] = useState(0);
  const goal = useMemo<GoalSource>(() => {
    const call = (method: string, body?: unknown) => fetchImpl(`${client.baseUrl}/api/v1/goal`, {
      method, headers: { ...(client.token ? { Authorization: `Bearer ${client.token}` } : {}), ...(body ? { "Content-Type": "application/json" } : {}) },
      ...(body ? { body: JSON.stringify(body) } : {}),
    }).then((r) => (r.ok ? r.json() as Promise<Goal> : Promise.reject(new Error(String(r.status)))));
    return { get: () => call("GET"), setTarget: (target: number) => call("PUT", { target }) };
  }, [client, fetchImpl]);

  const loadProgress = useCallback(() => {
    const headers: Record<string, string> = client.token ? { Authorization: `Bearer ${client.token}` } : {};
    fetchImpl(`${client.baseUrl}/api/v1/review/progress`, { headers })
      .then((r) => r.ok ? r.json() as Promise<{ languages: DayProgress[] }> : undefined)
      .then((j) => j && setProgress(j.languages)).catch(() => undefined);
  }, [client, fetchImpl]);

  const show = (next: Card | null, due?: number, news?: number) => {
    setCard(next); setShown(false); setTyped(""); setResult(null); startedAt.current = Date.now();
    if (due !== undefined) setCounts({ due, news: news ?? 0 });
  };
  useEffect(() => {
    client.reviewNext().then((r) => show(r.card, r.dueCount, r.newCount ?? 0), (e: Error) => setError(e.message));
    loadProgress();
  }, [client, loadProgress]);

  const answer = useCallback(async (rating: Rating) => {
    if (!card || busy) return;
    setBusy(true);
    try {
      const r = await client.answerReview(card.id, { rating, durationMs: Date.now() - startedAt.current });
      const n = await client.reviewNext(); // refresh counts; r.next is the same card
      show(r.next ?? n.card, n.dueCount, n.newCount ?? 0);
      loadProgress();
      setAnswered((x) => x + 1);
    } catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  }, [card, busy, client, loadProgress]);

  const audioUrl = useMediaUrl(client, card?.audioPath, fetchImpl);
  const imageUrl = useMediaUrl(client, card?.imagePath, fetchImpl);
  const replay = useCallback(() => { const a = audioRef.current; if (a) { a.currentTime = 0; void a.play?.()?.catch?.(() => undefined); } }, []);
  useEffect(() => { if (audioUrl) replay(); }, [audioUrl, replay]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLElement && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
      if (!card) return;
      if (!shown && (e.key === " " || e.key === "Enter")) { e.preventDefault(); setShown(true); return; }
      if (e.key === "r") { replay(); return; }
      const hit = RATINGS.find((r) => r.key === e.key);
      if (hit && shown) void answer(hit.rating);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [card, shown, answer, replay]);

  const tpl = card?.template;
  const dictation = !!card && !!audioUrl && typeIt && (tpl === "listening" || tpl === "sentence");
  const hideText = (tpl === "listening" || dictation) && !shown;
  // the card's word in its sentence: a gap on cloze cards, highlighted everywhere else
  const target = card && tpl !== "word" ? clozeParts(card.sentence, card.lemma, card.tokens, card.lemmaId) : null;
  const cloze = tpl === "cloze" ? target : null;
  const hasReadings = !!card?.lang && READING_LANGS.has(card.lang) && !!card.tokens?.length;
  const submit = () => {
    if (!card) return;
    const r = checkDictation(card.sentence, typed);
    setResult(r); setShown(true);
  };
  const suggested = result ? suggestRating(result) : undefined;
  const sentence = (full: boolean) => {
    if (!card) return null;
    if (cloze && !full) return <>{cloze[0]}<span className="cloze-gap" aria-label="missing word" />{cloze[2]}</>;
    const at = target ? (card.tokens ?? []).findIndex((t) => t.start === target[0].length) : -1;
    const withReadings = hasReadings && card.lang
      ? <span className="card-readings"><CueText cue={{ id: card.id, startMs: 0, endMs: 0, text: card.sentence, tokens: [...(card.tokens ?? [])] }}
          lang={card.lang as never} readings={readings} readingStyle={readingStyle} {...(at >= 0 ? { selectedIndex: at } : {})} /></span>
      : null;
    if (target) return withReadings && at >= 0
      ? withReadings
      : <>{target[0]}<mark className="target">{target[1]}</mark>{target[2]}</>;
    return withReadings ?? card.sentence;
  };
  return (
    <div className="review">
      <header className="page-head"><h1>Review</h1></header>
      <GoalBar source={goal} refresh={answered} />
      {error && <p className="error" role="alert">{error}</p>}
      <div className="review-bar">
        <p data-testid="counts" className="review-counts"><span className="due">{counts.due} due</span> · <span className="new">{counts.news} new</span></p>
        <ul className="day-progress" data-testid="progress">
          {progress.map((p) => (
            <li key={p.lang} data-testid={`progress-${p.lang}`} title={`new ${p.newDone}/${p.newLimit} · reviews ${p.reviewsDone}/${p.reviewsLimit}`}>
              <b>{p.lang || "?"}</b> new {p.newDone}/{p.newLimit} · reviews {p.reviewsDone}/{p.reviewsLimit}
              <progress max={Math.max(p.newLimit + p.reviewsLimit, 1)} value={p.newDone + p.reviewsDone} />
            </li>
          ))}
        </ul>
        {hasReadings && (
          <label className="toggle readings-pick">{readingName(card?.lang)}{" "}
            <select aria-label="Readings on cards" data-testid="readings" value={readings}
              onChange={(e) => { const v = e.target.value as ReadingMode; setReadings(v); localStorage.setItem(READINGS_KEY, v); }}>
              {READING_CHOICES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
            {card?.lang === "ja" && (
              <select aria-label="Japanese reading style" value={readingStyle}
                onChange={(e) => { const v = e.target.value as ReadingStyle; setReadingStyle(v); localStorage.setItem(STYLE_KEY, v); }}>
                <option value="native">かな</option><option value="roman">romaji</option>
              </select>
            )}
          </label>
        )}
        <label className="toggle"><input type="checkbox" checked={typeIt} data-testid="type-toggle"
          onChange={(e) => { setTypeIt(e.target.checked); localStorage.setItem(TYPE_KEY, e.target.checked ? "1" : "0"); }} />
          Type what you hear</label>
      </div>
      {card ? (
        <div className="lesson card" data-testid="card" data-template={card.template}>
          {audioUrl && <audio ref={audioRef} src={audioUrl} data-testid="card-audio" />}
          {audioUrl && <div className="listen"><button className="play-big" title="Replay audio (R)" aria-label="Replay audio (R)" onClick={replay}>▶</button></div>}
          {imageUrl && (!hideText || shown) && tpl !== "word" && <img className="card-img" src={imageUrl} alt="" />}
          {tpl === "word" && card.lemma && <p className="big-word" lang="und" data-testid="word">{card.lemma}</p>}
          {tpl === "word" && shown && card.reading && card.reading !== card.lemma && <p className="reading" data-testid="reading">{card.reading}</p>}
          {dictation && !shown && (
            <input className="answer" type="text" lang="und" autoFocus aria-label="What you hear" placeholder="Type what you hear"
              data-testid="dictation-input" value={typed} onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } }} />
          )}
          {result && (
            <p className="prompt dict-diff" data-testid="dictation-result" lang="und">
              {result.parts.map((p, i) => <span key={i} className={p.ok ? "ok" : "miss"}>{p.text}</span>)}
              <span className="pct"> — {Math.round(result.score * 100)}%{result.correct ? " ✓" : ""}</span>
            </p>
          )}
          {(tpl !== "word" || shown) && !hideText && !result && <p lang="und" className="prompt sentence" data-testid="sentence">{sentence(shown)}</p>}
          {hideText && !dictation && <p className="prompt dim">Listen, then show the answer</p>}
          {shown && (card.lemma || card.translation) && (
            <dl className="answer-parts" data-testid="answer">
              {card.lemma && tpl !== "word" && <>
                <dt>Word</dt>
                <dd data-testid="card-word">
                  <b lang={card.lang}>{card.lemma}</b>
                  {card.reading && card.reading !== card.lemma ? <span className="dim"> · {card.reading}</span> : null}
                  {target && target[1] !== card.lemma ? <span className="dim"> · here: <span lang={card.lang}>{target[1]}</span></span> : null}
                  {card.gloss ? <span data-testid="gloss"> — {card.gloss}</span> : null}
                </dd>
              </>}
              {tpl === "word" && card.gloss && <><dt>Meaning</dt><dd data-testid="gloss">{card.gloss}</dd></>}
              {card.translation && <>
                <dt>{tpl === "word" ? "Example" : "Sentence"}</dt>
                <dd className="tr" data-testid="translation">{card.translation}</dd>
              </>}
              {card.grammar?.length ? <>
                <dt>Grammar</dt>
                <dd data-testid="grammar">{card.grammar.map((g, i) => <span key={g.id}>{i ? "; " : ""}<span lang={card.lang}>{g.name}</span> <span className="dim">({g.meaning})</span></span>)}</dd>
              </> : null}
            </dl>
          )}
          {shown ? (
            <div className="lesson-foot rate">
              <button className="ghost" onClick={() => navigate(`/player?mediaId=${encodeURIComponent(card.media.mediaId)}&startMs=${Math.max(card.startMs - 1000, 0)}`)}>Watch in context</button>
              <div className="ratings">
                {RATINGS.map((r) => <button key={r.rating} disabled={busy} data-rating={r.rating} className={suggested === r.rating ? "suggested" : undefined}
                  onClick={() => void answer(r.rating)}>{r.key} · {r.label}</button>)}
              </div>
            </div>
          ) : (
            <div className="lesson-foot">
              <span className="dim small">{dictation ? "Enter checks" : "Space shows the answer"}{audioUrl ? " · R replays" : ""}</span>
              <div className="foot-actions">{dictation ? <button className="primary" onClick={submit}>Check (Enter)</button> : <button className="primary" onClick={() => setShown(true)}>Show answer (Space)</button>}</div>
            </div>
          )}
        </div>
      ) : card === null && <p className="empty" data-testid="empty">Nothing to review right now.</p>}
    </div>
  );
}
