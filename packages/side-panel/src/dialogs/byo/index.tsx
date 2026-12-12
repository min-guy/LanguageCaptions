import type { EngineClient } from "@lla/engine-client";
import type { SubtitleFormat, UploadTrackRequest } from "@lla/shared-types";
import { useState } from "react";

const FORMATS: Record<string, SubtitleFormat> = { srt: "srt", vtt: "vtt", ass: "ass", ssa: "ssa", ttml: "ttml", xml: "ttml", dfxp: "ttml", lrc: "lrc", sbv: "sbv", json: "other" };
const LANG_HINT = /[._-](ja|ko|zh|vi|de|ru|en)(?:[._-][a-z]{2,4})?\.[a-z0-9]+$/i;

export function uploadFromFile(name: string, body: string, lang?: string): UploadTrackRequest {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  const hint = lang ?? LANG_HINT.exec(name)?.[1]?.toLowerCase();
  return { format: FORMATS[ext] ?? "other", body, kind: "user_file", label: name, ...(hint ? { lang: hint as UploadTrackRequest["lang"] } : {}) } as UploadTrackRequest;
}

type Engine = Pick<EngineClient, "uploadTrack" | "request">;

/** 6E: bring your own subtitle file (drop or pick), then auto-sync it to the audio; manual offset stays in the panel. */
export function ByoSubtitles({ engine, sessionId, method = "captured_audio", onOffset }: {
  engine: Engine; sessionId: string; method?: "captured_audio" | "whisper"; onOffset?(ms: number): void;
}) {
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [trackId, setTrackId] = useState<string>();
  const load = async (file: File) => {
    setBusy(true); setMsg("");
    try {
      const r = await engine.uploadTrack(sessionId, uploadFromFile(file.name, await file.text()));
      setTrackId(r.trackId);
      setMsg(`Loaded ${file.name}`);
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  };
  const sync = async () => {
    if (!trackId) return;
    setBusy(true);
    try {
      const r = await engine.request<{ offsetMs?: number; confidence?: number }>("POST", `/sessions/${encodeURIComponent(sessionId)}/autosync`, { body: { trackId, method } });
      if ((r.confidence ?? 0) >= 0.2 && r.offsetMs !== undefined) { onOffset?.(r.offsetMs); setMsg(`Synced: ${r.offsetMs > 0 ? "+" : ""}${(r.offsetMs / 1000).toFixed(2)} s`); }
      else setMsg("Could not find a confident match; adjust with [ and ].");
    } catch (e) { setMsg((e as Error).message); } finally { setBusy(false); }
  };
  return (
    <div className="lla-byo" role="group" aria-label="Your subtitles"
      onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) void load(f); }}>
      <label className="lla-byo-pick">
        <input type="file" accept=".srt,.vtt,.ass,.ssa,.ttml,.xml,.dfxp,.lrc,.sbv,.json" hidden aria-label="Subtitle file"
          onChange={(e) => { const f = e.target.files?.[0]; if (f) void load(f); e.target.value = ""; }} />
        <span>Load subtitles…</span>
      </label>
      {trackId && <button disabled={busy} onClick={() => void sync()}>Auto-sync</button>}
      {msg && <span className="lla-dim" aria-live="polite">{msg}</span>}
    </div>
  );
}
