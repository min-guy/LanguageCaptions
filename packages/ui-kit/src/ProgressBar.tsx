export interface ProgressBarProps {
  /** 0..100 */
  value: number;
  label?: string;
}
export function ProgressBar({ value, label }: ProgressBarProps) {
  const v = Math.max(0, Math.min(100, value));
  return (
    <div className="lla-progress" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(v)} aria-label={label}>
      <span style={{ width: `${v}%` }} />
    </div>
  );
}
