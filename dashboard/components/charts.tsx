"use client";

import { useMemo, useRef, useState } from "react";

const fmt = (n: number) => n.toLocaleString("en-IN");

function niceMax(v: number): number {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  const m = v / p;
  return (m <= 1 ? 1 : m <= 2 ? 2 : m <= 2.5 ? 2.5 : m <= 5 ? 5 : 10) * p;
}

/** Tick values at round steps from 0 to max (max comes from niceMax). */
function niceTicks(max: number): number[] {
  for (const parts of [4, 5, 2]) {
    const step = max / parts;
    if (Number.isInteger(step) || max < 4) return Array.from({ length: parts + 1 }, (_, i) => i * step);
  }
  return [0, max];
}

function shortDate(d: string) {
  const dt = new Date(d + "T00:00:00");
  return dt.toLocaleDateString("en-IN", { day: "numeric", month: "short" });
}

/* ------------------------------------------------------------------ */
/* Ranked horizontal bars (single series = slot 1, or ordinal ramp)   */
/* ------------------------------------------------------------------ */
export function BarList({
  rows,
  max: maxRows = 12,
  ordinal = false,
  onSelect,
  selected,
  unit = "jobs",
}: {
  rows: Array<[string, number]>;
  max?: number;
  ordinal?: boolean;
  onSelect?: (label: string) => void;
  selected?: string;
  unit?: string;
}) {
  const shown = rows.slice(0, maxRows);
  const rest = rows.slice(maxRows);
  const restTotal = rest.reduce((a, [, v]) => a + v, 0);
  const all: Array<[string, number, boolean]> = shown.map(([k, v]) => [k, v, false]);
  if (rest.length) all.push([`Other (${rest.length})`, restTotal, true]);
  const top = Math.max(1, ...all.map(([, v]) => v));
  const ramp = ["var(--ord-1)", "var(--ord-2)", "var(--ord-3)", "var(--ord-4)", "var(--ord-5)", "var(--ord-6)"];

  if (!rows.length) return <p className="empty">No jobs match the filters.</p>;
  return (
    <ul className="barlist" role="list">
      {all.map(([label, value, isOther], i) => {
        const clickable = onSelect && !isOther;
        const active = selected === label;
        return (
          <li key={label}>
            <button
              type="button"
              className={`barrow${active ? " is-selected" : ""}`}
              disabled={!clickable}
              onClick={() => clickable && onSelect!(active ? "" : label)}
              title={`${label}: ${fmt(value)} ${unit}`}
              aria-label={`${label}: ${fmt(value)} ${unit}${clickable ? ". Click to filter" : ""}`}
            >
              <span className="barlabel">{label}</span>
              <span className="bartrack">
                <span
                  className="bar"
                  style={{
                    width: `${Math.max(0.5, (value / top) * 100)}%`,
                    background: isOther ? "var(--muted-bar)" : ordinal ? ramp[Math.min(i, ramp.length - 1)] : "var(--series-1)",
                  }}
                />
                <span className="barvalue">{fmt(value)}</span>
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/* ------------------------------------------------------------------ */
/* Line chart over days with crosshair tooltip (one or more series)   */
/* ------------------------------------------------------------------ */
type Series = { name: string; color: string; values: Array<number | null> };

export function LineChart({ dates, series, height = 220 }: { dates: string[]; series: Series[]; height?: number }) {
  const ref = useRef<SVGSVGElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = height, L = 48, R = 56, T = 12, B = 28;
  const max = niceMax(Math.max(1, ...series.flatMap((s) => s.values.filter((v): v is number => v !== null))));
  const x = (i: number) => (dates.length <= 1 ? L + (W - L - R) / 2 : L + (i * (W - L - R)) / (dates.length - 1));
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  const ticks = niceTicks(max);
  const xTicks = useMemo(() => {
    const n = Math.min(6, dates.length);
    if (n <= 1) return dates.map((_, i) => i);
    return Array.from({ length: n }, (_, k) => Math.round((k * (dates.length - 1)) / (n - 1)));
  }, [dates]);

  function onMove(e: React.PointerEvent) {
    const svg = ref.current;
    if (!svg || !dates.length) return;
    const rect = svg.getBoundingClientRect();
    const px = ((e.clientX - rect.left) / rect.width) * W;
    let best = 0;
    for (let i = 1; i < dates.length; i++) if (Math.abs(x(i) - px) < Math.abs(x(best) - px)) best = i;
    setHover(best);
  }

  if (!dates.length) return <p className="empty">The trend appears after the first daily run.</p>;
  return (
    <div className="chartwrap">
      <svg
        ref={ref}
        viewBox={`0 0 ${W} ${H}`}
        className="chart"
        role="img"
        aria-label={series.map((s) => `${s.name}: latest ${s.values.at(-1) ?? "n/a"}`).join("; ")}
        onPointerMove={onMove}
        onPointerLeave={() => setHover(null)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className={t === 0 ? "axis" : "grid"} />
            <text x={L - 8} y={y(t)} className="tick" textAnchor="end" dominantBaseline="middle">
              {t >= 10000 ? `${Math.round(t / 1000)}K` : fmt(Math.round(t))}
            </text>
          </g>
        ))}
        {xTicks.map((i) => (
          <text key={i} x={x(i)} y={H - 8} className="tick" textAnchor="middle">
            {shortDate(dates[i])}
          </text>
        ))}
        {series.map((s) => {
          const pts = s.values.map((v, i) => (v === null ? null : [x(i), y(v)] as const)).filter(Boolean) as Array<readonly [number, number]>;
          const d = pts.map(([px, py], i) => `${i ? "L" : "M"}${px},${py}`).join("");
          const last = pts.at(-1);
          return (
            <g key={s.name}>
              {pts.length > 1 && <path d={d} fill="none" stroke={s.color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />}
              {last && <circle cx={last[0]} cy={last[1]} r={4} fill={s.color} stroke="var(--surface-1)" strokeWidth={2} />}
              {last && series.length <= 4 && (
                <text x={last[0] + 8} y={last[1]} className="endlabel" dominantBaseline="middle">
                  {fmt(s.values.at(-1) ?? 0)}
                </text>
              )}
            </g>
          );
        })}
        {hover !== null && (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} className="crosshair" />
            {series.map((s) =>
              s.values[hover] === null ? null : (
                <circle key={s.name} cx={x(hover)} cy={y(s.values[hover]!)} r={4} fill={s.color} stroke="var(--surface-1)" strokeWidth={2} />
              )
            )}
          </g>
        )}
      </svg>
      {hover !== null && (
        <div className="tooltip" style={{ left: `${(x(hover) / W) * 100}%` }}>
          <div className="tt-date">{shortDate(dates[hover])}</div>
          {series.map((s) => (
            <div key={s.name} className="tt-row">
              <span className="tt-key" style={{ background: s.color }} />
              <strong>{s.values[hover] === null ? "–" : fmt(s.values[hover]!)}</strong>
              <span className="tt-name">{s.name}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Grouped columns per day (e.g. New vs Gone)                         */
/* ------------------------------------------------------------------ */
export function ColumnPairs({ dates, a, b, skipFirst }: {
  dates: string[];
  a: { name: string; color: string; values: number[] };
  b: { name: string; color: string; values: number[] };
  skipFirst?: boolean;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = 200, L = 48, R = 12, T = 12, B = 28;
  const idx = dates.map((_, i) => i).filter((i) => !(skipFirst && i === 0)).slice(-30);
  const max = niceMax(Math.max(1, ...idx.flatMap((i) => [a.values[i], b.values[i]])));
  const band = (W - L - R) / Math.max(1, idx.length);
  const bw = Math.min(12, Math.max(2, (band - 6) / 2));
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  const ticks = niceTicks(max);
  if (!idx.length) return <p className="empty">Day-over-day changes appear after the second daily run.</p>;

  const colPath = (x0: number, v: number) => {
    const top = y(v), base = y(0), r = Math.min(4, (base - top) / 2, bw / 2);
    if (base - top < 0.5) return "";
    return `M${x0},${base}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + bw - r}Q${x0 + bw},${top} ${x0 + bw},${top + r}V${base}Z`;
  };
  return (
    <div className="chartwrap">
      <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`${a.name} and ${b.name} per day`}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className={t === 0 ? "axis" : "grid"} />
            <text x={L - 8} y={y(t)} className="tick" textAnchor="end" dominantBaseline="middle">{fmt(Math.round(t))}</text>
          </g>
        ))}
        {idx.map((i, k) => {
          const cx = L + band * k + band / 2;
          return (
            <g key={i} onPointerEnter={() => setHover(k)} onPointerLeave={() => setHover(null)}>
              <rect x={L + band * k} y={T} width={band} height={H - T - B} fill="transparent" />
              <path d={colPath(cx - bw - 1, a.values[i])} fill={a.color} opacity={hover === null || hover === k ? 1 : 0.55} />
              <path d={colPath(cx + 1, b.values[i])} fill={b.color} opacity={hover === null || hover === k ? 1 : 0.55} />
              {(k === 0 || k === idx.length - 1 || idx.length <= 8) && (
                <text x={cx} y={H - 8} className="tick" textAnchor="middle">{shortDate(dates[i])}</text>
              )}
            </g>
          );
        })}
      </svg>
      {hover !== null && (
        <div className="tooltip" style={{ left: `${((L + band * hover + band / 2) / W) * 100}%` }}>
          <div className="tt-date">{shortDate(dates[idx[hover]])}</div>
          <div className="tt-row"><span className="tt-key" style={{ background: a.color }} /><strong>{fmt(a.values[idx[hover]])}</strong><span className="tt-name">{a.name}</span></div>
          <div className="tt-row"><span className="tt-key" style={{ background: b.color }} /><strong>{fmt(b.values[idx[hover]])}</strong><span className="tt-name">{b.name}</span></div>
        </div>
      )}
    </div>
  );
}

export function Legend({ items }: { items: Array<{ name: string; color: string; kind?: "line" | "rect" }> }) {
  return (
    <div className="legend">
      {items.map((it) => (
        <span key={it.name} className="legend-item">
          <span className={it.kind === "line" ? "lkey-line" : "lkey-rect"} style={{ background: it.color }} />
          {it.name}
        </span>
      ))}
    </div>
  );
}

/* ------------------------------------------------------------------ */
/* Single-series columns with per-column hover                        */
/* ------------------------------------------------------------------ */
export function Columns({ labels, values, name }: { labels: string[]; values: number[]; name: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const W = 720, H = 200, L = 48, R = 12, T = 12, B = 28;
  const max = niceMax(Math.max(1, ...values));
  const band = (W - L - R) / Math.max(1, labels.length);
  const bw = Math.min(24, Math.max(3, band - 4));
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  if (!labels.length) return <p className="empty">No open jobs with an exact posted date yet.</p>;
  const path = (x0: number, v: number) => {
    const top = y(v), base = y(0), r = Math.min(4, (base - top) / 2, bw / 2);
    if (base - top < 0.5) return "";
    return `M${x0},${base}V${top + r}Q${x0},${top} ${x0 + r},${top}H${x0 + bw - r}Q${x0 + bw},${top} ${x0 + bw},${top + r}V${base}Z`;
  };
  const every = Math.ceil(labels.length / 8);
  return (
    <div className="chartwrap">
      <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={name}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={L} x2={W - R} y1={y(f * max)} y2={y(f * max)} className={f === 0 ? "axis" : "grid"} />
            <text x={L - 8} y={y(f * max)} className="tick" textAnchor="end" dominantBaseline="middle">{fmt(Math.round(f * max))}</text>
          </g>
        ))}
        {labels.map((lab, i) => {
          const cx = L + band * i + band / 2;
          return (
            <g key={lab} onPointerEnter={() => setHover(i)} onPointerLeave={() => setHover(null)}>
              <rect x={L + band * i} y={T} width={band} height={H - T - B} fill="transparent" />
              <path d={path(cx - bw / 2, values[i])} fill="var(--series-1)" opacity={hover === null || hover === i ? 1 : 0.55} />
              {(i % every === 0 || i === labels.length - 1) && (
                <text x={cx} y={H - 8} className="tick" textAnchor="middle">{shortDate(lab)}</text>
              )}
            </g>
          );
        })}
      </svg>
      {hover !== null && (
        <div className="tooltip" style={{ left: `${((L + band * hover + band / 2) / W) * 100}%` }}>
          <div className="tt-date">Week of {shortDate(labels[hover])}</div>
          <div className="tt-row"><strong>{fmt(values[hover])}</strong><span className="tt-name">{name}</span></div>
        </div>
      )}
    </div>
  );
}
