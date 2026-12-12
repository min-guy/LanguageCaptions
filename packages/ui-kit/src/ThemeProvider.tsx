import type { HTMLAttributes, ReactNode } from "react";
import { cx } from "./cx.js";

export type Theme = "light" | "dark" | "auto";
export interface ThemeProviderProps extends HTMLAttributes<HTMLDivElement> {
  theme?: Theme;
  children?: ReactNode;
}

/** Scopes the CSS variables to a subtree (works inside page overlays: no globals touched). */
export function ThemeProvider({ theme = "auto", className, children, ...rest }: ThemeProviderProps) {
  return (
    <div {...rest} className={cx("lla-root", className)} data-lla-theme={theme}>
      {children}
    </div>
  );
}
