/**
 * A chart drawn from a small JSON spec as plain SVG (no chart library is in this project, and bar, line, pie and scatter are all
 * this needs). Axes are labelled, with the unit; a null value is a gap, never a zero; a pie says what its shares are shares OF.
 * The numbers are also listed under "Show the numbers" so the chart can be read without seeing it and checked against the sources.
 */
import { axisTitle, wrapLabel, type ChartSpec } from "./visualSpec";
import { SortableTable } from "./SortableTable";

const COLOURS = ["#2bafa6", "#6f93da", "#d9a441", "#c9709a", "#8d7fd6", "#82b36a", "#d9784a", "#7a8799"];
const W = 560;
const H = 300;
const M = { l: 58, r: 16, t: 14, b: 54 };

export function niceTicks(lo: number, hi: number, count = 5): number[] {
  if (!(hi > lo)) hi = lo + 1;
  const raw = (hi - lo) / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const start = Math.floor(lo / step) * step;
  const out: number[] = [];
  for (let v = start; v <= hi + step * 0.999; v += step) out.push(Math.round(v / step) * step);
  return out.filter((v, i, a) => i === 0 || v > a[i - 1]);
}

export function formatNumber(n: number): string {
  if (Number.isInteger(n)) return n.toLocaleString("en-GB");
  return Number(n.toPrecision(6)).toLocaleString("en-GB", { maximumFractionDigits: 6 });
}

const withUnit = (n: number, unit: string | null) => (unit ? `${formatNumber(n)} ${unit}` : formatNumber(n));

/** both axes given the same name: the title is drawn once (on the value axis), and the chart says so */
const sameTitle = (spec: ChartSpec) => Boolean(spec.xLabel && spec.yLabel && spec.type !== "pie" && spec.xLabel.trim().toLowerCase() === spec.yLabel.trim().toLowerCase());

function Axes({ spec, xTicks, yTicks, x, y }: { spec: ChartSpec; xTicks?: number[]; yTicks: number[]; x?: (v: number) => number; y: (v: number) => number }) {
  return (
    <g fontSize="11" fill="currentColor">
      {yTicks.map((t) => (
        <g key={t}>
          <line x1={M.l} x2={W - M.r} y1={y(t)} y2={y(t)} stroke="currentColor" strokeOpacity="0.15" />
          <text x={M.l - 6} y={y(t) + 4} textAnchor="end">{formatNumber(t)}</text>
        </g>
      ))}
      {x && xTicks?.map((t) => (
        <text key={t} x={x(t)} y={H - M.b + 16} textAnchor="middle">{formatNumber(t)}</text>
      ))}
      <line x1={M.l} x2={M.l} y1={M.t} y2={H - M.b} stroke="currentColor" strokeOpacity="0.5" />
      <line x1={M.l} x2={W - M.r} y1={H - M.b} y2={H - M.b} stroke="currentColor" strokeOpacity="0.5" />
      {spec.yLabel && (
        <text transform={`translate(14 ${(M.t + H - M.b) / 2}) rotate(-90)`} textAnchor="middle" fontWeight="600">
          {axisTitle(spec.yLabel, spec.unit)}
        </text>
      )}
      {spec.xLabel && !sameTitle(spec) && <text x={(M.l + W - M.r) / 2} y={H - 6} textAnchor="middle" fontWeight="600">{spec.xLabel}</text>}
    </g>
  );
}

