/** Settings → Extras: the programs the engine runs (ffmpeg, llama-server, Java), whether each was found, and how
 *  to install a missing one. The Windows installer ships all three. */
import type { ExternalTool } from "@lla/shared-types";
import { useEffect, useState } from "react";
import { useEngine } from "../../../lib/engine";

export const section = { id: "extras", label: "Extras", order: 6.5 };

export default function Extras() {
  const { client, bridge } = useEngine();
  const [tools, setTools] = useState<ExternalTool[]>();
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  const load = () => {
    setBusy(true);
    return client?.tools().then((r) => { setTools(r.tools); setError(undefined); }, (e: Error) => setError(e.message)).finally(() => setBusy(false));
  };
  useEffect(() => { void load(); }, [client]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!tools) return error ? <p className="error">{error}</p> : <p>Checking…</p>;
  return (
    <section aria-label="Extras">
      <h2>Extras</h2>
      <p>Programs the app uses besides its own code. Optional ones only turn on extra features.</p>
      <table data-testid="tools"><thead><tr><th>Program</th><th>Used for</th><th>Status</th></tr></thead><tbody>
        {tools.map((t) => (
          <tr key={t.id} className={t.found ? "ok" : "missing"} data-testid={`tool-${t.id}`}>
            <td>{t.label}{t.required ? "" : <small> (optional)</small>}</td>
            <td>{t.neededFor}</td>
            <td>
              {t.found
                ? <>✓ {t.bundled ? "included with the app" : "found"}{t.version && <><br /><small>{t.version}</small></>}{t.path && <><br /><small><code>{t.path}</code></small></>}</>
                : <>✗ not found{t.installHint && <><br /><small>Install: <code>{t.installHint}</code></small></>}</>}
            </td>
          </tr>
        ))}
      </tbody></table>
      {tools.some((t) => t.id === "java" && t.found) && <p><small>Java is set up. The Vietnamese word splitter's files download with "Download everything" in Settings → Offline.</small></p>}
      <button disabled={busy} onClick={() => void load()}>{busy ? "Checking…" : "Check again"}</button>
      <p><small>Installed something just now? The app only sees it after a restart.</small>{" "}
        {bridge && <button onClick={() => void bridge.relaunch()}>Restart app</button>}</p>
    </section>
  );
}
