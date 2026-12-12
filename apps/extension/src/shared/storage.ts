import { STORAGE_KEYS, type StoredEngineConfig } from "./protocol.js";

/** Minimal storage surface (chrome.storage.local compatible) so tests can pass a fake. */
export interface KeyValueArea {
  get(keys: string | string[]): Promise<Record<string, unknown>>;
  set(items: Record<string, unknown>): Promise<void>;
  remove(keys: string | string[]): Promise<void>;
}

export async function loadEngineConfig(area: KeyValueArea): Promise<StoredEngineConfig | null> {
  const r = await area.get(STORAGE_KEYS.engine);
  const v = r[STORAGE_KEYS.engine] as StoredEngineConfig | undefined;
  return v && typeof v.baseUrl === "string" ? v : null;
}

export async function saveEngineConfig(area: KeyValueArea, cfg: StoredEngineConfig): Promise<void> {
  await area.set({ [STORAGE_KEYS.engine]: cfg });
}

export async function clearEngineConfig(area: KeyValueArea): Promise<void> {
  await area.remove(STORAGE_KEYS.engine);
}