function Cartesian({ spec }: { spec: ChartSpec }) {
  const scatter = spec.type === "scatter";
  const ys = scatter ? spec.series.flatMap((s) => s.points.map((p) => p[1])) : spec.stacked ? stackTotals(spec) : spec.series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const lo = Math.min(0, ...ys);
  const yTicks = niceTicks(lo, Math.max(...ys, lo + 1));
  const yMin = yTicks[0];
  const yMax = yTicks[yTicks.length - 1];
  const y = (v: number) => H - M.b - ((v - yMin) / (yMax - yMin)) * (H - M.b - M.t);
  if (scatter) {
    const xs = spec.series.flatMap((s) => s.points.map((p) => p[0]));
    const xTicks = niceTicks(Math.min(...xs), Math.max(...xs, Math.min(...xs) + 1));
    const xMin = xTicks[0];
    const xMax = xTicks[xTicks.length - 1];
    const x = (v: number) => M.l + ((v - xMin) / (xMax - xMin)) * (W - M.l - M.r);
    return (
      <>
        <Axes spec={spec} xTicks={xTicks} yTicks={yTicks} x={x} y={y} />
        {spec.series.map((s, i) => s.points.map((p, j) => (
          <circle key={`${i}-${j}`} cx={x(p[0])} cy={y(p[1])} r="4" fill={COLOURS[i % COLOURS.length]} fillOpacity="0.85"><title>{`${s.name ? `${s.name}: ` : ""}${formatNumber(p[0])}, ${withUnit(p[1], spec.unit)}`}</title></circle>
        )))}
      </>
    );
  }
  const n = spec.labels.length;
  const band = (W - M.l - M.r) / n;
  const cx = (i: number) => M.l + band * (i + 0.5);
  return (
    <>
      <Axes spec={spec} yTicks={yTicks} y={y} />
      {spec.labels.map((l, i) => {
        // a long label wraps onto a second line; one that still does not fit is cut WITH a "…" and its full words are the tooltip
        const w = wrapLabel(l, Math.max(6, Math.floor(band / 6.3)));
        return (
          <text key={i} x={cx(i)} y={H - M.b + 16} textAnchor="middle" fontSize="11" fill="currentColor">
            <title>{l}</title>
            {w.lines.map((ln, k) => <tspan key={k} x={cx(i)} dy={k === 0 ? 0 : 12}>{ln}</tspan>)}
          </text>
        );
      })}
      {spec.type === "bar" && spec.stacked && spec.series.map((s, si) => s.values.map((v, i) => {
        if (v === null) return null;
        const base = spec.series.slice(0, si).reduce((a, o) => a + (o.values[i] ?? 0), 0);
        return (
          <rect key={`${si}-${i}`} x={cx(i) - band * 0.3} width={band * 0.6} y={y(base + v)} height={Math.abs(y(base) - y(base + v))} fill={COLOURS[si % COLOURS.length]} data-testid="stacked-bar">
            <title>{`${spec.labels[i]}${s.name ? `, ${s.name}` : ""}: ${withUnit(v, spec.unit)}`}</title>
          </rect>
        );
      }))}
      {spec.type === "bar" && !spec.stacked && spec.series.map((s, si) => {
        const w = (band * 0.76) / spec.series.length;
        return s.values.map((v, i) => v === null ? null : (
          <rect key={`${si}-${i}`} x={cx(i) - band * 0.38 + w * si} width={Math.max(1, w - 1)} y={Math.min(y(v), y(0))} height={Math.abs(y(v) - y(0))} fill={COLOURS[si % COLOURS.length]}>
            <title>{`${spec.labels[i]}: ${withUnit(v, spec.unit)}`}</title>
          </rect>
        ));
      })}
      {spec.type === "line" && spec.series.map((s, si) => {
        // a null breaks the line: a missing value is never drawn as a zero
        const runs: [number, number][][] = [[]];
        s.values.forEach((v, i) => (v === null ? runs.push([]) : runs[runs.length - 1].push([cx(i), y(v)])));
        return (
          <g key={si} stroke={COLOURS[si % COLOURS.length]} fill={COLOURS[si % COLOURS.length]}>
            {runs.filter((r) => r.length > 1).map((r, k) => <polyline key={k} points={r.map((p) => p.join(",")).join(" ")} fill="none" strokeWidth="2" />)}
            {s.values.map((v, i) => v === null ? null : <circle key={i} cx={cx(i)} cy={y(v)} r="3.5"><title>{`${spec.labels[i]}: ${withUnit(v, spec.unit)}`}</title></circle>)}
          </g>
        );
      })}
    </>
  );
}

