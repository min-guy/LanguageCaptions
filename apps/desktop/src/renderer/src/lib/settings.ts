import type { Lang, Settings } from "@lla/shared-types";
import { useCallback, useEffect, useState } from "react";
import { useEngine } from "./engine";

export type UserPrefs = Record<string, unknown> & {
  helpLangOverrides?: Partial<Record<Lang, Lang>>;
  hotkeys?: Record<string, string>;
  panel?: Record<string, unknown>;
  general?: { theme?: "light" | "dark" | "auto"; uiLang?: string; autoResume?: boolean };
  implicitKnownSightings?: number;
  /** Downloads: read sign-in cookies from this browser for sites that need an account (off by default). */
  downloads?: { cookiesFrom?: "" | "brave" | "chrome" | "chromium" | "edge" | "firefox" | "opera" | "vivaldi" };
  library?: { watchFolders?: string[] };
  /** Subtitle translation: "local" model or "gemini" (own API key, kept by the engine, never in settings). */
  translation?: { provider?: "local" | "gemini"; geminiModel?: string };
};

/** Load settings once and patch them (top-level fields or `user.<key>` merges). */
export function useSettings() {
  const { client } = useEngine();
  const [settings, setSettings] = useState<Settings>();
  const [error, setError] = useState<string>();
  useEffect(() => {
    if (!client) return;
    let live = true;
    client.getSettings().then((s) => live && setSettings(s), (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [client]);
  const save = useCallback(async (patch: Partial<Settings>, user?: Partial<UserPrefs>) => {
    if (!client || !settings) return;
    const next: Settings = { ...settings, ...patch, user: { ...(settings.user ?? {}), ...(user ?? {}) } };
    setSettings(next);
    try { setSettings(await client.putSettings(next)); } catch (e) { setError((e as Error).message); }
  }, [client, settings]);
  return { settings, user: (settings?.user ?? {}) as UserPrefs, save, error };
}

/** Help language for a target language: per-target override, else the global help language. */
export function helpLangFor(settings: Settings | undefined, target: string | undefined): Lang {
  const user = (settings?.user ?? {}) as UserPrefs;
  return ((target && user.helpLangOverrides?.[target as Lang]) || settings?.helpLang || "en") as Lang;
}
