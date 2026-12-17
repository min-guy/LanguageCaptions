import type { ReadingMode, ReadingStyle } from "./reading.js";
import type { ComponentType } from "react";
import type { Cue, Lang, LookupResult, MediaRef, SubtitleTrack, Token, WordState } from "@lla/shared-types";
import type { EngineClient, SessionSnapshot, SessionView } from "@lla/engine-client";
import type { PlayerControls } from "@lla/adapters-core";

/** The subset of EngineClient the panel uses (so hosts/tests can pass fakes). */
export type PanelEngine = Pick<EngineClient, "lookup" | "setWordState" | "createCard" | "explain" | "uploadTrack">;

export type PanelHost = "chrome" | "inpage" | "desktop";

export interface PanelSettings {
  /** Multiplier for transcript font size. */
  fontScale: number;
  /** Panel width in px. */
  width: number;
  /** Show translations at all (hotkey T). */
  translation: boolean;
  /** Active listening mode id (src/modes/<id>; hotkey H cycles). */
  mode: string;
  autoPause: boolean;
  /** 7C: repeat the current line (A-B loop over the line) */
  loop?: boolean;
  pauseOnHover: boolean;
  /** How upcoming lines are shown. */
  upcoming: "show" | "hide";
  /** Study layout (hotkey F): only current line + past context. */
  study: boolean;
  /** Readings (furigana / pinyin / romanization) in the panel: off, above unknown words, above all, instead of the text. */
  readings?: ReadingMode;
  /** The same for the on-video subtitles. */
  videoReadings?: ReadingMode;
  /** Japanese: furigana (native) or romaji (roman); other languages always use their romanization. */
  readingStyle?: ReadingStyle;
  /** On-video subtitles: text size (×), box width (% of the video), height above the bottom (%), background opacity (0–1). */
  subSize?: number;
  subWidth?: number;
  subPos?: number;
  subBg?: number;
  /** Chinese: which script's subtitles to show when a video has both (a separate choice in the language menu). */
  zhScript?: ZhScript;
}

export type ZhScript = "simplified" | "traditional";

/** How the host draws the on-video subtitles (from PanelSettings). */
export interface SubStyle { size: number; width: number; pos: number; bg: number }
export const DEFAULT_SUB_STYLE: SubStyle = { size: 1, width: 90, pos: 10, bg: 0.8 };

export const DEFAULT_SETTINGS: PanelSettings = {
  fontScale: 1, width: 380, translation: true, mode: "show", autoPause: false, pauseOnHover: false, upcoming: "show", study: false,
  readings: "unknown", videoReadings: "unknown", readingStyle: "native",
};

/** Props beyond A3.3's four. All optional. */
export interface PanelExtras {
  media?: MediaRef;
  helpLang?: Lang;
  theme?: "light" | "dark" | "auto";
  /** Override the locally computed comprehension (0-100). */
  comprehension?: number;
  initialSettings?: Partial<PanelSettings>;
  onSettingsChange?(s: PanelSettings): void;
  onThisIsTheVideo?(): void;
  onStartWhisper?(): void;
  onStartOcr?(): void;
  /** Called with a dropped/picked subtitle file. Default: read it and engine.uploadTrack(). */
  onSubtitleFile?(file: File): void;
  /** Key → action map (Settings → Hotkeys). Default DEFAULT_HOTKEYS (A9.4). */
  hotkeys?: Readonly<Record<string, import("./hotkeys.js").HotkeyAction>>;
  /** Where hotkeys are listened for. Default "panel" (focus inside the panel). */
  hotkeyScope?: "panel" | "document";
}

export interface SidePanelProps extends PanelExtras {
  session: SessionView;
  engine: EngineClient | PanelEngine;
  host: PanelHost;
  controls: PlayerControls;
  /** Called whenever the line being played (or its word states/translation) changes; null between lines. */
  onActiveLine?(line: ActiveLine | null): void;
  /** Language spoken in the video picked by the user (null/undefined = automatic). Shown as a picker when onSpokenLang is set. */
  spokenLang?: string | null;
  onSpokenLang?(lang: string | null): void;
  /** Receives a handle so the host can open the panel's word lookup (e.g. a word clicked in an on-video overlay). */
  onReady?(api: SidePanelApi): void;
}

/** The current line as plain data, for hosts that draw it elsewhere (on-video overlay). */
export interface ActiveLine {
  cueId: string;
  lang: string;
  text: string;
  translation?: string;
  tokens: { surface: string; start: number; end: number; isWord: boolean; state: string; reading?: string; ruby?: string;
    /** [start, end, text]: the ruby covers surface characters start..end (kana outside it stays plain) */
    rubyAt?: [number, number, string] }[];
  /** How the host should show token.ruby: above the word, or instead of it. Absent: no readings. */
  rubyMode?: "above" | "hover" | "replace";
  /** Size / width / position / background of the on-video subtitles. */
  style?: SubStyle;
}

export interface SidePanelApi {
  openLookup(cueId: string, tokenIndex: number): void;
  /** Change panel settings from the host (e.g. the readings switch in the player bar). */
  updateSettings(patch: Partial<PanelSettings>): void;
}

/** Listening mode (src/modes/<mode>/index.ts default export). Controls how a translation is presented. */
export interface ModeDefinition {
  id: string;
  label: string;
  order: number;
  /** CSS class applied to the translation text. */
  className?: string;
  /** Translation is replaced by a reveal button until clicked. */
  hidden?: boolean;
  /** Hovering/focusing the translation reveals it (blur). */
  revealOnHover?: boolean;
  /** 7C listening: the target text of the line being played is hidden until the line has ended. */
  listen?: boolean;
}

export interface PanelStats {
  words: number;
  known: number;
  unknownLemmas: number;
  /** 0-100 */
  comprehension: number;
}

/** Everything a tab needs. */
export interface PanelContext {
  session: SessionView;
  engine: EngineClient | PanelEngine;
  host: PanelHost;
  controls: PlayerControls;
  snapshot: SessionSnapshot;
  track: SubtitleTrack | null;
  cues: readonly Cue[];
  /** Cue containing the current time, -1 in gaps. */
  activeIndex: number;
  /** Last cue that has started (== activeIndex unless in a gap), -1 before the first. */
  anchorIndex: number;
  settings: PanelSettings;
  updateSettings(patch: Partial<PanelSettings>): void;
  mode: ModeDefinition;
  stats: PanelStats;
  helpLang: Lang;
  /** Language of the video's text (picked in the header, else the track's). */
  textLang: Lang;
  mined: ReadonlySet<string>;
  selected: { cueId: string; tokenIndex: number } | null;
  translationFor(cue: Cue): string | undefined;
  wordState(token: Token): WordState;
  openLookup(cue: Cue, tokenIndex: number): void;
  seekToCue(cue: Cue): void;
  replay(cue: Cue): void;
  mine(cue: Cue): void;
  explain(cue: Cue): void;
  /** Saved phrases of the text language (longest first); highlighted wherever they occur. */
  phrases?: readonly string[];
  /** Save the selected words of a line as one phrase (absent when the engine connection can't). */
  savePhrase?(cue: Cue, text: string): void;
}

export interface TabDefinition {
  id: string;
  label: string;
  order: number;
  badge?(ctx: PanelContext): string | number | undefined;
  component: ComponentType<{ ctx: PanelContext }>;
}

export type { LookupResult };
