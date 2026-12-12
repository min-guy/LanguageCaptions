import type { EngineClient } from "@lla/engine-client";
import type { Job, ModelInfo } from "@lla/shared-types";
import { MODEL_KINDS } from "./availability.js";

/** One model per kind: the recommended one, else the best-quality selectable one. */
export function recommendedModels(models: ModelInfo[]): ModelInfo[] {
  const out: ModelInfo[] = [];
  for (const kind of MODEL_KINDS) {
    const ofKind = models.filter((m) => m.entry.kind === kind && m.availability.status !== "unavailable");
    const pick = ofKind.find((m) => m.availability.recommended || m.availability.status === "recommended")
      ?? [...ofKind].sort((a, b) => b.entry.quality - a.entry.quality)[0];
    if (pick) out.push(pick);
  }
  return out;
}

/** Start downloads for the models that are not installed yet; returns the job ids. */
export async function startModelDownloads(client: Pick<EngineClient, "downloadModel">, models: ModelInfo[]): Promise<string[]> {
  const ids: string[] = [];
  for (const m of models) if (!m.installed) ids.push((await client.downloadModel(m.entry.id)).jobId);
  return ids;
}

/** Select every given (installed) model for its kind. */
export async function applySelections(client: Pick<EngineClient, "selectModel">, models: ModelInfo[]): Promise<void> {
  for (const m of models) {
    const role = m.entry.kind === "asset" ? undefined : m.entry.kind;
    await client.selectModel(m.entry.id, role ? { role } : {});
  }
}

export interface JobsSummary { total: number; done: number; failed: number; progress: number; finished: boolean }
export function summarizeJobs(ids: string[], jobs: Record<string, Job>): JobsSummary {
  const list = ids.map((id) => jobs[id]);
  const done = list.filter((j) => j?.status === "done").length;
  const failed = list.filter((j) => j?.status === "failed" || j?.status === "cancelled").length;
  const progress = ids.length ? list.reduce((a, j) => a + (j?.progress ?? 0), 0) / ids.length : 1;
  return { total: ids.length, done, failed, progress, finished: done + failed === ids.length };
}
