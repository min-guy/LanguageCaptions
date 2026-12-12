import type { ButtonHTMLAttributes } from "react";
import { cx } from "./cx.js";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "default" | "primary" | "ghost";
  size?: "md" | "sm";
  /** Toggle state; renders aria-pressed. */
  pressed?: boolean;
}

export function Button({ variant = "default", size = "md", pressed, className, type = "button", ...rest }: ButtonProps) {
  return (
    <button
      {...rest}
      type={type}
      className={cx("lla-btn", className)}
      data-variant={variant}
      data-size={size}
      {...(pressed !== undefined ? { "aria-pressed": pressed, "data-pressed": String(pressed) } : {})}
    />
  );
}
