/** Settings → Models: AI model picker per role with availability badges and downloads. */
import type { ModelInfo } from "@lla/shared-types";
import { useEffect, useState } from "react";
import { ModelList } from "../../../components/ModelList";
import { useEngine, useJobs, useLoad } from "../../../lib/engine";

export const section = { id: "models", label: "Models", order: 6 };

export function ModelsSection() {
  const { client } = useEngine();
  const jobs = useJobs(client);
  const { data, reload, error } = useLoad((c) => c.models());
  const [busy, setBusy] = useState(new Set<string>());
  useEffect(() => client?.on("models.changed", () => reload()), [client]); // eslint-disable-line react-hooks/exhaustive-deps
  if (error) return <p className="error">{error}</p>;
  if (!data) return <p>Loading models...</p>;
  const running = Object.values(jobs).filter((j) => j.kind === "model_download" && j.status !== "done").map((j) => j.progress);
  return (
    <>
      <p>Hardware profile: <b>{data.hardware.profile}</b> {running.length > 0 && <span>downloading... {Math.round(100 * running.reduce((a, b) => a + b, 0) / running.length)}%</span>}</p>
      <ModelList models={data.models} hardware={data.hardware} busy={busy}
        onSelect={(m: ModelInfo) => void client?.selectModel(m.entry.id, { role: m.entry.kind as "asr" }).then(reload)}
        onDownload={(m: ModelInfo) => { setBusy((s) => new Set(s).add(m.entry.id)); void client?.downloadModel(m.entry.id); }} />
    </>
  );
}

export default function Models() {
  return <section aria-label="Models"><h2>Models</h2><ModelsSection /></section>;
}
