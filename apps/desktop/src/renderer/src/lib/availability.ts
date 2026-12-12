import type { HardwareProfile, ModelInfo, ModelKind } from "@lla/shared-types";

export type BadgeTone = "recommended" | "ok" | "warn" | "off";
export interface ModelBadge {
  label: string;
  tone: BadgeTone;
  /** Unavailable models cannot be selected (A4.4). */
  disabled: boolean;
  /** Hover text; always set for unavailable models. */
  tooltip?: string;
}

export function unavailableReason(m: ModelInfo, hw: HardwareProfile): string {
  if (m.availability.reason) return m.availability.reason;
  const vram = hw.gpu?.vramTotalGb ?? 0;
  return `Needs ${m.entry.requires.weightsGb} GB; this device has ${vram} GB VRAM + ${hw.ramBudgetGb} GB usable RAM`;
}

/** Badge and enabled/disabled state of a model row per PRODUCTION_PLAN A4.4. */
export function modelBadge(m: ModelInfo, hw: HardwareProfile): ModelBadge {
  const a = m.availability;
  switch (a.status) {
    case "recommended": return { label: "Recommended", tone: "recommended", disabled: false, ...(a.reason ? { tooltip: a.reason } : {}) };
    case "full_gpu": return { label: "Runs fully on GPU", tone: "ok", disabled: false };
    case "slower": {
      const tps = a.estimatedTps ?? m.entry.speedHint?.offloadTps;
      const unit = m.entry.kind === "asr" ? "x realtime" : "tok/s";
      return { label: tps !== undefined ? `Runs slower ~${tps} ${unit}` : "Runs slower", tone: "warn", disabled: false, ...(a.reason ? { tooltip: a.reason } : {}) };
    }
    default: return { label: "Not available", tone: "off", disabled: true, tooltip: unavailableReason(m, hw) };
  }
}

export const MODEL_KINDS: ModelKind[] = ["asr", "mt", "llm", "ocr"];
export const KIND_LABEL: Record<string, string> = { asr: "Speech recognition", mt: "Translation", llm: "Language model", ocr: "Text recognition (OCR)", asset: "Assets" };
