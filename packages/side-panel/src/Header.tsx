/** Panel header: media title, comprehension, source/display popover (track pickers, "This is the video", Whisper/OCR starts). */
import { useRef, useState } from "react";
import type { Lang, SubtitleTrack } from "@lla/shared-types";
import { Button, Field, Popover, ProgressBar, Switch } from "@lla/ui-kit";
import type { PanelSettings, PanelStats } from "./types.js";
import { langLabel } from "./utils.js";
import type { ReadingMode, ReadingStyle } from "./reading.js";

const READING_LANGS = new Set(["ja", "zh", "ko", "ru"]);
const READING_OPTS: [ReadingMode, string][] = [
  ["unknown", "above words I don't know"], ["hover", "when I point at a word"], ["all", "above every word"], ["replace", "instead of the text"], ["off", "off"],
];

export interface HeaderProps {
  title: string;
  targetLang: Lang | "und";
  /** Language spoken in the video as chosen by the user (null = automatic: from the subtitles / detection). */
  spokenLang?: string | null | undefined;
  /** Language of the subtitle text (decides which reading options make sense). */
  textLang: string;
  onSpokenLang?: ((lang: string | null) => void) | undefined;
  helpLang: Lang;
  stats: PanelStats;
  comprehension: number;
  tracks: readonly SubtitleTrack[];
  targetId: string | null;
  translationId: string | null;
  settings: PanelSettings;
  onTarget(id: string): void;
  onTranslation(id: string | null): void;
  onSettings(p: Partial<PanelSettings>): void;
  onThisIsTheVideo?: (() => void) | undefined;
  onStartWhisper?: (() => void) | undefined;
  onStartOcr?: (() => void) | undefined;
  onFile(file: File): void;
}

const SPOKEN = ["ja", "ko", "zh", "vi", "de", "ru", "en"];
/** Menu value for Traditional Chinese (the media itself stays "zh"). */
const ZH_HANT = "zh#traditional";

