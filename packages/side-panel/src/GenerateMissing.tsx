/** "Make <language> subtitles": a language the video has no subtitles in, written by the engine from ones it has.
 *  The user picks the main source track and an optional second one shown to the translator beside each line;
 *  both start at the engine's own suggestion. Chinese in the missing script can instead be converted. */
import { useEffect, useMemo, useRef, useState } from "react";
import type { SubtitleTrack } from "@lla/shared-types";
import { Button, ProgressBar } from "@lla/ui-kit";
import { langLabel, zhScriptOf } from "./utils.js";

type Requester = <T>(m: string, p: string, o?: { body?: unknown }) => Promise<T>;
interface JobLite { id: string; status: string; progress?: number; message?: string | null; error?: string | null }

// Same preference as the engine (app/subtitles/generate.py): English first, then these.
const SOURCE_ORDER = ["en", "ja", "zh", "ko", "de", "ru", "vi"];
const KIND_ORDER: Record<string, number> = { human: 0, user_file: 1, auto: 2 };
/** Main-source value meaning "convert the other Chinese script" instead of translating. */
export const CONVERT = "__convert__";
const NONE = "";

/** Tracks usable as sources for `lang`, best first (the engine's default order). */
export function sourceTracks(tracks: readonly SubtitleTrack[], lang: string): SubtitleTrack[] {
  const rank = (t: SubtitleTrack) => { const i = SOURCE_ORDER.indexOf(t.lang); return i < 0 ? SOURCE_ORDER.length : i; };
  return tracks
    .filter((t) => t.kind !== "mt" && t.cues?.length && t.lang !== "und" && t.lang !== lang)
    .sort((a, b) => rank(a) - rank(b) || (KIND_ORDER[a.kind] ?? 3) - (KIND_ORDER[b.kind] ?? 3) || (b.cues?.length ?? 0) - (a.cues?.length ?? 0));
}

export function GenerateMissing({ request, mediaId, lang, script, tracks, helpLang }: {
  request: Requester; mediaId: string; lang: string; script?: "simplified" | "traditional" | undefined;
  tracks: readonly SubtitleTrack[]; helpLang: string;
}) {
  const [job, setJob] = useState<JobLite | null>(null);
  const [error, setError] = useState<string>();
  const timer = useRef<ReturnType<typeof setInterval>>(undefined);
  useEffect(() => () => clearInterval(timer.current), []);

  const canConvert = lang === "zh" && !!script && tracks.some((t) => t.lang === "zh" && t.kind !== "mt" && t.cues?.length && zhScriptOf(t) !== script);
  const options = useMemo(() => sourceTracks(tracks, lang), [tracks, lang]);
  const defaults = useMemo(() => {
    const first = options[0];
    const second = options.find((t) => first && t.lang !== first.lang);
    return { main: canConvert ? CONVERT : first?.id ?? NONE, second: second?.id ?? NONE };
  }, [options, canConvert]);
  const [main, setMain] = useState(defaults.main);
  const [second, setSecond] = useState(defaults.second);
  // a new language or script starts over; new tracks only refresh the suggestion (a running job keeps its progress)
  useEffect(() => { clearInterval(timer.current); setJob(null); setError(undefined); }, [lang, script, mediaId]);
  useEffect(() => { setMain(defaults.main); setSecond(defaults.second); }, [defaults.main, defaults.second]);

  if (!canConvert && options.length === 0) return null;
  const what = `${script ? `${script === "traditional" ? "Traditional" : "Simplified"} ` : ""}${langLabel(lang, helpLang)}`;
  const convert = main === CONVERT;
  const trackName = (t: SubtitleTrack) => `${langLabel(t.lang, helpLang)}${t.label ? ` · ${t.label}` : ""}`;
  const mainTrack = options.find((t) => t.id === main);
  const secondTrack = !convert ? options.find((t) => t.id === second && t.id !== main) : undefined;

  const start = async () => {
    setError(undefined);
    try {
      const sources = convert ? undefined : [main, ...(secondTrack ? [secondTrack.id] : [])];
      const r = await request<{ jobId: string }>("POST", `/media/${encodeURIComponent(mediaId)}/subtitles/generate`,
        { body: { lang, ...(script ? { script } : {}), ...(sources ? { sources } : {}) } });
      setJob({ id: r.jobId, status: "queued" });
      clearInterval(timer.current);
      timer.current = setInterval(() => {
        void request<{ jobs: JobLite[] }>("GET", "/jobs?limit=100").then((l) => {
          const j = l.jobs.find((x) => x.id === r.jobId);
          if (!j) return;
          setJob(j);
          if (["done", "failed", "cancelled"].includes(j.status)) {
            clearInterval(timer.current);
            if (j.status !== "done") setError(j.error ?? `Making the subtitles ${j.status === "cancelled" ? "was cancelled" : "failed"}.`);
          }
        }).catch(() => undefined);
      }, 2000);
    } catch (e) { setError((e as Error).message); }
  };

  const running = job && !["done", "failed", "cancelled"].includes(job.status);
  if (running) {
    return (
      <div className="lla-generate" data-testid="generate-missing">
        <ProgressBar value={Math.round((job.progress ?? 0) * 100)} label={`Making ${what} subtitles`} />
        <span className="lla-dim lla-small">{job.message || `Making ${what} subtitles…`}</span>
      </div>
    );
  }
  if (job?.status === "done") {
    return <div className="lla-generate" data-testid="generate-missing"><span className="lla-dim">{what} subtitles made; they appear in a moment.</span></div>;
  }
  return (
    <div className="lla-generate" data-testid="generate-missing">
      <label className="lla-small">
        Make {what} from{" "}
        <select aria-label="Main source subtitles" value={main} onChange={(e) => setMain(e.target.value)}>
          {canConvert && <option value={CONVERT}>the other Chinese script (convert)</option>}
          {options.map((t) => <option key={t.id} value={t.id}>{trackName(t)}</option>)}
        </select>
      </label>
      {!convert && (
        <label className="lla-small" title="Shown to the translator beside each line, so the meaning is checked against two versions of the dialogue">
          checked against{" "}
          <select aria-label="Second source subtitles" value={secondTrack?.id ?? NONE} onChange={(e) => setSecond(e.target.value)}>
            <option value={NONE}>nothing (main only)</option>
            {options.filter((t) => t.id !== main).map((t) => <option key={t.id} value={t.id}>{trackName(t)}</option>)}
          </select>
        </label>
      )}
      <Button size="sm" disabled={!convert && !mainTrack} onClick={() => void start()}
        title={convert ? "Converted character by character from the other script" : "Machine translation: good for reading practice, may differ from what is said"}>
        {convert ? `Make ${what} subtitles (convert)` : `Make ${what} subtitles`}
      </Button>
      {error && <p className="lla-error" role="alert">{error}</p>}
    </div>
  );
}
