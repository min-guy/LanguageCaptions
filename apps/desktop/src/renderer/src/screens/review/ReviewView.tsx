import type { Card, ReviewNextResponse, ReviewAnswerRequest, ReviewAnswerResponse } from "@lla/shared-types";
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

/** The card's word cut out of its sentence (cloze); null when the word isn't written in the sentence as is. */
export function clozeParts(sentence: string, word: string | undefined): [string, string, string] | null {
  if (!word) return null;
  const i = sentence.indexOf(word);
  return i < 0 ? null : [sentence.slice(0, i), word, sentence.slice(i + word.length)];
}

export function ReviewView({ client, fetchImpl = (...a) => fetch(...a) }: { client: ReviewClient; fetchImpl?: typeof fetch }) {
  const navigate = useNavigate();
  const [card, setCard] = useState<Card | null | undefined>(undefined);
  const [counts, setCounts] = useState({ due: 0, news: 0 });
  const [progress, setProgress] = useState<DayProgress[]>([]);
  const [shown, setShown] = useState(false);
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
  const cloze = card && tpl === "cloze" ? clozeParts(card.sentence, card.lemma) : null;
  const submit = () => {
    if (!card) return;
    const r = checkDictation(card.sentence, typed);
    setResult(r); setShown(true);
  };
  const suggested = result ? suggestRating(result) : undefined;
  const sentence = (full: boolean) => {
    if (!card) return null;
    if (cloze) return full
      ? <>{cloze[0]}<mark className="target">{cloze[1]}</mark>{cloze[2]}</>
      : <>{cloze[0]}<span className="cloze-gap" aria-label="missing word" />{cloze[2]}</>;
    return card.sentence;
  };
  return (
    <div className="review">
      <h1>Review</h1>
      <GoalBar source={goal} refresh={answered} />
      {error && <p className="error" role="alert">{error}</p>}
      <p data-testid="counts" className="row">{counts.due} due · {counts.news} new
        <label className="row dim"><input type="checkbox" checked={typeIt} data-testid="type-toggle"
          onChange={(e) => { setTypeIt(e.target.checked); localStorage.setItem(TYPE_KEY, e.target.checked ? "1" : "0"); }} />
          Type what you hear (cards with audio)</label>
      </p>
      <ul className="day-progress" data-testid="progress">
        {progress.map((p) => (
          <li key={p.lang} data-testid={`progress-${p.lang}`}>
            <b>{p.lang || "?"}</b> new {p.newDone}/{p.newLimit} · reviews {p.reviewsDone}/{p.reviewsLimit}
            <progress max={Math.max(p.newLimit + p.reviewsLimit, 1)} value={p.newDone + p.reviewsDone} />
          </li>
        ))}
      </ul>
      {card ? (
        <div className="card" data-testid="card" data-template={card.template}>
          {audioUrl && <audio ref={audioRef} src={audioUrl} data-testid="card-audio" />}
          {audioUrl && <button onClick={replay}>Replay audio (R)</button>}
          {imageUrl && (!hideText || shown) && tpl !== "word" && <img src={imageUrl} alt="" style={{ maxWidth: "100%", maxHeight: 280 }} />}
          {tpl === "word" && card.lemma && <p className="big-word" lang="und" data-testid="word">{card.lemma}</p>}
          {tpl === "word" && shown && card.reading && card.reading !== card.lemma && <p className="dim" data-testid="reading">{card.reading}</p>}
          {dictation && !shown && (
            <input type="text" lang="und" autoFocus aria-label="What you hear" placeholder="Type what you hear, then Enter"
              data-testid="dictation-input" value={typed} onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); submit(); } }} />
          )}
          {result && (
            <p className="dict-diff" data-testid="dictation-result" lang="und">
              {result.parts.map((p, i) => <span key={i} className={p.ok ? "ok" : "miss"}>{p.text}</span>)}
              <span className="dim"> — {Math.round(result.score * 100)}%{result.correct ? " ✓" : ""}</span>
            </p>
          )}
          {(tpl !== "word" || shown) && !hideText && !result && <p lang="und" className="sentence" data-testid="sentence">{sentence(shown)}</p>}
          {shown ? (
            <>
              {card.translation && <p data-testid="translation">{card.translation}</p>}
              <div className="ratings">
                {RATINGS.map((r) => <button key={r.rating} disabled={busy} className={suggested === r.rating ? "suggested" : undefined}
                  onClick={() => void answer(r.rating)}>{r.key} · {r.label}</button>)}
              </div>
              <button onClick={() => navigate(`/player?mediaId=${encodeURIComponent(card.media.mediaId)}&startMs=${Math.max(card.startMs - 1000, 0)}`)}>Watch in context</button>
            </>
          ) : dictation ? <button onClick={submit}>Check (Enter)</button> : <button onClick={() => setShown(true)}>Show answer (Space)</button>}
        </div>
      ) : card === null && <p data-testid="empty">Nothing to review right now.</p>}
    </div>
  );
}
