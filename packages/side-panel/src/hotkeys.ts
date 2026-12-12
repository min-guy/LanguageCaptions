export type HotkeyAction =
  | "playPause" | "prev" | "next" | "replay" | "autoPause" | "explain" | "mine"
  | "word1" | "word2" | "word3" | "word4" | "toggleTranslation" | "cycleMode" | "offsetMinus" | "offsetPlus" | "study";

/** A9.4: Space play/pause · A/D prev/next · S replay · W auto-pause · E explain · Q mine · 1-4 word state · T translation · H mode · [ ] offset · F study. */
export const DEFAULT_HOTKEYS: Readonly<Record<string, HotkeyAction>> = {
  " ": "playPause", a: "prev", d: "next", s: "replay", w: "autoPause", e: "explain", q: "mine",
  "1": "word1", "2": "word2", "3": "word3", "4": "word4", t: "toggleTranslation", h: "cycleMode",
  "[": "offsetMinus", "]": "offsetPlus", f: "study",
};

export function isEditableTarget(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  if (!el || typeof el.tagName !== "string") return false;
  const tag = el.tagName;
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
  return el.isContentEditable === true || el.getAttribute?.("contenteditable") === "true";
}

/** Returns the action for a key event, or null (modifiers held, typing in an input, unknown key, key repeat of toggles is the caller's concern). */
export function matchHotkey(e: Pick<KeyboardEvent, "key" | "ctrlKey" | "metaKey" | "altKey" | "target">, map: Readonly<Record<string, HotkeyAction>> = DEFAULT_HOTKEYS): HotkeyAction | null {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (isEditableTarget(e.target)) return null;
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key === "Spacebar" ? " " : e.key;
  return map[k] ?? null;
}
