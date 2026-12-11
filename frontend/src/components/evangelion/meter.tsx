"use client";

import type { CSSProperties, ReactNode } from "react";
import {
  cx,
  type EvaGaugeSize,
  type EvaGaugeTone,
  type EvaGaugeValueDetails,
} from "./progress";

export type EvaMeterLevel = "optimum" | "suboptimal" | "critical";

export interface EvaMeterProps {
  value: number;
  min?: number;
  max?: number;
  low?: number;
  high?: number;
  optimum?: number;
  label?: ReactNode;
  showValue?: boolean;
  formatValue?: (value: number, details: EvaGaugeValueDetails) => ReactNode;
  ticks?: boolean | number;
  segments?: number;
  tone?: EvaGaugeTone;
  marks?: boolean;
  size?: EvaGaugeSize;
  box?: boolean;
  className?: string;
  style?: CSSProperties;
  "aria-label"?: string;
}

const clamp = (n: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, n));

export function meterLevel(
  value: number,
  { min = 0, max = 100, low, high, optimum }: Pick<EvaMeterProps, "min" | "max" | "low" | "high" | "optimum">,
): EvaMeterLevel {
  const v = clamp(value, min, max);
  const lo = clamp(low ?? min, min, max);
  const hi = clamp(high ?? max, lo, max);
  const opt = clamp(optimum ?? (min + max) / 2, min, max);
  if (opt < lo) return v <= lo ? "optimum" : v <= hi ? "suboptimal" : "critical";
  if (opt > hi) return v >= hi ? "optimum" : v >= lo ? "suboptimal" : "critical";
  return v >= lo && v <= hi ? "optimum" : "suboptimal";
}

const LEVEL_TONE: Record<EvaMeterLevel, EvaGaugeTone> = {
  optimum: "mint",
  suboptimal: "amber",
  critical: "red",
};

export function EvaMeter({
  value,
  min = 0,
  max = 100,
  low,
  high,
  optimum,
  label,
  showValue = false,
  formatValue,
  ticks = false,
  segments,
  tone,
  marks,
  size = "md",
  box = false,
  className,
  style,
  "aria-label": ariaLabel,
}: EvaMeterProps) {
  const level = meterLevel(value, { min, max, low, high, optimum });
  const resolvedTone = tone ?? LEVEL_TONE[level];
  const hasLabel = label !== undefined && label !== null && label !== false;
  const head = hasLabel || showValue;
  const span = max - min || 1;
  const frac = clamp((value - min) / span, 0, 1);
  const percent = frac * 100;
  const pct = (n: number) => `${(clamp((n - min) / span, 0, 1) * 100).toFixed(3)}%`;

  const showMarks = marks ?? (low !== undefined || high !== undefined);
  const markAt = [low, high].filter((n): n is number => n !== undefined && n > min && n < max);

  const tickCount = ticks === true ? 10 : typeof ticks === "number" ? Math.max(1, Math.round(ticks)) : 0;
  const cells = segments && segments > 0 ? Math.round(segments) : 0;
  const lit = cells ? Math.round(frac * cells) : 0;

  const displayValue = formatValue
    ? formatValue(value, { min, max, percent })
    : `${Math.round(percent)}%`;

  return (
    <div
      role="meter"
      aria-valuemin={min}
      aria-valuemax={max}
      aria-valuenow={clamp(value, min, max)}
      aria-label={hasLabel ? undefined : (ariaLabel ?? "Meter")}
      className={cx("eu-progress eu-mtr", box && "eu-life-box eu-mtr-box", className)}
      style={style}
      data-tone={resolvedTone}
      data-level={level}
    >
      {head ? (
        <div className="eu-prog-head">
          {hasLabel ? <span className="eu-field-label">{label}</span> : null}
          {showValue ? <span className="eu-ctrl-val eu-mtr-val">{displayValue}</span> : null}
        </div>
      ) : null}
      <div className="eu-mtr-rail">
        {cells ? (
          <div className="eu-mtr-cells" data-size={size}>
            {Array.from({ length: cells }, (_, i) => (
              <span key={i} className="eu-mtr-cell" data-lit={i < lit ? "" : undefined} />
            ))}
          </div>
        ) : (
          <div className="eu-prog-track" data-size={size}>
            <div className="eu-prog-fill eu-mtr-fill" style={{ width: `${percent.toFixed(2)}%` }} />
          </div>
        )}
        {showMarks
          ? markAt.map((n) => (
              <span key={n} className="eu-mtr-mark" style={{ insetInlineStart: pct(n) }} aria-hidden />
            ))
          : null}
      </div>
      {tickCount ? (
        <div className="eu-mtr-ticks" aria-hidden>
          {Array.from({ length: tickCount + 1 }, (_, i) => (
            <span
              key={i}
              className="eu-mtr-tick"
              data-major={i === 0 || i === tickCount || i * 2 === tickCount ? "" : undefined}
              style={{ insetInlineStart: `${((i / tickCount) * 100).toFixed(3)}%` }}
            />
          ))}
        </div>
      ) : null}
    </div>
  );
}
