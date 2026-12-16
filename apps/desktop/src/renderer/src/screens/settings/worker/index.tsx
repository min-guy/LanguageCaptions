/** Settings → Home network (8B): use a stronger computer at home for the heavy work, or let other computers use
 * this one. Both sides are point and click: the sharing computer shows a 6-digit code, the other finds it on the
 * network and asks for that code. */
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { useEngine } from "../../../lib/engine";

export const section = { id: "worker", label: "Home network", order: 6.2 };

export interface WorkerStatus { paired: boolean; url?: string | null; roles: string[]; reachable?: boolean | null; info?: { gpu?: string | null; vramGb?: number | null; models?: Record<string, string> } | null; error?: string | null }
export interface ShareStatus { on: boolean; wanted: boolean; name: string; port: number; addresses: string[]; code?: string | null; paired: number; models: Record<string, string | null>; error?: string | null; firewall?: { kind: string; text: string; command?: string } | null }
interface Found { name: string; address: string; port: number; gpu?: string | null }

const ROLES: [string, string][] = [["asr", "Making subtitles from speech"], ["mt", "Translating subtitles"], ["llm", "AI explanations and Ask"]];

export default function HomeNetwork() {
  return (
    <section aria-label="Home network" data-testid="worker-settings">
      <h2>Home network</h2>
      <p className="hint">Got a stronger computer at home (a desktop with a good graphics card)? It can do the heavy work for this one: making subtitles from speech, translating and AI explanations. Install this app on both computers, switch on sharing on the strong one, and connect from the other.</p>
      <UseOther />
      <ShareThis />
    </section>
  );
}