export function Header(p: HeaderProps) {
  const [open, setOpen] = useState(false);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const label = (t: SubtitleTrack) => `${t.label ?? t.id} (${langLabel(t.lang, p.helpLang)}, ${t.kind})`;
  return (
    <header className="lla-header">
      <div className="lla-header-row">
        <span className="lla-title" title={p.title}>{p.title}</span>
        <Button variant="ghost" size="sm" aria-label="Source and display settings" aria-expanded={open} data-lla-popover-trigger="" onClick={() => setOpen((o) => !o)}>⚙</Button>
      </div>
      <div className="lla-header-meta">
        <span className="lla-pair" data-testid="lang-pair">
          {p.onSpokenLang ? (
            <select className="lla-spoken" aria-label="Language spoken in the video" title="Language spoken in the video (used for live subtitles, OCR and lookups)"
              value={p.spokenLang === "zh" && p.settings.zhScript === "traditional" ? ZH_HANT : p.spokenLang ?? ""}
              onChange={(e) => {
                const v = e.target.value;
                // Simplified and Traditional Chinese are the same spoken language ("zh", used for Whisper and
                // lookups); the script only decides which subtitles are shown.
                if (v === "zh" || v === ZH_HANT) p.onSettings({ zhScript: v === ZH_HANT ? "traditional" : "simplified" });
                p.onSpokenLang?.(v === ZH_HANT ? "zh" : v || null);
              }}>
              <option value="">{p.targetLang !== "und" ? `${langLabel(p.targetLang, p.helpLang)} · auto` : "Detect language"}</option>
              {SPOKEN.flatMap((l) => l === "zh"
                ? [<option key="zh" value="zh">{langLabel("zh", p.helpLang)}, Simplified</option>,
                   <option key={ZH_HANT} value={ZH_HANT}>{langLabel("zh", p.helpLang)}, Traditional</option>]
                : [<option key={l} value={l}>{langLabel(l, p.helpLang)}</option>])}
            </select>
          ) : langLabel(p.targetLang, p.helpLang)}
          {" → "}{langLabel(p.helpLang, p.helpLang)}
        </span>
        <div className="lla-comp-bar" title="Words you already know in this video"><ProgressBar value={p.comprehension} label="Comprehension" /></div>
        <span className="lla-comp" data-testid="comprehension">{Math.round(p.comprehension)}% known</span>
      </div>
      <Popover open={open} onClose={() => setOpen(false)} label="Source picker" style={{ right: 8, top: 40, width: "min(340px, calc(100% - 16px))" }}>
        <div className="lla-settings">
          <Field label="Target subtitles">
            <select aria-label="Target track" value={p.targetId ?? ""} onChange={(e) => p.onTarget(e.target.value)}>
              {p.targetId === null && p.tracks.length > 0 && <option value="" disabled>None in this language</option>}
              {p.tracks.map((t) => <option key={t.id} value={t.id}>{label(t)}</option>)}
            </select>
          </Field>
          <Field label="Translation">
            <select aria-label="Translation track" value={p.translationId ?? ""} onChange={(e) => p.onTranslation(e.target.value || null)}>
              <option value="">Embedded translations</option>
              {p.tracks.filter((t) => t.id !== p.targetId).map((t) => <option key={t.id} value={t.id}>{label(t)}</option>)}
            </select>
          </Field>
          <div className="lla-btn-row">
            <Button size="sm" disabled={!p.onThisIsTheVideo} onClick={p.onThisIsTheVideo}>This is the video</Button>
            <Button size="sm" disabled={!p.onStartWhisper} onClick={p.onStartWhisper}>Start Whisper</Button>
            <Button size="sm" disabled={!p.onStartOcr} onClick={p.onStartOcr}>Start OCR</Button>
          </div>
          <div
            className="lla-drop"
            data-drag={drag ? "true" : undefined}
            data-testid="drop-zone"
            onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); const f = e.dataTransfer?.files?.[0]; if (f) p.onFile(f); }}
            onClick={() => input.current?.click()}
          >
            Drop a subtitle file here or click to choose
            <input ref={input} type="file" hidden aria-label="Subtitle file" accept=".srt,.vtt,.ass,.ssa,.ttml,.xml,.json3,.srv3,.lrc,.sbv" onChange={(e) => { const f = e.target.files?.[0]; if (f) p.onFile(f); e.target.value = ""; }} />
          </div>
          <Field label={`Panel text size ${Math.round(p.settings.fontScale * 100)}%`}>
            <input type="range" aria-label="Font size" min={0.8} max={1.8} step={0.1} value={p.settings.fontScale} onChange={(e) => p.onSettings({ fontScale: Number(e.target.value) })} />
          </Field>
          <Field label={`Panel width ${p.settings.width}px`}>
            <input type="range" aria-label="Panel width" min={300} max={640} step={10} value={p.settings.width} onChange={(e) => p.onSettings({ width: Number(e.target.value) })} />
          </Field>
          {READING_LANGS.has(p.textLang) && <>
            <Field label={p.textLang === "ja" ? "Readings (furigana / romaji)" : p.textLang === "zh" ? "Pinyin" : "Romanization"}>
              <select aria-label="Readings in the panel" value={p.settings.readings ?? "unknown"} onChange={(e) => p.onSettings({ readings: e.target.value as ReadingMode })}>
                {READING_OPTS.map(([v, l]) => <option key={v} value={v}>Panel: {l}</option>)}
              </select>
              <select aria-label="Readings on the video" value={p.settings.videoReadings ?? "unknown"} onChange={(e) => p.onSettings({ videoReadings: e.target.value as ReadingMode })}>
                {READING_OPTS.map(([v, l]) => <option key={v} value={v}>On video: {l}</option>)}
              </select>
              {p.textLang === "ja" && (
                <select aria-label="Japanese reading style" value={p.settings.readingStyle ?? "native"} onChange={(e) => p.onSettings({ readingStyle: e.target.value as ReadingStyle })}>
                  <option value="native">Furigana (かな)</option>
                  <option value="roman">Romaji (abc)</option>
                </select>
              )}
            </Field>
          </>}
          <details className="lla-subs-style" data-testid="subs-style">
            <summary>On-video subtitles</summary>
            <Field label={`Text size ${Math.round((p.settings.subSize ?? 1) * 100)}%`}>
              <input type="range" aria-label="On-video text size" min={0.6} max={2.2} step={0.05} value={p.settings.subSize ?? 1} onChange={(e) => p.onSettings({ subSize: Number(e.target.value) })} />
            </Field>
            <Field label={`Box width ${p.settings.subWidth ?? 90}% of the video`}>
              <input type="range" aria-label="On-video box width" min={40} max={100} step={5} value={p.settings.subWidth ?? 90} onChange={(e) => p.onSettings({ subWidth: Number(e.target.value) })} />
            </Field>
            <Field label={`Height ${p.settings.subPos ?? 10}% from the bottom`}>
              <input type="range" aria-label="On-video height" min={0} max={80} step={1} value={p.settings.subPos ?? 10} onChange={(e) => p.onSettings({ subPos: Number(e.target.value) })} />
            </Field>
            <Field label={`Background ${Math.round((p.settings.subBg ?? 0.8) * 100)}%`}>
              <input type="range" aria-label="On-video background" min={0} max={1} step={0.05} value={p.settings.subBg ?? 0.8} onChange={(e) => p.onSettings({ subBg: Number(e.target.value) })} />
            </Field>
            <Button variant="ghost" size="sm" onClick={() => p.onSettings({ subSize: 1, subWidth: 90, subPos: 10, subBg: 0.8 })}>Reset</Button>
          </details>
          <Switch checked={p.settings.pauseOnHover} onChange={(v) => p.onSettings({ pauseOnHover: v })}>Pause while hovering the panel</Switch>
          <Switch checked={p.settings.upcoming === "hide"} onChange={(v) => p.onSettings({ upcoming: v ? "hide" : "show" })}>Hide upcoming lines</Switch>
        </div>
      </Popover>
    </header>
  );
}
