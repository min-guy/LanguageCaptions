import type { HardwareProfile, ModelInfo } from "@lla/shared-types";
import { KIND_LABEL, MODEL_KINDS, modelBadge } from "../lib/availability";

export interface ModelListProps {
  models: ModelInfo[];
  hardware: HardwareProfile;
  onSelect(m: ModelInfo): void;
  onDownload(m: ModelInfo): void;
  busy?: Set<string>;
}

/** Models per kind with A4.4 availability badges; unavailable rows are greyed out with the reason as tooltip. */
export function ModelList({ models, hardware, onSelect, onDownload, busy }: ModelListProps) {
  return (
    <div>
      {MODEL_KINDS.map((kind) => {
        const rows = models.filter((m) => m.entry.kind === kind);
        if (!rows.length) return null;
        return (
          <section key={kind} aria-label={KIND_LABEL[kind]}>
            <h3>{KIND_LABEL[kind]}</h3>
            <ul className="models">
              {rows.map((m) => {
                const b = modelBadge(m, hardware);
                const working = busy?.has(m.entry.id) ?? false;
                return (
                  <li key={m.entry.id} data-testid={`model-${m.entry.id}`} className={`model ${b.disabled ? "off" : ""}`} title={b.tooltip} aria-disabled={b.disabled}>
                    <span className="name">{m.entry.label ?? m.entry.id}</span>
                    <span className={`badge ${b.tone}`} title={b.tooltip}>{b.label}</span>
                    <span className="size">{m.entry.file ? `${m.entry.file.sizeGb} GB` : ""}</span>
                    {m.selected ? <span className="badge ok">Selected</span>
                      : m.installed ? <button disabled={b.disabled || working} title={b.tooltip} onClick={() => onSelect(m)}>Select</button>
                      : <button disabled={b.disabled || working} title={b.tooltip} onClick={() => onDownload(m)}>{working ? "Downloading..." : "Download"}</button>}
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
