/**
 * Auto-discovery helpers (working rule 6). Apps pass a Vite `import.meta.glob` result, e.g.
 *   collectModules(import.meta.glob("./modules/*\/index.ts", { eager: true }))
 */

export type GlobResult<T = unknown> = Record<string, T>;

export interface Discovered<T> {
  path: string;
  /** Directory/file name derived from the path, e.g. "./modules/clip/index.ts" -> "clip". */
  name: string;
  module: T;
}

/** Name of the feature folder (or file) a glob path belongs to. */
export function nameFromPath(path: string): string {
  const parts = path.split("/").filter((p) => p && p !== "." && p !== "..");
  const last = parts[parts.length - 1] ?? path;
  const base = last.replace(/\.[^.]+$/, "");
  if (base === "index" && parts.length > 1) return parts[parts.length - 2] ?? base;
  return base;
}

/** All glob entries, sorted by path (so `NN_` prefixes order them). */
export function collectModules<T>(globResult: GlobResult<T>): Array<Discovered<T>> {
  return Object.keys(globResult)
    .sort()
    .map((path) => ({ path, name: nameFromPath(path), module: globResult[path] as T }));
}

/** Collect entries and pick a named export (default `default`), sorted by `id` (fallback: path). */
export function collectExports<T extends { id?: string }>(
  globResult: GlobResult<Record<string, unknown>>,
  exportName = "default",
): T[] {
  return collectModules(globResult)
    .map((d) => ({ d, value: d.module[exportName] as T | undefined }))
    .filter((x): x is { d: Discovered<Record<string, unknown>>; value: T } => x.value != null)
    .sort((a, b) => (a.value.id ?? a.d.path).localeCompare(b.value.id ?? b.d.path))
    .map((x) => x.value);
}

/** Offscreen modules, sorted by id; throws on duplicate ids. */
export function collectOffscreenModules<T extends { id: string }>(
  globResult: GlobResult<Record<string, unknown>>,
  exportName = "default",
): T[] {
  const mods = collectExports<T>(globResult, exportName);
  const seen = new Set<string>();
  for (const m of mods) {
    if (seen.has(m.id)) throw new Error(`duplicate module id: ${m.id}`);
    seen.add(m.id);
  }
  return mods;
}
