import type { StatsDay } from "@lla/shared-types";
import { useMemo, useState } from "react";
import { GoalBar } from "../../components/GoalBar";
import { useEngine, useLoad } from "../../lib/engine";
import { goalSource } from "../practice";

export const route = { label: "Stats", order: 5 };

/** Minimal SVG bar/line chart (no chart library). */
export function Chart({ title, values, labels, line = false, unit = "" }: { title: string; values: number[]; labels: string[]; line?: boolean; unit?: string }) {
  const W = 560, H = 120, max = Math.max(1, ...values);
  const bw = W / Math.max(1, values.length);
  const y = (v: number) => H - (v / max) * (H - 14);
  const last = values.at(-1) ?? 0;
  return (
    <figure className="chart" aria-label={title}>
      <figcaption>{title} <span className="dim">— {line ? `${Math.round(last)}${unit}` : `max ${Math.round(max)}${unit}`}</span></figcaption>
      <svg viewBox={`0 0 ${W} ${H + 16}`} role="img">
        {line ? (
          <polyline fill="none" stroke="currentColor" strokeWidth="2" points={values.map((v, i) => `${i * bw + bw / 2},${y(v)}`).join(" ")} />
        ) : values.map((v, i) => (
          <rect key={i} x={i * bw + 1} y={y(v)} width={Math.max(1, bw - 2)} height={H - y(v)} fill="currentColor" opacity={0.75}>
            <title>{`${labels[i]}: ${Math.round(v * 10) / 10}${unit}`}</title>
          </rect>
        ))}
        <text x="0" y={H + 13} fontSize="10" fill="currentColor" opacity=".6">{labels[0]}</text>
        <text x={W} y={H + 13} fontSize="10" fill="currentColor" opacity=".6" textAnchor="end">{labels.at(-1)}</text>
      </svg>
    </figure>
  );
}

export function series(days: StatsDay[], knownNow: number) {
  const totalNew = days.reduce((n, d) => n + d.newWords, 0);
  let acc = Math.max(0, knownNow - totalNew);
  return {
    known: days.map((d) => (acc += d.newWords)),
    minutes: days.map((d) => d.watchedMs / 60000),
    reviews: days.map((d) => d.reviews),
    lookupsPerMin: days.map((d) => (d.watchedMs > 60000 ? d.lookups / (d.watchedMs / 60000) : 0)),
  };
}

export default function Stats() {
  const [days, setDays] = useState(30);
  const { data, error } = useLoad((c) => c.request<{ days: StatsDay[]; totals: Record<string, number> }>("GET", `/stats?days=${days}`), [days]);
  const t = data?.totals;
  const s = data ? series(data.days, (t?.knownWords ?? 0) + (t?.learningWords ?? 0)) : null;
  const labels = data?.days.map((d) => d.date.slice(5)) ?? [];
  const { client } = useEngine();
  const goal = useMemo(() => (client ? goalSource(client) : null), [client]);
  return (
    <div className="stats">
      <div className="page-head">
        <h1>Stats</h1>
        <select className="lang-pick" aria-label="Range" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={14}>2 weeks</option><option value={30}>30 days</option><option value={90}>90 days</option><option value={365}>1 year</option>
        </select>
      </div>
      {goal && <GoalBar source={goal} />}
      {error && <p className="error">{error}</p>}
      {t && (
        <dl className="totals">
          <div><dt>Known words</dt><dd>{t.knownWords ?? 0}</dd></div>
          <div><dt>Learning</dt><dd>{t.learningWords ?? 0}</dd></div>
          <div><dt>Cards</dt><dd>{t.cards ?? 0}</dd></div>
          <div><dt>Watched</dt><dd>{Math.round((t.watchedMs ?? 0) / 3_600_000 * 10) / 10} h</dd></div>
          <div><dt>Review streak</dt><dd>{t.reviewStreakDays ?? 0} days</dd></div>
        </dl>
      )}
      {s && (
        <div className="charts">
          <Chart title="Known + learning words" values={s.known} labels={labels} line />
          <Chart title="Watch time" values={s.minutes} labels={labels} unit=" min" />
          <Chart title="Reviews" values={s.reviews} labels={labels} />
          <Chart title="Lookups per minute watched" values={s.lookupsPerMin} labels={labels} />
        </div>
      )}
    </div>
  );
}
