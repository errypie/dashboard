"use client";

import "./styles/evangelion-meter.css";
import type { CSSProperties, ReactNode } from "react";

export type EvaGaugeTone = "mint" | "amber" | "red" | "grey";
export type EvaGaugeSize = "sm" | "md" | "lg";

export interface EvaGaugeValueDetails {
  min: number;
  max: number;
  percent: number;
}

export interface EvaProgressProps {
  value?: number | null;
  min?: number;
  max?: number;
  label?: ReactNode;
  showValue?: boolean;
  formatValue?: (value: number, details: EvaGaugeValueDetails) => ReactNode;
  tone?: EvaGaugeTone;
  size?: EvaGaugeSize;
  indeterminate?: boolean;
  box?: boolean;
  className?: string;
  style?: CSSProperties;
  "aria-label"?: string;
}

export const cx = (...parts: (string | false | null | undefined)[]) =>
  parts.filter(Boolean).join(" ");

export function gaugeValueLabel(
  formatValue: EvaProgressProps["formatValue"],
): ((value: number | null, d: { formatted: string; percent: number | null; min: number; max: number }) => string) | undefined {
  if (!formatValue) return undefined;
  return (value, d) => {
    if (value === null) return d.formatted;
    const out = formatValue(value, { min: d.min, max: d.max, percent: d.percent ?? 0 });
    return typeof out === "string" || typeof out === "number" ? String(out) : d.formatted;
  };
}

export function EvaProgress({
  value = null,
  min = 0,
  max = 100,
  label,
  showValue = false,
  formatValue,
  tone = "mint",
  size = "md",
  indeterminate = false,
  box = false,
  className,
  style,
  "aria-label": ariaLabel,
}: EvaProgressProps) {
  const v = indeterminate ? null : value;
  const span = max - min || 1;
  const pct = v === null ? 0 : Math.min(100, Math.max(0, ((v - min) / span) * 100));
  const hasLabel = label !== undefined && label !== null && label !== false;
  const head = hasLabel || showValue;
  const displayValue =
    v === null
      ? null
      : formatValue
        ? formatValue(v, { min, max, percent: pct })
        : `${Math.round(pct)}%`;

  return (
    <div
      role="progressbar"
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={v ?? undefined}
      aria-label={hasLabel ? undefined : (ariaLabel ?? "Progress")}
      className={cx("eu-progress eu-mtr", box && "eu-life-box eu-mtr-box", className)}
      style={style}
      data-tone={tone}
      data-indeterminate={v === null ? "" : undefined}
    >
      {head ? (
        <div className="eu-prog-head">
          {hasLabel ? <span className="eu-field-label">{label}</span> : null}
          {showValue ? <span className="eu-ctrl-val eu-mtr-val">{displayValue}</span> : null}
        </div>
      ) : null}
      <div className="eu-prog-track" data-size={size}>
        <div
          className="eu-prog-fill eu-mtr-fill"
          style={v === null ? undefined : { width: `${pct.toFixed(2)}%` }}
        />
      </div>
    </div>
  );
}
