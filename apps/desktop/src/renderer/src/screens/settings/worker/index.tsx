/** Settings → Other computer (8B): pair a computer on this network that runs the engine with `--worker`, and
 * choose which work it does (speech recognition, translation, the AI assistant). */
import { useEffect, useState } from "react";
import { useEngine } from "../../../lib/engine";

export const section = { id: "worker", label: "Other computer", order: 6.2 };

export interface WorkerStatus { paired: boolean; url?: string | null; roles: string[]; reachable?: boolean | null; info?: { gpu?: string | null; vramGb?: number | null; models?: Record<string, string> } | null; error?: string | null }

const ROLES: [string, string][] = [["asr", "Speech recognition (Whisper)"], ["mt", "Translation"], ["llm", "AI assistant (explanations, Ask)"]];

export default function Worker() {
  const { client } = useEngine();
  const [st, setSt] = useState<WorkerStatus>();
  const [url, setUrl] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const call = (p: Promise<WorkerStatus> | undefined) => {
    if (!p) return;
    setBusy(true); setError(undefined);
    p.then(setSt, (e: Error) => setError(e.message)).finally(() => setBusy(false));
  };
  useEffect(() => call(client?.request<WorkerStatus>("GET", "/remote-worker")), [client]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!st) return <p>Loading…</p>;
  const setRoles = (roles: string[]) => call(client?.request<WorkerStatus>("PUT", "/remote-worker", { body: { roles } }));
  return (
    <section aria-label="Other computer" data-testid="worker-settings">
      <h2>Other computer</h2>
      <p className="hint">A stronger computer on your home network can do the heavy work for this one. On it, start the engine with <code>--worker</code>; it shows its address and a pairing code. While it is off or unreachable, this computer's own models are used.</p>
      {!st.paired ? (
        <form onSubmit={(e) => { e.preventDefault(); call(client?.request<WorkerStatus>("POST", "/remote-worker/pair", { body: { url, code } })); }}>
          <label>Address <input aria-label="Address" placeholder="http://192.168.1.20:8765" value={url} onChange={(e) => setUrl(e.target.value)} /></label>{" "}
          <label>Pairing code <input aria-label="Pairing code" value={code} onChange={(e) => setCode(e.target.value)} size={8} /></label>{" "}
          <button type="submit" disabled={busy || !url || !code}>Pair</button>
        </form>
      ) : (
        <>
          <p data-testid="worker-state">
            {st.url} — {st.reachable ? `connected${st.info?.gpu ? `, ${st.info.gpu}${st.info.vramGb ? ` (${st.info.vramGb} GB)` : ""}` : ""}` : `not reachable now${st.error ? ` (${st.error})` : ""}`}
          </p>
          <fieldset>
            <legend>Send this work to it</legend>
            {ROLES.map(([role, label]) => (
              <label key={role} style={{ display: "block" }}>
                <input type="checkbox" checked={st.roles.includes(role)} disabled={busy}
                  onChange={(e) => setRoles(e.target.checked ? [...st.roles, role] : st.roles.filter((r) => r !== role))} />
                {" "}{label}{st.info?.models ? (st.info.models[role] ? <span className="dim"> — {st.info.models[role]}</span> : <span className="dim"> — no model there yet</span>) : null}
              </label>
            ))}
          </fieldset>
          <button onClick={() => call(client?.request<WorkerStatus>("GET", "/remote-worker"))} disabled={busy}>Check again</button>{" "}
          <button className="ghost" onClick={() => call(client?.request<WorkerStatus>("DELETE", "/remote-worker"))} disabled={busy}>Unpair</button>
        </>
      )}
      {error && <p className="error">{error}</p>}
    </section>
  );
}
