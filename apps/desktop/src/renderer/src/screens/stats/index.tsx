import { useLoad } from "../../lib/engine";

export const route = { label: "Stats", order: 5 };

export default function Stats() {
  const { data, error } = useLoad((c) => c.stats());
  const t = data?.totals;
  return (
    <div>
      <h1>Stats</h1>
      {error && <p className="error">{error}</p>}
      {t && <dl><dt>Known words</dt><dd>{t.knownWords ?? 0}</dd><dt>Learning</dt><dd>{t.learningWords ?? 0}</dd><dt>Cards</dt><dd>{t.cards ?? 0}</dd><dt>Streak</dt><dd>{t.reviewStreakDays ?? 0} days</dd></dl>}
      <table><tbody>{data?.days.slice(-14).map((d) => <tr key={d.date}><td>{d.date}</td><td>{Math.round(d.watchedMs / 60000)} min</td><td>{d.reviews} reviews</td><td>{d.lookups} lookups</td></tr>)}</tbody></table>
    </div>
  );
}
