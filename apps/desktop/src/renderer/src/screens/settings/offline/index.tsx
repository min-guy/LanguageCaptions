/** Settings → Offline: Offline mode switch and what each feature still needs to work offline. */
import type { OfflineStatus } from "@lla/shared-types";
import { useEffect, useState } from "react";
import { useEngine, useJobs } from "../../../lib/engine";
import { useSettings } from "../../../lib/settings";
import { ProgressBar } from "../../../components/ProgressBar";

export const section = { id: "offline", label: "Offline", order: 5 };

export default function Offline() {
  const { client } = useEngine();
  const { settings, save } = useSettings();
  const [status, setStatus] = useState<OfflineStatus>();
  const [error, setError] = useState<string>();
  const jobs = Object.values(useJobs(client)).filter((j) => j.kind === "model_download" && !["done", "failed", "cancelled"].includes(j.status));
  const load = () => client?.offlineStatus().then(setStatus, (e: Error) => setError(e.message));
  useEffect(() => { void load(); return client?.on("offline.changed", (p) => setStatus(p as OfflineStatus)); }, [client]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (jobs.length === 0) void load(); }, [jobs.length]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!status || !settings) return <p>Loading…</p>;
  const missing = status.assets.filter((a) => !a.installed);
  const missingGb = missing.reduce((n, a) => n + (a.sizeGb ?? 0), 0);
  return (
    <section aria-label="Offline mode">
      <h2>Offline mode</h2>
      <label><input type="checkbox" aria-label="Offline mode" checked={settings.offlineMode ?? false}
        onChange={(e) => void save({ offlineMode: e.target.checked }).then(load)} /> Offline mode — never use the network (downloads wait until it's off)</label>
      <p>{status.fullyOffline ? "Everything needed to study offline is installed." : `${missing.length} asset(s) missing (${missingGb.toFixed(1)} GB).`}</p>
      <table data-testid="readiness"><thead><tr><th>Feature</th><th>Offline</th><th>Missing</th></tr></thead><tbody>
        {status.features.map((f) => (
          <tr key={f.feature} className={f.available ? "ok" : "missing"}>
            <td>{f.feature}</td><td>{f.available ? "✓ ready" : "✗"}</td><td>{f.missingAssets?.join(", ")}</td>
          </tr>
        ))}
      </tbody></table>
      {jobs.map((j) => <div key={j.id}>{j.message ?? j.status}<ProgressBar value={j.progress} label={j.kind} /></div>)}
      <button disabled={status.fullyOffline || settings.offlineMode}
        onClick={() => void client?.downloadAllAssets().then(load, (e: Error) => setError(e.message))}>
        Download everything for offline use
      </button>
      {settings.offlineMode && !status.fullyOffline && <p><small>Turn Offline mode off to download.</small></p>}
      {error && <p className="error">{error}</p>}
    </section>
  );
}
