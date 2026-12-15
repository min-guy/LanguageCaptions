/** Daily goal: today's points from every kind of study, the target (editable) and the streak of days it was met. */
import { useCallback, useEffect, useState } from "react";
import type { Goal } from "../lib/training";

export interface GoalSource { get(): Promise<Goal>; setTarget(n: number): Promise<Goal> }

const LABELS: Record<string, string> = {
  reviews: "reviews", newWords: "new words", cards: "cards made", minutes: "minutes watched",
  dictation: "dictation lines", dictationCorrect: "written correctly",
};

export function GoalBar({ source, refresh = 0 }: { source: GoalSource; refresh?: number }) {
  const [g, setG] = useState<Goal>();
  const [edit, setEdit] = useState<string | null>(null);
  const load = useCallback(() => { source.get().then(setG, () => undefined); }, [source]);
  useEffect(load, [load, refresh]);
  if (!g) return null;
  const save = () => {
    const n = Number(edit);
    setEdit(null);
    if (Number.isFinite(n) && n >= 1) source.setTarget(Math.round(n)).then(setG, () => undefined);
  };
  const detail = Object.entries(g.today).filter(([, v]) => v > 0)
    .map(([k, v]) => `${v} ${LABELS[k] ?? k} (+${v * (g.pointsPer[k] ?? 0)})`).join(" · ");
  return (
    <div className={`goal${g.met ? " met" : ""}`} data-testid="goal">
      <div className="row">
        <b>Daily goal</b>
        <span data-testid="goal-points">{g.points} / {edit === null
          ? <button className="link" title="Change the daily goal" onClick={() => setEdit(String(g.target))}>{g.target}</button>
          : <input aria-label="Daily goal" type="number" min={1} value={edit} autoFocus style={{ width: 70 }}
              onChange={(e) => setEdit(e.target.value)} onBlur={save} onKeyDown={(e) => { if (e.key === "Enter") save(); if (e.key === "Escape") setEdit(null); }} />} points</span>
        {g.met && <span aria-label="goal met">✓</span>}
        <span className="dim" data-testid="goal-streak">{g.streakDays} day streak</span>
      </div>
      <progress max={g.target} value={Math.min(g.points, g.target)} />
      <p className="dim small">{detail || "Review, watch, save words or write lines from audio to earn points."}</p>
      <div className="goal-days" aria-label="Last 14 days">
        {g.days.map((d) => <span key={d.date} title={`${d.date}: ${d.points} points`} className={d.points >= g.target ? "hit" : d.points > 0 ? "some" : ""} />)}
      </div>
    </div>
  );
}
