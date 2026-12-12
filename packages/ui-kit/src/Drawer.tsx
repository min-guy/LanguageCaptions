import type { ReactNode } from "react";
import { Button } from "./Button.js";

export interface DrawerProps {
  open: boolean;
  title: ReactNode;
  onClose(): void;
  children?: ReactNode;
  /** aria-label for the dialog region. */
  label?: string;
}

/** Bottom sheet anchored to the nearest positioned ancestor (the panel root). */
export function Drawer({ open, title, onClose, children, label = "Details" }: DrawerProps) {
  if (!open) return null;
  return (
    <section className="lla-drawer" role="region" aria-label={label} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      <div className="lla-drawer-head">
        <div className="lla-grow">{title}</div>
        <Button variant="ghost" size="sm" aria-label="Close" onClick={onClose}>✕</Button>
      </div>
      <div className="lla-drawer-body">{children}</div>
    </section>
  );
}
