/** Side panel package: the subtitle/study panel shared by the extension and the desktop player. */
import "@lla/ui-kit/styles.css";
import "@lla/ui-kit/fonts.css";
import "./styles.css";

export { SidePanel } from "./SidePanel.js";
export { CueText } from "./CueText.js";
export { DEFAULT_HOTKEYS, matchHotkey, isEditableTarget, type HotkeyAction } from "./hotkeys.js";
export { MODES, TABS } from "./registry.js";
export { FakeEngine, makeStressTrack, type FakeEngineOptions } from "./testing/fake-engine.js";
export { needsRuby, fmtTime, langLabel } from "./utils.js";
export { READING_CHOICES, readingFor, showsReading, kanaToRomaji, rubySpan, type ReadingMode, type ReadingStyle } from "./reading.js";
export {
  DEFAULT_SETTINGS, type ModeDefinition, type PanelContext, type PanelEngine, type PanelExtras, type PanelHost, type PanelSettings,
  type PanelStats, type SidePanelProps, type TabDefinition, type ActiveLine, type SidePanelApi, type SubStyle, DEFAULT_SUB_STYLE,
} from "./types.js";
export { ByoSubtitles, uploadFromFile } from "./dialogs/byo/index.js";
