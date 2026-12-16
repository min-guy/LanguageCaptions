import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router";
import type { Lang } from "@lla/shared-types";
import { useEngine } from "../../lib/engine";
import { NAMES, TARGETS } from "../../lib/langs";

export const route = { label: "Grammar", order: 4.5 };

interface Example { mediaId: string; title: string; startMs: number; endMs: number; text: string }
export interface GrammarPattern { id: string; name: string; meaning: string; status: "new" | "learning" | "known"; seen: number; videos: number; examples: Example[] }

const STATUSES = ["new", "learning", "known"] as const;

/** 8F: the common grammar patterns of a language, how often your videos use them, examples to watch in context. */
export default function Grammar() {
  const { client } = useEngine();
  const navigate = useNavigate();
  const [lang, setLang] = useState<Lang>(() => (localStorage.getItem("lla.grammar.lang") as Lang | null) ?? "ko");
  const [langs, setLangs] = useState<Lang[]>(TARGETS);
  const [rows, setRows] = useState<GrammarPattern[]>();
  const [show, setShow] = useState<"all" | "new" | "learning" | "known">("all");
  const [error, setError] = useState<string>();

  useEffect(() => {
    if (!client) return;
    void client.getSettings().then((s) => {
      const mine = (s.targetLangs ?? []).filter((l): l is Lang => TARGETS.includes(l as Lang));
      if (mine.length) { setLangs(mine); if (!mine.includes(lang)) setLang(mine[0]!); }
    }, () => undefined);
  }, [client]); // eslint-disable-line react-hooks/exhaustive-deps

  const load = useCallback(() => {
    if (!client) return;
    localStorage.setItem("lla.grammar.lang", lang);
    client.request<{ patterns: GrammarPattern[] }>("GET", `/grammar?lang=${encodeURIComponent(lang)}`)
      .then((r) => setRows(r.patterns), (e: Error) => setError(e.message));
  }, [client, lang]);
  useEffect(load, [load]);

  const setStatus = (id: string, status: GrammarPattern["status"]) => {
    setRows((rs) => rs?.map((r) => (r.id === id ? { ...r, status } : r)));
    client?.request("PUT", `/grammar/${encodeURIComponent(id)}`, { body: { status } }).catch((e: Error) => { setError(e.message); load(); });
  };

  const shown = (rows ?? []).filter((r) => show === "all" || r.status === show);
  return (
    <section className="grammar" data-testid="grammar">
      <header className="row">
        <h2>Grammar</h2>
        <select aria-label="Language" value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
          {langs.map((l) => <option key={l} value={l}>{NAMES[l]}</option>)}
        </select>
        <select aria-label="Show" value={show} onChange={(e) => setShow(e.target.value as typeof show)}>
          <option value="all">All patterns</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s[0]!.toUpperCase() + s.slice(1)}</option>)}
        </select>
      </header>
      <p className="hint">Common patterns, counted in the lines of your videos. The matching is simple, so a few lines may be counted that don't really use the pattern.</p>
      {error && <p className="error" onClick={() => setError(undefined)}>{error}</p>}
      {!rows ? <p>Loading…</p> : (
        <ul className="grammar-list">
          {shown.map((p) => (
            <li key={p.id} data-status={p.status}>
              <div className="grammar-head">
                <strong lang={lang}>{p.name}</strong> <span className="dim">{p.meaning}</span>
                <span className="grammar-seen">{p.seen ? `${p.seen} line${p.seen === 1 ? "" : "s"} in ${p.videos} video${p.videos === 1 ? "" : "s"}` : "not seen yet"}</span>
                <span className="seg" role="group" aria-label={`Status of ${p.name}`}>
                  {STATUSES.map((s) => <button key={s} aria-pressed={p.status === s} onClick={() => setStatus(p.id, s)}>{s}</button>)}
                </span>
              </div>
              {p.examples.length > 0 && (
                <ul className="grammar-examples">
                  {p.examples.map((e) => (
                    <li key={`${e.mediaId}:${e.startMs}`}>
                      <span lang={lang}>{e.text}</span>{" "}
                      <button className="link" title={e.title} onClick={() => navigate(`/player?mediaId=${encodeURIComponent(e.mediaId)}&startMs=${Math.max(e.startMs - 1000, 0)}`)}>Watch</button>
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
