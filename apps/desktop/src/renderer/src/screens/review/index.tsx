import { useState } from "react";
import { useEngine, useLoad } from "../../lib/engine";

export const route = { label: "Review", order: 3 };

export default function Review() {
  const { client } = useEngine();
  const { data, reload, error } = useLoad((c) => c.reviewNext());
  const [shown, setShown] = useState(false);
  const card = data?.card;
  const answer = async (rating: "again" | "hard" | "good" | "easy") => {
    if (!client || !card) return;
    await client.answerReview(card.id, { rating });
    setShown(false); reload();
  };
  return (
    <div>
      <h1>Review</h1>
      {error && <p className="error">{error}</p>}
      <p>{data?.dueCount ?? 0} due</p>
      {card ? (
        <div className="card">
          <p lang="und">{card.sentence}</p>
          {shown ? <><p>{card.translation}</p>{(["again", "hard", "good", "easy"] as const).map((r) => <button key={r} onClick={() => void answer(r)}>{r}</button>)}</> : <button onClick={() => setShown(true)}>Show answer</button>}
        </div>
      ) : data && <p>Nothing to review.</p>}
    </div>
  );
}
