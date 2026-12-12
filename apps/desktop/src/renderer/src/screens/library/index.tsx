import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router";
import type { Job, MediaSummary, Settings } from "@lla/shared-types";
import { useEngine, useJobs, useLoad } from "../../lib/engine";
import { ProgressBar } from "../../components/ProgressBar";

export const route = { label: "Library", order: 1 };

const ACTIVE: Job["status"][] = ["queued", "running", "waiting_network"];
const LANG_NAMES: Record<string, string> = { ja: "日本語", ko: "한국어", zh: "中文", vi: "Tiếng Việt", de: "Deutsch", ru: "Русский", en: "English" };

/** A8: ≥95% comfortable, 85–95% ideal, <80% hard. */
export function comprehensionBand(score: number): { label: string; cls: string } {
  const pct = score * 100;
  if (pct >= 95) return { label: "comfortable", cls: "ok" };
  if (pct >= 85) return { label: "ideal", cls: "ideal" };
  if (pct >= 80) return { label: "challenging", cls: "warn" };
  return { label: "hard", cls: "hard" };
}

export default function Library() {
  const { client, bridge } = useEngine();
  const nav = useNavigate();
  const jobsById = useJobs(client);
  const [lang, setLang] = useState<string>("all");
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<"added" | "comprehension" | "title">("added");
  const [msg, setMsg] = useState<string>();
  const { data, error, reload } = useLoad((c) => c.listMedia());
  const { data: settings, reload: reloadSettings } = useLoad((c) => c.getSettings());

  const jobs = Object.values(jobsById).filter((j) => ACTIVE.includes(j.status));
  const doneCount = Object.values(jobsById).filter((j) => j.status === "done" && j.kind === "process_media").length;
  // refresh the list when processing jobs finish
  useEffect(() => { if (doneCount) reload(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [doneCount]);

  const items = useMemo(() => {
    let xs: MediaSummary[] = data?.items ?? [];
    if (lang !== "all") xs = xs.filter((i) => i.lang === lang);
    if (q) xs = xs.filter((i) => (i.media.title ?? "").toLowerCase().includes(q.toLowerCase()));
    const by = {
      added: (a: MediaSummary, b: MediaSummary) => b.addedAt.localeCompare(a.addedAt),
      title: (a: MediaSummary, b: MediaSummary) => `${a.media.title}${a.media.episode}`.localeCompare(`${b.media.title}${b.media.episode}`),
      comprehension: (a: MediaSummary, b: MediaSummary) => (b.comprehension?.score ?? -1) - (a.comprehension?.score ?? -1),
    }[sort];
    return [...xs].sort(by);
  }, [data, lang, q, sort]);
  const langs = useMemo(() => [...new Set((data?.items ?? []).map((i) => i.lang).filter(Boolean))] as string[], [data]);
  const watch: string[] = ((settings?.user as { library?: { watchFolders?: string[] } } | undefined)?.library?.watchFolders) ?? [];

  async function add(directory: boolean) {
    if (!client || !bridge) return;
    const paths = await bridge.openPaths({ directory, multiple: !directory });
    let n = 0;
    for (const path of paths) {
      try {
        if (directory) n += (await client.request<{ items: unknown[] }>("POST", "/media/import-folder", { body: { path } })).items.length;
        else { await client.importMedia({ path }); n += 1; }
      } catch (e) { setMsg((e as Error).message); }
    }
    if (paths.length) { setMsg(n ? `Processing ${n} file${n === 1 ? "" : "s"}…` : "No new media found."); reload(); }
  }

  async function setWatch(next: string[]) {
    if (!client || !settings) return;
    const user = { ...(settings.user ?? {}), library: { ...((settings.user as Record<string, unknown>)?.library as object ?? {}), watchFolders: next } };
    await client.putSettings({ ...settings, user } as Settings);
    reloadSettings();
  }
  async function addWatch() {
    const [p] = (await bridge?.openPaths({ directory: true })) ?? [];
    if (p && !watch.includes(p)) {
      await setWatch([...watch, p]);
      await client?.request("POST", "/media/import-folder", { body: { path: p } }).catch(() => undefined);
      reload();
    }
  }

  return (
    <div className="library">
      <header className="row">
        <h1>Library</h1>
        <button onClick={() => void add(false)} disabled={!bridge}>Add files…</button>
        <button onClick={() => void add(true)} disabled={!bridge}>Add folder…</button>
      </header>
      {msg && <p className="note" onClick={() => setMsg(undefined)}>{msg}</p>}
      {error && <p className="error">{error}</p>}

      {jobs.length > 0 && (
        <section className="jobs" aria-label="Processing">
          {jobs.map((j) => (
            <div key={j.id} className="job">
              <span>{j.kind === "process_media" ? "Processing" : j.kind} · {j.status === "waiting_network" ? "waiting for network" : j.message ?? j.status}</span>
              <ProgressBar value={j.progress} label={j.kind} />
            </div>
          ))}
        </section>
      )}

      <div className="row filters">
        <select aria-label="Language" value={lang} onChange={(e) => setLang(e.target.value)}>
          <option value="all">All languages</option>
          {langs.map((l) => <option key={l} value={l}>{LANG_NAMES[l] ?? l}</option>)}
        </select>
        <input aria-label="Search" placeholder="Search…" value={q} onChange={(e) => setQ(e.target.value)} />
        <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value as typeof sort)}>
          <option value="added">Recently added</option>
          <option value="comprehension">Easiest first</option>
          <option value="title">Title</option>
        </select>
      </div>

      <ul className="cards" data-testid="media-list">
        {items.map((i) => {
          const c = i.comprehension;
          const band = c ? comprehensionBand(c.score) : null;
          return (
            <li key={i.media.mediaId} onClick={() => nav(`/player?mediaId=${encodeURIComponent(i.media.mediaId)}`)} tabIndex={0}
              onKeyDown={(e) => { if (e.key === "Enter") nav(`/player?mediaId=${encodeURIComponent(i.media.mediaId)}`); }}>
              <b>{i.media.title ?? i.media.mediaId}</b>{i.media.episode && <small> · {i.media.episode}</small>}
              <div className="meta">
                {i.lang && <span className="badge">{LANG_NAMES[i.lang] ?? i.lang}</span>}
                {c && band && <span className={`badge ${band.cls}`} title={`${c.knownTokens ?? "?"}/${c.totalTokens ?? "?"} known words · ${c.unknownLemmas ?? "?"} unknown lemmas`}>{Math.round(c.score * 100)}% · {band.label}</span>}
                {i.lastPositionMs ? <small>resume at {Math.floor(i.lastPositionMs / 60000)}:{String(Math.floor(i.lastPositionMs / 1000) % 60).padStart(2, "0")}</small> : null}
              </div>
            </li>
          );
        })}
      </ul>
      {data && data.items.length === 0 && <p>No media yet. Add files or a folder of episodes.</p>}

      <section className="watch">
        <h2>Watch folders</h2>
        <p><small>New files in these folders are imported automatically.</small></p>
        <ul>{watch.map((w) => <li key={w}>{w} <button onClick={() => void setWatch(watch.filter((x) => x !== w))}>Remove</button></li>)}</ul>
        <button onClick={() => void addWatch()} disabled={!bridge || !settings}>Add watch folder…</button>
      </section>
    </div>
  );
}
