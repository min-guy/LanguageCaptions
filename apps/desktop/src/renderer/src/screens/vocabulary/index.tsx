import { useLoad } from "../../lib/engine";

export const route = { label: "Vocabulary", order: 4 };

export default function Vocabulary() {
  const { data, error } = useLoad((c) => c.vocab({ sort: "recent", limit: 200 }));
  return (
    <div>
      <h1>Vocabulary</h1>
      {error && <p className="error">{error}</p>}
      <p>{data?.total ?? 0} words</p>
      <table><tbody>{data?.items.map((v) => <tr key={v.lemmaId}><td lang={v.lang}>{v.lemma}</td><td>{v.reading}</td><td>{v.state}</td><td>{v.seenCount}</td></tr>)}</tbody></table>
    </div>
  );
}
