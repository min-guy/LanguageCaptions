/** Accessible on/off switch (checkbox with role=switch). */
import type { ReactNode } from "react";

export interface SwitchProps {
  checked: boolean;
  onChange(v: boolean): void;
  children?: ReactNode;
}
export function Switch({ checked, onChange, children }: SwitchProps) {
  return (
    <label className="lla-switch">
      <input type="checkbox" role="switch" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      {children}
    </label>
  );
}
