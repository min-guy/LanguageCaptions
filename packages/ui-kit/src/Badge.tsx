/** Small status badge (neutral/accent/ok/warn/danger tones). */
import type { HTMLAttributes } from "react";
import { cx } from "./cx.js";

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: "neutral" | "accent" | "ok" | "warn" | "danger";
}
export function Badge({ tone = "neutral", className, ...rest }: BadgeProps) {
  return <span {...rest} className={cx("lla-badge", className)} data-tone={tone} />;
}
