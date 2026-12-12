import { useEngine, useJobs, useLoad } from "../../lib/engine";
import { ProgressBar } from "../../components/ProgressBar";

export const route = { label: "Library", order: 1 };

export default function Library() {
  const { client } = useEngine();
  const { data, error } = useLoad((c) => c.listMedia());
  const jobs = Object.values(useJobs(client)).filter((j) => j.status === "running" || j.status === "queued");
  return (
    <div>
      <h1>Library</h1>
      {error && <p className="error">{error}</p>}
      {jobs.map((j) => <div key={j.id}>{j.message ?? j.kind}<ProgressBar value={j.progress} label={j.kind} /></div>)}
      <ul className="cards">
        {data?.items.map((i) => (
          <li key={i.media.mediaId}>
            <b>{i.media.title ?? i.media.mediaId}</b> <small>{i.lang}</small>
            {i.comprehension && <span className="badge ok">{Math.round(i.comprehension.score * 100)}% understood</span>}
          </li>
        ))}
      </ul>
      {data && data.items.length === 0 && <p>No media yet.</p>}
    </div>
  );
}
