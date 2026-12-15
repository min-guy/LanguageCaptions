import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import type { Job, MediaSummary, Settings } from "@lla/shared-types";
import type { EngineClient } from "@lla/engine-client";
import { useEngine, useJobs, useLoad } from "../../lib/engine";
import { ProgressBar } from "../../components/ProgressBar";
import { langLabel } from "../../lib/langs";

export const route = { label: "Library", order: 1 };

const ACTIVE: Job["status"][] = ["queued", "running", "waiting_network"];
const ALL = "\u0000all";
const CANCELLABLE = ["prepare", "translate", "transcribe", "library_copy"]; // sidebar entry: every video the app knows, in or outside the library folder

/** A8: ≥95% comfortable, 85–95% ideal, <80% hard. */
export function comprehensionBand(score: number): { label: string; cls: string } {
  const pct = score * 100;
  if (pct >= 95) return { label: "comfortable", cls: "ok" };
  if (pct >= 85) return { label: "ideal", cls: "ideal" };
  if (pct >= 80) return { label: "challenging", cls: "warn" };
  return { label: "hard", cls: "hard" };
}

export interface FolderNode { name: string; path: string; count: number; children: FolderNode[] }
interface Listing {
  root: string; path: string; tree: FolderNode[];
  folders: { name: string; path: string; count: number }[];
  items: { name: string; path: string; mediaId: string | null }[];
}
/** One card in the grid: a folder, or a video (inside the library folder when `path` is set). */
type Entry =
  | { kind: "folder"; name: string; path: string; count: number }
  | { kind: "video"; name: string; path?: string; mediaId: string | null; summary?: MediaSummary };

/** Per video, from GET /library/ready: is it ready to watch with a translation? */
type Ready = "translated" | "older" | "subtitles" | "none" | "busy";
const READY: Record<Ready, { label: string; cls: string; title: string }> = {
  translated: { label: "translated", cls: "ready", title: "Translated line by line: ready to watch" },
  older: { label: "older translation", cls: "warn", title: "Translated the older way (Translate ahead redoes it line by line)" },
  subtitles: { label: "not translated", cls: "off", title: "Has subtitles, not translated yet" },
  none: { label: "no subtitles", cls: "off", title: "No subtitles yet (Translate ahead can make them)" },
  busy: { label: "in progress", cls: "ok", title: "Queued or being translated now" },
};
interface PrepareResult { jobIds: string[]; skipped: { ready: number; busy: number; noSubtitles: number; otherLanguage?: number } }
/** What Translate ahead was asked for: library paths (folders = every video inside) and/or media ids. */
interface PrepareTarget { name: string; paths: string[]; mediaIds: string[] }

const stem = (n: string) => n.replace(/\.[^.]+$/, "");
const clock = (ms: number) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;

export default function Library() {
  const [params, setParams] = useSearchParams();
  const folder = params.get("folder") ?? "";
  return <LibraryBrowser folder={folder} onFolder={(f) => setParams(f ? { folder: f } : {})} />;
}