/** A stacked bar's height per label: the sum of its series (a null adds nothing, it is never a zero drawn). */
const stackTotals = (spec: ChartSpec) => spec.labels.map((_, i) => spec.series.reduce((a, s) => a + (s.values[i] ?? 0), 0));

/** Horizontal bars (long names read on the left), side by side or stacked; the value axis runs along the bottom. */
function HorizontalBars({ spec }: { spec: ChartSpec }) {
  const L = 130;
  const vals = spec.stacked ? stackTotals(spec) : spec.series.flatMap((s) => s.values.filter((v): v is number => v !== null));
  const xTicks = niceTicks(Math.min(0, ...vals), Math.max(...vals, 1));
  const [lo, hi] = [xTicks[0], xTicks[xTicks.length - 1]];
  const x = (v: number) => L + ((v - lo) / (hi - lo)) * (W - L - M.r);
  const band = (H - M.t - M.b) / spec.labels.length;
  const h = spec.stacked ? band * 0.6 : (band * 0.76) / spec.series.length;
  return (
    <g fontSize="11" fill="currentColor">
      {xTicks.map((t) => <g key={t}><line x1={x(t)} x2={x(t)} y1={M.t} y2={H - M.b} stroke="currentColor" strokeOpacity="0.15" /><text x={x(t)} y={H - M.b + 16} textAnchor="middle">{formatNumber(t)}</text></g>)}
      {spec.yLabel && <text x={(L + W - M.r) / 2} y={H - 6} textAnchor="middle" fontWeight="600">{axisTitle(spec.yLabel, spec.unit)}</text>}
      {spec.labels.map((l, i) => {
        const top = M.t + band * i;
        const w = wrapLabel(l, 20);
        return (
          <g key={i}>
            <text x={L - 6} y={top + band / 2 + 4} textAnchor="end"><title>{l}</title>{w.lines[0]}{w.lines.length > 1 || w.cut ? "…" : ""}</text>
            {spec.series.map((s, si) => {
              const v = s.values[i];
              if (v === null) return null;
              const base = spec.stacked ? spec.series.slice(0, si).reduce((a, o) => a + (o.values[i] ?? 0), 0) : 0;
              const yy = spec.stacked ? top + band * 0.2 : top + band * 0.12 + h * si;
              return (
                <rect key={si} x={Math.min(x(base), x(base + v))} width={Math.max(1, Math.abs(x(base + v) - x(base)))} y={yy} height={Math.max(1, h - 1)} fill={COLOURS[si % COLOURS.length]} data-testid="horizontal-bar">
                  <title>{`${l}${s.name ? `, ${s.name}` : ""}: ${withUnit(v, spec.unit)}`}</title>
                </rect>
              );
            })}
          </g>
        );
      })}
      <line x1={L} x2={L} y1={M.t} y2={H - M.b} stroke="currentColor" strokeOpacity="0.5" />
    </g>
  );
}

