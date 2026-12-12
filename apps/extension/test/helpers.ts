import type { KeyValueArea } from "../src/shared/storage.js";

export function memoryArea(init: Record<string, unknown> = {}): KeyValueArea & { data: Record<string, unknown> } {
  const data = { ...init };
  return {
    data,
    async get(k) { const keys = Array.isArray(k) ? k : [k]; return Object.fromEntries(keys.filter((x) => x in data).map((x) => [x, data[x]])); },
    async set(i) { Object.assign(data, i); },
    async remove(k) { for (const x of Array.isArray(k) ? k : [k]) delete data[x]; },
  };
}

export const until = async (fn: () => boolean, ms = 4000) => {
  const t = Date.now();
  while (!fn()) { if (Date.now() - t > ms) throw new Error("timeout waiting for condition"); await new Promise((r) => setTimeout(r, 10)); }
};
