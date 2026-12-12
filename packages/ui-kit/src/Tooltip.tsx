/** Hover/focus tooltip. */
import { cloneElement, useId, useState, type ReactElement } from "react";

export interface TooltipProps {
  text: string;
  children: ReactElement<Record<string, unknown>>;
}

export function Tooltip({ text, children }: TooltipProps) {
  const [show, setShow] = useState(false);
  const id = useId();
  return (
    <span className="lla-tooltip-wrap" onMouseEnter={() => setShow(true)} onMouseLeave={() => setShow(false)} onFocus={() => setShow(true)} onBlur={() => setShow(false)}>
      {cloneElement(children, { "aria-describedby": show ? id : undefined })}
      {show && <span role="tooltip" id={id} className="lla-tooltip">{text}</span>}
    </span>
  );
}