function Pie({ spec }: { spec: ChartSpec }) {
  const vals = spec.series[0].values;
  const total = vals.reduce<number>((a, v) => a + (v ?? 0), 0);
  // a slice with no value (null) is not in the total: then the share is of the values shown, never of a whole the paper states
  const gaps = vals.some((v) => v === null);
  if (!(total > 0)) return <text x={W / 2} y={H / 2} textAnchor="middle" fill="currentColor">No share to draw (the total is 0).</text>;
  const R = 100;
  const c = { x: 150, y: H / 2 };
  let a0 = -Math.PI / 2;
  return (
    <g>
      {vals.map((v, i) => {
        if (v === null || v === 0) return null;
        const frac = v / total;
        const a1 = a0 + frac * Math.PI * 2;
        const large = frac > 0.5 ? 1 : 0;
        const p = (a: number) => `${c.x + R * Math.cos(a)} ${c.y + R * Math.sin(a)}`;
        const d = frac >= 0.9999 ? `M ${c.x - R} ${c.y} a ${R} ${R} 0 1 0 ${2 * R} 0 a ${R} ${R} 0 1 0 ${-2 * R} 0` : `M ${c.x} ${c.y} L ${p(a0)} A ${R} ${R} 0 ${large} 1 ${p(a1)} Z`;
        a0 = a1;
        return <path key={i} d={d} fill={COLOURS[i % COLOURS.length]} stroke="var(--color-ink-900, #fff)" strokeWidth="1"><title>{`${spec.labels[i]}: ${withUnit(v, spec.unit)}`}</title></path>;
      })}
      <g fontSize="12" fill="currentColor">
        {vals.map((v, i) => v === null ? null : (
          <g key={i} transform={`translate(290 ${30 + i * 20})`}>
            <rect width="11" height="11" y="-10" fill={COLOURS[i % COLOURS.length]} />
            {/* a percentage always names what it is a share of */}
            <text x="18">{`${spec.labels[i]}: ${withUnit(v, spec.unit)} (${formatNumber(Math.round((v / total) * 1000) / 10)}% of the total${gaps ? " of the values shown," : ""} ${withUnit(total, spec.unit)})`}</text>
          </g>
        ))}
      </g>
    </g>
  );
}

export function ChartBlock({ spec }: { spec: ChartSpec }) {
  const summary = `${spec.type} chart${spec.title ? `: ${spec.title}` : ""}`;
  const table = spec.type === "scatter"
    ? { header: ["Series", spec.xLabel ?? "x", spec.yLabel ?? "y"], rows: spec.series.flatMap((s) => s.points.map((p) => [s.name, formatNumber(p[0]), formatNumber(p[1])])) }
    : { header: [spec.xLabel ?? "Item", ...spec.series.map((s) => s.name || spec.yLabel || "Value")], rows: spec.labels.map((l, i) => [l, ...spec.series.map((s) => (s.values[i] === null ? "" : formatNumber(s.values[i] as number)))]) };
  return (
    <div>
      {sameTitle(spec) && <p className="mb-1 text-xs text-slateish-400" data-testid="same-axis-title">The AI gave both axes the same name ({spec.xLabel}), so it is shown once.</p>}
      {(!spec.xLabel && spec.type !== "pie") || (!spec.yLabel && spec.type !== "pie" && spec.type !== "scatter") ? (
        <p className="mb-1 text-xs text-slateish-400">The AI did not name every axis, so read the axes with care.</p>
      ) : null}
      <svg role="img" aria-label={summary} viewBox={`0 0 ${W} ${H}`} className="h-auto w-full max-w-[640px] text-slateish-300" data-testid={`chart-${spec.type}`}>
        {spec.type === "pie" ? <Pie spec={spec} /> : spec.orientation === "horizontal" ? <HorizontalBars spec={spec} /> : <Cartesian spec={spec} />}
      </svg>
      {spec.series.length > 1 && spec.type !== "pie" && (
        <ul className="mt-1 flex flex-wrap gap-3 text-xs text-slateish-300" aria-label="Legend">
          {spec.series.map((s, i) => (
            <li key={i} className="inline-flex items-center gap-1"><span aria-hidden="true" className="inline-block size-2.5" style={{ background: COLOURS[i % COLOURS.length] }} />{s.name || `Series ${i + 1}`}</li>
          ))}
        </ul>
      )}
      <details className="mt-2 text-xs text-slateish-400">
        <summary className="cursor-pointer">Show the numbers</summary>
        <div className="mt-1"><SortableTable table={table} caption={summary} /></div>
      </details>
    </div>
  );
}