function UseOther() {
  const { client } = useEngine();
  const [st, setSt] = useState<WorkerStatus>();
  const [found, setFound] = useState<Found[]>();
  const [searching, setSearching] = useState(false);
  const [picked, setPicked] = useState<string>();  // url being paired
  const [manual, setManual] = useState(false);
  const [url, setUrl] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const call = (p: Promise<WorkerStatus> | undefined) => {
    if (!p) return;
    setBusy(true); setError(undefined);
    p.then((s) => { setSt(s); if (s.paired) { setPicked(undefined); setCode(""); } }, (e: Error) => setError(e.message)).finally(() => setBusy(false));
  };
  const search = () => {
    if (!client) return;
    setSearching(true); setError(undefined);
    client.request<{ computers: Found[] }>("GET", "/remote-worker/discover")
      .then((r) => setFound(r.computers), (e: Error) => setError(e.message)).finally(() => setSearching(false));
  };
  useEffect(() => call(client?.request<WorkerStatus>("GET", "/remote-worker")), [client]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (st && !st.paired && found === undefined) search(); }, [st?.paired]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!st) return <p>Loading…</p>;
  const pair = (target: string) => call(client?.request<WorkerStatus>("POST", "/remote-worker/pair", { body: { url: target, code } }));
  const setRoles = (roles: string[]) => call(client?.request<WorkerStatus>("PUT", "/remote-worker", { body: { roles } }));
  const codeForm = (target: string) => (
    <form className="pair-code" onSubmit={(e) => { e.preventDefault(); pair(target); }}>
      <label>Code shown on that computer <input aria-label="Pairing code" inputMode="numeric" autoFocus value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} size={8} /></label>{" "}
      <button type="submit" disabled={busy || code.length !== 6}>Connect</button>{" "}
      <button type="button" className="ghost" onClick={() => setPicked(undefined)}>Cancel</button>
    </form>
  );
  return (
    <div className="card" data-testid="use-other">
      <h3>Use a stronger computer</h3>
      {!st.paired ? (
        <>
          {searching && <p>Looking for computers at home…</p>}
          {!searching && found && found.length === 0 && <p>No computer found. On the strong computer, open this app → Settings → Home network and switch on <b>Let other computers use this one</b>, then <button className="link" onClick={search}>look again</button>.</p>}
          {found && found.length > 0 && (
            <ul className="found-list">
              {found.map((f) => {
                const target = `http://${f.address}:${f.port}`;
                return (
                  <li key={target}>
                    <b>{f.name}</b>{f.gpu ? <span className="dim"> — {f.gpu}</span> : null}{" "}
                    {picked === target ? codeForm(target) : <button onClick={() => { setPicked(target); setCode(""); }} disabled={busy}>Connect</button>}
                  </li>
                );
              })}
            </ul>
          )}
          {found && found.length > 0 && !searching && <button className="link" onClick={search}>Look again</button>}
          <details open={manual} onToggle={(e) => setManual((e.target as HTMLDetailsElement).open)}>
            <summary>Not listed? Enter its address</summary>
            <label>Address <input aria-label="Address" placeholder="192.168.1.20" value={url} onChange={(e) => setUrl(e.target.value)} /></label>
            {url && codeForm(/^https?:\/\//.test(url) ? url : `http://${url.trim()}${/:\d+$/.test(url.trim()) ? "" : ":8765"}`)}
          </details>
        </>
      ) : (
        <>
          <p data-testid="worker-state">
            {st.reachable ? "✓ Connected to " : "Not reachable right now: "}{st.url}{st.reachable && st.info?.gpu ? ` — ${st.info.gpu}${st.info.vramGb ? ` (${st.info.vramGb} GB)` : ""}` : ""}
            {!st.reachable && <span className="dim"> (this computer does the work itself until it's back)</span>}
          </p>
          <fieldset>
            <legend>Let it do</legend>
            {ROLES.map(([role, label]) => (
              <label key={role} style={{ display: "block" }}>
                <input type="checkbox" checked={st.roles.includes(role)} disabled={busy}
                  onChange={(e) => setRoles(e.target.checked ? [...st.roles, role] : st.roles.filter((r) => r !== role))} />
                {" "}{label}{st.info?.models ? (st.info.models[role] ? <span className="dim"> — {st.info.models[role]}</span> : <span className="dim"> — it has no model for this yet (download one there in Settings → Models)</span>) : null}
              </label>
            ))}
          </fieldset>
          <button onClick={() => call(client?.request<WorkerStatus>("GET", "/remote-worker"))} disabled={busy}>Check again</button>{" "}
          <button className="ghost" onClick={() => { setFound(undefined); call(client?.request<WorkerStatus>("DELETE", "/remote-worker")); }} disabled={busy}>Disconnect</button>
        </>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  );
}

function ShareThis() {
  const { client } = useEngine();
  const navigate = useNavigate();
  const [st, setSt] = useState<ShareStatus>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const call = (p: Promise<ShareStatus> | undefined) => {
    if (!p) return;
    setBusy(true); setError(undefined);
    p.then(setSt, (e: Error) => setError(e.message)).finally(() => setBusy(false));
  };
  useEffect(() => call(client?.request<ShareStatus>("GET", "/share")), [client]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {  // a computer connecting shows up here
    if (!st?.on || !client) return;
    const t = setInterval(() => client.request<ShareStatus>("GET", "/share").then(setSt, () => undefined), 5000);
    return () => clearInterval(t);
  }, [st?.on, client]);
  if (!st) return null;
  const missing = ROLES.filter(([r]) => !st.models[r]);
  return (
    <div className="card" data-testid="share-this">
      <h3>Let other computers use this one</h3>
      <label><input type="checkbox" aria-label="Let other computers use this one" checked={st.on} disabled={busy}
        onChange={(e) => call(client?.request<ShareStatus>("PUT", "/share", { body: { on: e.target.checked } }))} /> Share this computer's models with my other computers at home</label>
      {st.error && <p className="error">Couldn't start sharing: {st.error}</p>}
      {st.on && (
        <>
          <p>On the other computer: Settings → Home network → <b>{st.name}</b> → Connect, and type this code:</p>
          <p className="share-code" data-testid="share-code">{st.code?.replace(/^(\d{3})(\d{3})$/, "$1 $2")}</p>
          <p className="dim">{st.paired ? `${st.paired} computer${st.paired === 1 ? " is" : "s are"} connected.` : "No computer connected yet."}{st.addresses.length ? ` Address: ${st.addresses.map((a) => `${a}:${st.port}`).join(", ")}` : ""}</p>
          {missing.length > 0 && (
            <p>It has no model yet for: {missing.map(([, l]) => l.toLowerCase()).join(", ")}. <button className="link" onClick={() => navigate("/settings?section=models")}>Download models</button> (a bigger graphics card can take the larger, better ones).</p>
          )}
          {st.firewall && (
            <details>
              <summary>The other computer can't find this one?</summary>
              <p>{st.firewall.text}</p>
              {st.firewall.command && <p><code className="copyable">{st.firewall.command}</code>{" "}
                <button className="link" onClick={() => void navigator.clipboard?.writeText(st.firewall!.command!)}>Copy</button></p>}
              <p className="dim">Both computers must be on the same home network (same Wi-Fi or router).</p>
            </details>
          )}
          {st.paired > 0 && <button className="ghost" disabled={busy} onClick={() => call(client?.request<ShareStatus>("POST", "/share/forget"))}>Disconnect all computers (new code)</button>}
        </>
      )}
      <p className="dim">Only computers on your home network that know the code can use it, and only for this work: your videos, words and settings stay private. Connections at home aren't encrypted, so don't switch this on in public Wi-Fi.</p>
      {error && <p className="error">{error}</p>}
    </div>
  );
}