/** Sidebar (folder tree) + grid of folders and videos. Also the Player's "nothing playing" screen. */
export function LibraryBrowser({ folder, onFolder }: { folder: string; onFolder: (path: string) => void }) {
  const { client, bridge } = useEngine();
  const nav = useNavigate();
  const jobsById = useJobs(client);
  const [q, setQ] = useState("");
  const [msg, setMsg] = useState<string>();
  const [renaming, setRenaming] = useState<string>();
  const [creating, setCreating] = useState(false);
  const all = folder === ALL;
  const { data: listing, error, reload } = useLoad<Listing>((c) => c.request("GET", "/library", { query: { path: all ? "" : folder } }), [folder]);
  const { data: media, reload: reloadMedia } = useLoad((c) => c.listMedia());
  const { data: ready, reload: reloadReady } = useLoad<{ tgt: string; states: Record<string, Ready> }>((c) => c.request("GET", "/library/ready"));
  const [preparing, setPreparing] = useState<PrepareTarget>();
  const refresh = () => { reload(); reloadMedia(); reloadReady(); };

  const jobs = Object.values(jobsById).filter((j) => ACTIVE.includes(j.status));
  const finished = Object.values(jobsById).filter((j) => j.status === "done" && (j.kind === "process_media" || j.kind === "library_copy")).length;
  useEffect(() => { if (finished) refresh(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [finished]);
  const [dismissed, setDismissed] = useState<string[]>([]);
  const recent = Date.now() - 12 * 3600_000;
  const failed = Object.values(jobsById).filter((j) => j.status === "failed" && ["prepare", "translate", "transcribe"].includes(j.kind)
    && !dismissed.includes(j.id) && (!j.updatedAt || Date.parse(j.updatedAt) > recent)
    && !Object.values(jobsById).some((k) => k.mediaId === j.mediaId && k.id !== j.id && (k.createdAt ?? "") > (j.createdAt ?? "")));
  const prepDone = Object.values(jobsById).filter((j) => ["prepare", "translate", "transcribe"].includes(j.kind) && !ACTIVE.includes(j.status)).length;
  useEffect(() => { if (prepDone) reloadReady(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [prepDone]);

  const byId = useMemo(() => new Map((media?.items ?? []).map((m) => [m.media.mediaId, m])), [media]);
  const entries: Entry[] = useMemo(() => {
    let xs: Entry[];
    if (all) {
      xs = [...(media?.items ?? [])].sort((a, b) => b.addedAt.localeCompare(a.addedAt))
        .map((m) => ({ kind: "video", name: m.media.title ?? m.media.mediaId, mediaId: m.media.mediaId, summary: m }));
    } else {
      xs = [
        ...(listing?.folders ?? []).map((f) => ({ kind: "folder" as const, ...f })),
        ...(listing?.items ?? []).map((i) => ({ kind: "video" as const, ...i, summary: i.mediaId ? byId.get(i.mediaId) : undefined })),
      ];
    }
    const ql = q.trim().toLowerCase();
    return ql ? xs.filter((e) => e.name.toLowerCase().includes(ql)) : xs;
  }, [all, media, listing, byId, q]);

  async function act(fn: (c: EngineClient) => Promise<unknown>) {
    if (!client) return;
    try { await fn(client); setMsg(undefined); } catch (e) { setMsg((e as Error).message); }
    refresh();
  }
  const move = (path: string, toFolder: string) => act((c) => c.request("POST", "/library/move", { body: { path, toFolder } }));
  const remove = (path: string | null, mediaId: string | null, name: string, isFolder = false) => {
    const msg = path
      ? `Move "${name}"${isFolder ? " and every video in it" : " and its subtitle files"} to the Trash?\nYou can restore it from the Trash.`
      : `Remove "${name}" from the Library list? The file itself is left where it is.`;
    if (!window.confirm(msg)) return;
    void act((c) => path ? c.request("POST", "/library/delete", { body: { path } }) : c.request("DELETE", `/media/${encodeURIComponent(mediaId!)}`));
  };
  const rename = (path: string, newName: string) => act((c) => c.request("POST", "/library/move", { body: { path, newName } }));
  const mkdir = (name: string) => act((c) => c.request("POST", "/library/folders", { body: { parent: all ? "" : folder, name } }));
  async function addVideos() {
    if (!bridge) return;
    const sources = await bridge.openPaths({ multiple: true });
    if (sources.length) {
      await act((c) => c.request("POST", "/library/add", { body: { sources, folder: all ? "" : folder } }));
      setMsg(`Copying ${sources.length} video${sources.length === 1 ? "" : "s"} into the library…`);
    }
  }
  async function prepare(t: PrepareTarget, opts: { transcribe: boolean; redo: boolean }) {
    setPreparing(undefined);
    if (!client) return;
    try {
      const r = await client.request("POST", "/library/prepare", { body: { paths: t.paths, mediaIds: t.mediaIds, ...opts } }) as PrepareResult;
      const n = r.jobIds.length;
      const why = [r.skipped.ready && `${r.skipped.ready} already translated`, r.skipped.busy && `${r.skipped.busy} already queued`,
        r.skipped.noSubtitles && `${r.skipped.noSubtitles} without subtitles`,
        r.skipped.otherLanguage && `${r.skipped.otherLanguage} spoken in a language you're not learning`].filter(Boolean).join(", ");
      setMsg(`${n ? `Translating ${n} video${n === 1 ? "" : "s"} ahead, one at a time. You can keep using the app.` : "Nothing to translate."}${why ? ` (${why})` : ""}`);
    } catch (e) { setMsg((e as Error).message); }
    reloadReady();
  }
  const folderTarget: PrepareTarget = all
    ? { name: "All videos", paths: [], mediaIds: (media?.items ?? []).map((m) => m.media.mediaId) }
    : { name: crumbsName(folder), paths: [folder], mediaIds: [] };
  const open = (mediaId: string | null) => { if (mediaId) nav(`/player?mediaId=${encodeURIComponent(mediaId)}`); };

  const crumbs = all ? [{ name: "All videos", path: ALL }] : [
    { name: "Library", path: "" },
    ...folder.split("/").filter(Boolean).map((n, i, xs) => ({ name: n, path: xs.slice(0, i + 1).join("/") })),
  ];

  return (
    <div className="lib">
      <aside className="lib-side">
        <button className="lib-add" onClick={() => void addVideos()} disabled={!bridge} title="Copy videos from your computer into this folder">＋ Add videos</button>
        <nav aria-label="Folders">
          <FolderRow name="Library" path="" depth={0} active={!all && folder === ""} onOpen={onFolder} onDropItem={move} icon="⌂" />
          {(listing?.tree ?? []).map((n) => <FolderTree key={n.path} node={n} depth={1} current={all ? null : folder} onOpen={onFolder} onDropItem={move} />)}
          <div className="lib-side-sep" />
          <FolderRow name="All videos" path={ALL} depth={0} active={all} onOpen={onFolder} icon="▤" />
        </nav>
        {listing && <p className="lib-root" title={listing.root}>Stored in {listing.root.replace(/^\/home\/[^/]+/, "~")}</p>}
        <WatchFolders />
      </aside>

      <section className="lib-main">
        <header className="lib-head">
          <ol className="lib-crumbs" aria-label="Path">
            {crumbs.map((c, i) => (
              <li key={c.path}>{i < crumbs.length - 1 ? <button onClick={() => onFolder(c.path)}>{c.name}</button> : <span aria-current="page">{c.name}</span>}</li>
            ))}
          </ol>
          <input className="lib-search" aria-label="Search" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} />
          {!all && <button onClick={() => setCreating(true)}>New folder</button>}
          <button className="primary" onClick={() => setPreparing(folderTarget)} disabled={!client}
            title="Translate every video here now, so they are ready to watch later">Translate ahead</button>
        </header>
        {preparing && <PrepareDialog target={preparing} onCancel={() => setPreparing(undefined)} onStart={(o) => void prepare(preparing, o)} />}
        {msg && <p className="note" onClick={() => setMsg(undefined)}>{msg}</p>}
        {error && <p className="error">{error}</p>}
        {failed.map((j) => (
          <p key={j.id} className="error lib-failed">
            <span>{jobLabel(j, byId)} stopped: {(j.error ?? "unknown error").replace(/^\w+: /, "")}</span>
            {/Settings → Models/.test(j.error ?? "") && <button className="link" onClick={() => nav("/settings?section=models")}>Open Settings → Models</button>}
            <button className="icon" aria-label="Dismiss" onClick={() => setDismissed((d) => [...d, j.id])}>×</button>
          </p>
        ))}
        {jobs.length > 0 && (
          <div className="lib-jobs" aria-label="Processing">
            {jobs.map((j) => (
              <div key={j.id} className="job">
                <div className="job-head">
                  <span>{jobLabel(j, byId)} · {j.status === "queued" ? "waiting its turn" : j.message ?? j.status}</span>
                  {CANCELLABLE.includes(j.kind) && <button className="link" onClick={() => void act((c) => c.request("POST", `/jobs/${j.id}/cancel`))}>Cancel</button>}
                </div>
                <ProgressBar value={j.progress} label={j.kind} />
              </div>
            ))}
          </div>
        )}

        <ul className="lib-grid" data-testid="media-list">
          {creating && (
            <li className="lib-card lib-folder">
              <div className="lib-thumb lib-folder-icon">📁</div>
              <NameInput initial="New folder" onDone={(n) => { setCreating(false); if (n) void mkdir(n); }} />
            </li>
          )}
          {entries.map((e) => e.kind === "folder" ? (
            <li key={e.path} className="lib-card lib-folder" tabIndex={0}
              onClick={() => renaming !== e.path && onFolder(e.path)} onKeyDown={(k) => { if (k.key === "Enter") onFolder(e.path); }}
              draggable onDragStart={(d) => d.dataTransfer.setData("text/lla-path", e.path)}
              onDragOver={(d) => d.preventDefault()} onDrop={(d) => { const p = d.dataTransfer.getData("text/lla-path"); if (p && p !== e.path) void move(p, e.path); }}>
              <div className="lib-thumb lib-folder-icon">📁</div>
              {renaming === e.path
                ? <NameInput initial={e.name} onDone={(n) => { setRenaming(undefined); if (n && n !== e.name) void rename(e.path, n); }} />
                : <div className="lib-title">{e.name}</div>}
              <div className="lib-meta"><small>{e.count} video{e.count === 1 ? "" : "s"}</small></div>
              <CardMenu onRename={() => setRenaming(e.path)} tree={listing?.tree ?? []} self={e.path} onMove={(to) => void move(e.path, to)}
                onPrepare={() => setPreparing({ name: e.name, paths: [e.path], mediaIds: [] })}
                onDelete={() => remove(e.path, null, e.name, true)} />
            </li>
          ) : (
            <VideoCard key={e.path ?? e.mediaId} e={e} client={client} ready={e.mediaId ? ready?.states[e.mediaId] : undefined}
              onPrepare={e.mediaId ? () => setPreparing({ name: e.path ? stem(e.name) : e.name, paths: [], mediaIds: [e.mediaId!] }) : undefined}
              renaming={!!e.path && renaming === e.path}
              onOpen={() => open(e.mediaId)}
              onRenameStart={e.path ? () => setRenaming(e.path) : undefined}
              onRenameDone={(n) => { setRenaming(undefined); if (e.path && n && n !== stem(e.name)) void rename(e.path, n); }}
              tree={listing?.tree ?? []} onMove={e.path ? (to) => void move(e.path!, to) : undefined}
              onDelete={e.path || e.mediaId ? () => remove(e.path ?? null, e.mediaId, e.path ? stem(e.name) : e.name) : undefined}
              onCopyIn={!e.path && e.summary?.localPath ? () => void act((c) => c.request("POST", "/library/add", { body: { sources: [e.summary!.localPath], folder: "" } })) : undefined} />
          ))}
        </ul>
        {listing && !all && entries.length === 0 && !creating && (
          <div className="lib-empty">
            <p>{q ? "Nothing matches." : "This folder is empty."}</p>
            {!q && <button onClick={() => void addVideos()} disabled={!bridge}>＋ Add videos</button>}
          </div>
        )}
      </section>
    </div>
  );
}

function VideoCard({ e, client, ready, onPrepare, renaming, onOpen, onRenameStart, onRenameDone, tree, onMove, onCopyIn, onDelete }: {
  e: Extract<Entry, { kind: "video" }>; client: EngineClient | null; ready?: Ready; onPrepare?: () => void; renaming: boolean; onOpen: () => void;
  onRenameStart?: () => void; onRenameDone: (n: string | null) => void; tree: FolderNode[];
  onMove?: (to: string) => void; onCopyIn?: () => void; onDelete?: () => void;
}) {
  const s = e.summary;
  const c = s?.comprehension;
  const band = c ? comprehensionBand(c.score) : null;
  const dur = s?.media.durationMs;
  const [thumbOk, setThumbOk] = useState(true);
  const title = e.path ? stem(e.name) : e.name;
  return (
    <li className="lib-card" tabIndex={0} title={e.path ?? s?.localPath ?? undefined}
      onClick={() => !renaming && onOpen()} onKeyDown={(k) => { if (k.key === "Enter" && !renaming) onOpen(); if (k.key === "F2") onRenameStart?.(); }}
      draggable={!!e.path} onDragStart={(d) => e.path && d.dataTransfer.setData("text/lla-path", e.path)}>
      <div className="lib-thumb">
        {e.mediaId && client && thumbOk
          ? <img src={client.mediaUrl(`/media/${encodeURIComponent(e.mediaId)}/thumb`)} alt="" loading="lazy" onError={() => setThumbOk(false)} />
          : <span className="lib-thumb-ph">▶</span>}
        {dur ? <span className="lib-dur">{clock(dur)}</span> : null}
        {s?.lastPositionMs && dur ? <span className="lib-resume" style={{ width: `${Math.min(100, (s.lastPositionMs / dur) * 100)}%` }} /> : null}
      </div>
      {renaming ? <NameInput initial={title} onDone={onRenameDone} /> : <div className="lib-title">{title}{s?.media.episode && !title.includes(s.media.episode) ? <small> · {s.media.episode}</small> : null}</div>}
      <div className="lib-meta">
        {!e.mediaId && <small>importing…</small>}
        {s?.lang && <small>{langLabel(s.lang)}</small>}
        {c && band && <span className={`badge ${band.cls}`} title={`${c.knownTokens ?? "?"}/${c.totalTokens ?? "?"} known words`}>{Math.round(c.score * 100)}% known</span>}
        {ready && ready !== "subtitles" && <span className={`badge ${READY[ready].cls}`} title={READY[ready].title}>{READY[ready].label}</span>}
      </div>
      {(onRenameStart || onMove || onCopyIn || onDelete || onPrepare) && <CardMenu onRename={onRenameStart} tree={tree} onMove={onMove} onCopyIn={onCopyIn} onDelete={onDelete} onPrepare={onPrepare} inLibrary={!!e.path} />}
    </li>
  );
}

/** ⋯ on a card: rename, move to a folder, or (videos outside the library) copy in. */
function CardMenu({ onRename, tree, self, onMove, onCopyIn, onDelete, onPrepare, inLibrary = true }: {
  onRename?: () => void; tree: FolderNode[]; self?: string; onMove?: (to: string) => void; onCopyIn?: () => void; onDelete?: () => void;
  onPrepare?: () => void; inLibrary?: boolean;
}) {
  const ref = useRef<HTMLDetailsElement>(null);
  const close = () => ref.current?.removeAttribute("open");
  const flat: { path: string; label: string }[] = [{ path: "", label: "Library" }];
  const walk = (ns: FolderNode[], d: number) => ns.forEach((n) => {
    if (self && (n.path === self || n.path.startsWith(self + "/"))) return;
    flat.push({ path: n.path, label: `${" ".repeat(d)}${n.name}` });
    walk(n.children, d + 1);
  });
  walk(tree, 1);
  return (
    <details ref={ref} className="lib-menu" onClick={(e) => e.stopPropagation()}>
      <summary aria-label="More actions">⋯</summary>
      <div className="lib-menu-body">
        {onPrepare && <button onClick={() => { close(); onPrepare(); }}>Translate ahead</button>}
        {onRename && <button onClick={() => { close(); onRename(); }}>Rename</button>}
        {onMove && <label>Move to
          <select value="" onChange={(e) => { close(); onMove(e.target.value); }}>
            <option value="" disabled>Choose a folder…</option>
            {flat.map((f) => <option key={f.path || "/"} value={f.path}>{f.label}</option>)}
          </select>
        </label>}
        {onCopyIn && <button onClick={() => { close(); onCopyIn(); }}>Copy into Library</button>}
        {onDelete && <button className="lib-danger" onClick={() => { close(); onDelete(); }}>{inLibrary ? "Move to Trash" : "Remove from list"}</button>}
      </div>
    </details>
  );
}

function crumbsName(folder: string): string {
  return folder.split("/").filter(Boolean).at(-1) ?? "Library";
}

function jobLabel(j: Job, byId: Map<string, MediaSummary>): string {
  const what = { library_copy: "Copying", process_media: "Processing", prepare: "Translating ahead", translate: "Translating", transcribe: "Making subtitles" }[j.kind] ?? j.kind;
  const m = j.mediaId ? byId.get(j.mediaId) : undefined;
  const name = m ? [m.media.title, m.media.episode].filter(Boolean).join(" · ") : "";
  return name ? `${what}: ${name}` : what;
}

/** Translate ahead: options, then queue. Videos run one at a time in the background. */
function PrepareDialog({ target, onCancel, onStart }: {
  target: PrepareTarget; onCancel: () => void; onStart: (o: { transcribe: boolean; redo: boolean }) => void;
}) {
  const [transcribe, setTranscribe] = useState(true);
  const [redo, setRedo] = useState(true);
  return (
    <div className="lib-dialog-back" onClick={onCancel}>
      <div className="lib-dialog card-box" role="dialog" aria-label="Translate ahead" onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => { if (e.key === "Escape") onCancel(); }}>
        <h3>Translate ahead: {target.name}</h3>
        <p>Each video is translated now and saved, so it's ready when you watch it, even offline. It runs in the background, one video at a time,
          using your choice in Settings → Translation. Closing the app pauses it; it carries on next time.</p>
        <label><input type="checkbox" checked={transcribe} onChange={(e) => setTranscribe(e.target.checked)} /> Make subtitles first for videos that have none (speech-to-text)</label>
        <label><input type="checkbox" checked={redo} onChange={(e) => setRedo(e.target.checked)} /> Redo older translations line by line</label>
        <div className="row">
          <button className="primary" autoFocus onClick={() => onStart({ transcribe, redo })}>Start</button>
          <button onClick={onCancel}>Cancel</button>
        </div>
      </div>
    </div>
  );
}

function NameInput({ initial, onDone }: { initial: string; onDone: (name: string | null) => void }) {
  const [v, setV] = useState(initial);
  const done = useRef(false);
  const finish = (x: string | null) => { if (!done.current) { done.current = true; onDone(x?.trim() || null); } };
  return (
    <input className="lib-rename" autoFocus value={v} aria-label="Name" onFocus={(e) => e.currentTarget.select()}
      onClick={(e) => e.stopPropagation()} onChange={(e) => setV(e.target.value)} onBlur={() => finish(v)}
      onKeyDown={(e) => { e.stopPropagation(); if (e.key === "Enter") finish(v); if (e.key === "Escape") finish(null); }} />
  );
}

function FolderRow({ name, path, depth, active, onOpen, onDropItem, icon, toggle }: {
  name: string; path: string; depth: number; active: boolean; onOpen: (p: string) => void;
  onDropItem?: (item: string, to: string) => void; icon?: string; toggle?: { open: boolean; set: (o: boolean) => void };
}) {
  const [over, setOver] = useState(false);
  return (
    <div className={`lib-row${active ? " active" : ""}${over ? " over" : ""}`} style={{ paddingLeft: 8 + depth * 14 }}
      onDragOver={onDropItem ? (e) => { e.preventDefault(); setOver(true); } : undefined} onDragLeave={() => setOver(false)}
      onDrop={onDropItem ? (e) => { setOver(false); const p = e.dataTransfer.getData("text/lla-path"); if (p && p !== path) onDropItem(p, path); } : undefined}>
      {toggle ? <button className="lib-twisty" aria-label={toggle.open ? "Collapse" : "Expand"} onClick={() => toggle.set(!toggle.open)}>{toggle.open ? "▾" : "▸"}</button> : <span className="lib-twisty">{icon ?? ""}</span>}
      <button className="lib-row-name" onClick={() => onOpen(path)} aria-current={active ? "page" : undefined}>{name}</button>
    </div>
  );
}

function FolderTree({ node, depth, current, onOpen, onDropItem }: {
  node: FolderNode; depth: number; current: string | null; onOpen: (p: string) => void; onDropItem: (item: string, to: string) => void;
}) {
  const inside = !!current && (current === node.path || current.startsWith(node.path + "/"));
  const [open, setOpen] = useState(inside);
  useEffect(() => { if (inside) setOpen(true); }, [inside]);
  return (
    <>
      <FolderRow name={node.name} path={node.path} depth={depth} active={current === node.path} onOpen={onOpen} onDropItem={onDropItem}
        toggle={node.children.length ? { open, set: setOpen } : undefined} icon="" />
      {open && node.children.map((c) => <FolderTree key={c.path} node={c} depth={depth + 1} current={current} onOpen={onOpen} onDropItem={onDropItem} />)}
    </>
  );
}

/** Folders outside the library that are imported automatically (files stay where they are). */
function WatchFolders() {
  const { client, bridge } = useEngine();
  const { data: settings, reload } = useLoad((c) => c.getSettings());
  const watch: string[] = ((settings?.user as { library?: { watchFolders?: string[] } } | undefined)?.library?.watchFolders) ?? [];
  async function setWatch(next: string[]) {
    if (!client || !settings) return;
    const user = { ...(settings.user ?? {}), library: { ...((settings.user as Record<string, unknown>)?.library as object ?? {}), watchFolders: next } };
    await client.putSettings({ ...settings, user } as Settings);
    reload();
  }
  async function add() {
    const [p] = (await bridge?.openPaths({ directory: true })) ?? [];
    if (p && !watch.includes(p)) {
      await setWatch([...watch, p]);
      await client?.request("POST", "/media/import-folder", { body: { path: p } }).catch(() => undefined);
    }
  }
  return (
    <details className="lib-watch">
      <summary>Watch folders</summary>
      <p><small>Videos in these folders show up under All videos without being copied.</small></p>
      <ul>{watch.map((w) => <li key={w} title={w}><span>{w.replace(/^\/home\/[^/]+/, "~")}</span> <button aria-label={`Stop watching ${w}`} onClick={() => void setWatch(watch.filter((x) => x !== w))}>×</button></li>)}</ul>
      <button onClick={() => void add()} disabled={!bridge || !settings}>Add folder…</button>
    </details>
  );
}
