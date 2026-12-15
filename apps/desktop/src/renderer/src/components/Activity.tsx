import type { Job } from "@lla/shared-types";
import { useEffect, useState } from "react";
import { NavLink } from "react-router";
import { useEngine } from "../lib/engine";

const ACTIVE: Job["status"][] = ["queued", "running", "waiting_network"];
const WHAT: Record<string, string> = {
  prepare: "Translating ahead", translate: "Translating", transcribe: "Making subtitles", download: "Downloading",
  library_copy: "Copying", process_media: "Processing", model_download: "Downloading a model",
};

/** Sidebar: what the app is doing in the background, from any screen (visibility of system status). */
export function Activity() {
  const { client } = useEngine();
  const [all, setAll] = useState<Job[]>([]);
  useEffect(() => {
    if (!client) return;
    let live = true;
    // live progress events, plus a light refresh (the engine may not be up when the sidebar first renders)
    const load = () => client.request<{ jobs: Job[] }>("GET", "/jobs", { query: { status: ACTIVE.join(","), limit: 50 } })
      .then((r) => live && setAll(r.jobs)).catch(() => undefined);
    void load();
    const t = setInterval(() => void load(), 4000);
    const off = client.on("job.progress", (j) => setAll((xs) => [j, ...xs.filter((x) => x.id !== j.id)]));
    return () => { live = false; clearInterval(t); off(); };
  }, [client]);
  const jobs = all.filter((j) => ACTIVE.includes(j.status) && WHAT[j.kind]);
  if (!jobs.length) return null;
  const running = jobs.find((j) => j.status === "running") ?? jobs[0]!;
  const more = jobs.length - 1;
  return (
    <NavLink to="/library" className="activity" title="Background work (see the Library to cancel)" aria-live="polite">
      <span className="activity-dot" aria-hidden="true" />
      <span className="activity-text">
        <b>{WHAT[running.kind]}</b>
        <small>{running.status === "running" ? `${Math.round(running.progress * 100)}%` : "waiting"}{more > 0 ? ` · ${more} more queued` : ""}</small>
      </span>
      <span className="activity-bar" style={{ width: `${Math.round(running.progress * 100)}%` }} />
    </NavLink>
  );
}
