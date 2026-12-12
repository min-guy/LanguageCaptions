import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";

export interface PopoverProps {
  open: boolean;
  onClose(): void;
  children?: ReactNode;
  label?: string;
  style?: CSSProperties;
}

/** Absolutely positioned card (position it with `style`). Closes on Escape and outside pointerdown. */
export function Popover({ open, onClose, children, label = "Popover", style }: PopoverProps) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: Event) => {
      const el = ref.current;
      if (el && !e.composedPath().includes(el) && !(e.target as Element | null)?.closest?.("[data-lla-popover-trigger]")) onClose();
    };
    document.addEventListener("pointerdown", down, true);
    return () => document.removeEventListener("pointerdown", down, true);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div ref={ref} className="lla-popover" role="dialog" aria-label={label} style={style} onKeyDown={(e) => { if (e.key === "Escape") { e.stopPropagation(); onClose(); } }}>
      {children}
    </div>
  );
}
