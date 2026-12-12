/** Labelled form field wrapper. */
import type { ReactNode } from "react";

export interface FieldProps {
  label: string;
  children: ReactNode;
}
export function Field({ label, children }: FieldProps) {
  return (
    <label className="lla-field">
      <span>{label}</span>
      {children}
    </label>
  );
}
