import type { KeyboardEvent, ReactNode } from "react";
import { Badge } from "./Badge.js";

export interface TabItem {
  id: string;
  label: ReactNode;
  badge?: ReactNode;
}
export interface TabsProps {
  tabs: readonly TabItem[];
  value: string;
  onChange(id: string): void;
  label?: string;
  /** DOM id prefix; panels should use `${idPrefix}-panel-${id}`. */
  idPrefix?: string;
}

export function Tabs({ tabs, value, onChange, label = "Tabs", idPrefix = "lla" }: TabsProps) {
  const onKey = (e: KeyboardEvent) => {
    const i = tabs.findIndex((t) => t.id === value);
    if (e.key === "ArrowRight") onChange(tabs[(i + 1) % tabs.length]!.id);
    else if (e.key === "ArrowLeft") onChange(tabs[(i - 1 + tabs.length) % tabs.length]!.id);
    else return;
    e.preventDefault();
  };
  return (
    <div className="lla-tabs" role="tablist" aria-label={label} onKeyDown={onKey}>
      {tabs.map((t) => (
        <button
          key={t.id}
          type="button"
          role="tab"
          id={`${idPrefix}-tab-${t.id}`}
          aria-selected={t.id === value}
          aria-controls={`${idPrefix}-panel-${t.id}`}
          tabIndex={t.id === value ? 0 : -1}
          className="lla-tab"
          onClick={() => onChange(t.id)}
        >
          {t.label}
          {t.badge !== undefined && t.badge !== null && <Badge>{t.badge}</Badge>}
        </button>
      ))}
    </div>
  );
}
